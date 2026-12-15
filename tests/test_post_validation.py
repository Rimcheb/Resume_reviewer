"""Check form and service POST boundaries using an isolated SQLite database."""

import re
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from backend import app, database, feedback_api, sqlite_storage


class PostValidationTests(unittest.TestCase):
    def setUp(self):
        """Seed a private résumé with peer feedback for browser and API validation checks."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = {
            "TESTING": True, "SECRET_KEY": "test", "FEEDBACK_API_KEY": "test",
            "DATABASE": str(Path(folder.name) / "forms.sqlite"),
            "DATABASE_URL": None, "FEEDBACK_API_URL": None, "SESSION_COOKIE_SECURE": False,
        }
        self.web = app.create_app(config)
        self.api = feedback_api.create_app(config)
        self.addCleanup(self.web.extensions["database_engine"].dispose)
        self.addCleanup(self.api.extensions["database_engine"].dispose)
        with self.web.app_context():
            sqlite_storage.init_db()
            owner = database.create_user("owner@example.com", "unused", "Owner")
            peer = database.create_user("peer@example.com", "unused", "Peer")
            resume = database.create_resume(owner["id"], "Example", "Finance", "", "private")
            comment = database.create_comment(resume["id"], peer["id"], "Clarify the result")
            database.save_rating(comment["id"], owner["id"], 1)
        self.owner = self.member(owner["id"])
        self.peer = self.member(peer["id"])
        self.anonymous = self.web.test_client()

    def member(self, user_id):
        """Return a browser signed in as the given member with access to the fixture résumé."""
        client = self.web.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user_id
            session["share_tokens"] = ["private"]
        return client

    def post(self, client, path, fields):
        """Submit a browser form and release the request resources after it returns."""
        page = client.get("/login")
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
        response = client.post(path, data={"csrf_token": token, **fields})
        response.request.close()
        response.request.environ["wsgi.input"].close()
        return response

    def test_web_forms(self):
        """Check browser form responses for empty, invalid, and oversized submissions."""
        # Actions with no required text can succeed with just the CSRF token.
        # Run destructive actions last, after checking the same records.
        cases = [
            (self.anonymous, "/register", {"email": "invalid"}, 400),
            (self.anonymous, "/login", {"email": "invalid"}, 400),
            (self.owner, "/account", {"display_name": "a@b"}, 400),
            (self.owner, "/account/bio", {"expertise_bio": "bad\x00name"}, 303),
            (self.owner, "/account/fields", {"review_fields": "unknown"}, 303),
            (self.peer, "/resumes", {"resume": "Draft", "target_field": "invalid"}, 400),
            (self.peer, "/resumes/preview", {"content_format": "invalid"}, 400),
            (self.peer, "/resumes/import", {"resume_file": (BytesIO(b"bad"), "bad.txt")}, 400),
            (self.owner, "/resumes/1/edit", {"content_format": "invalid"}, 400),
            (self.owner, "/resumes/1/preview", {"content_format": "invalid"}, 400),
            (self.owner, "/resumes/1/import", {"resume_file": (BytesIO(b"bad"), "bad.txt")}, 400),
            (self.owner, "/resumes/1/comments", {"parent_id": "invalid"}, 400),
            (self.peer, "/comments/1/edit", {"comment": "  "}, 400),
            (self.owner, "/comments/1/rating", {"helpful": "invalid"}, 400),
            (self.owner, "/comments/1/applied", {"applied": "invalid"}, 400),
            (self.owner, "/comments/1/exaggeration", {"flagged": "invalid"}, 400),
            (self.owner, "/comments/1/specificity", {"specific": "invalid"}, 400),
            (self.owner, "/comments/1/rating/delete", {}, 303),
            (self.peer, "/comments/1/delete", {}, 303),
            (self.owner, "/resumes/1/share-link", {}, 303),
            (self.owner, "/resumes/1/delete", {}, 303),
            (self.owner, "/logout", {}, 303),
        ]
        for client, path, malformed, empty_status in cases:
            with self.subTest(path=path):
                size = 3 * 1024 * 1024 if path.startswith("/resumes") else 300_000
                large = self.post(client, path, {"padding": "x" * size})
                self.assertEqual(large.status_code, 413)
                self.assertIn('role="alert"', large.text)
                if malformed:
                    invalid = self.post(client, path, malformed)
                    if path == "/account/fields":
                        self.assertEqual(invalid.status_code, 303)
                    else:
                        self.assertEqual(invalid.status_code, 400)
                self.assertEqual(self.post(client, path, {}).status_code, empty_status)

    def test_reply_and_revision_ids_outside_database_range(self):
        """Reject out-of-range reply and revision IDs without adding comments."""
        for key in ("parent_id", "revision_id"):
            with self.subTest(key=key):
                result = self.post(self.owner, "/resumes/1/comments",
                                   {key: "9" * 30, "comment": "Follow-up"})
                self.assertEqual(result.status_code, 400)
                self.assertIn('role="alert"', result.text)
        with self.web.app_context():
            self.assertEqual(len(database.list_comments(1)), 1)

    def test_unrepresentable_routes_are_missing_without_a_storage_error(self):
        """Return 404 for route IDs outside the database’s supported range."""
        huge = "9" * 30
        for path in (f"/comments/{huge}/rating", f"/resumes/{huge}/edit"):
            with self.subTest(path=path):
                self.assertEqual(self.post(self.owner, path, {}).status_code, 404)
        self.assertEqual(self.owner.get(f"/reviewers/{huge}").status_code, 404)

    def test_empty_and_oversized_replies_preserve_the_original(self):
        """Reject empty or oversized replies while keeping the original comment."""
        for text in ("", "x" * 5001):
            result = self.post(self.owner, "/resumes/1/comments", {"parent_id": "1", "comment": text})
            self.assertEqual(result.status_code, 400)
            self.assertIn("Enter a comment", result.text)
        with self.web.app_context():
            self.assertEqual(len(database.list_comments(1)), 1)

    def test_api_posts(self):
        """Check API validation for malformed requests and routes that take no body."""
        client = self.api.test_client()
        headers = {"Authorization": "Bearer test", "X-User-ID": "1"}
        for path in ("/api/resumes", "/api/shared-resume", "/api/resumes/1/comments",
                     "/api/resumes/1/share-link"):
            with self.subTest(path=path):
                # Rotating a link reads no body. The other endpoints parse JSON.
                rotate = path.endswith("/share-link")
                for payload in ({}, ["invalid"], {"value": "x" * 300_000}):
                    result = client.post(path, headers=headers, json=payload)
                    expected = 413 if "value" in payload else 400
                    self.assertEqual(result.status_code, 200 if rotate else expected)

    def test_api_comment_ids_outside_database_range(self):
        """Return a client error for reply or revision IDs that exceed the database range."""
        client = self.api.test_client()
        headers = {"Authorization": "Bearer test", "X-User-ID": "1"}
        for key in ("parent_id", "revision_id"):
            with self.subTest(key=key):
                result = client.post("/api/resumes/1/comments", headers=headers,
                                     json={key: 10 ** 30, "content": "Follow-up"})
                self.assertEqual(result.status_code, 400)
