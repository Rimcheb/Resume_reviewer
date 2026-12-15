"""Verify that posting a resume spends the allowance only when it is saved."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError

from app_fixtures import create_test_app
from backend import database, resumes
from backend.feedback_api import create_app as create_feedback_app


class ResumeQuotaTests(unittest.TestCase):
    def setUp(self):
        """Create an isolated database and an account with its initial posting allowance."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = {
            "TESTING": True,
            "SECRET_KEY": "quota-test",
            "DATABASE": str(Path(folder.name) / "resume.sqlite"),
            "DATABASE_URL": None,
            "FEEDBACK_API_URL": None,
            "SESSION_COOKIE_SECURE": False,
            "WTF_CSRF_ENABLED": False,
        }
        self.app = create_test_app(self.config)
        self.addCleanup(self.app.extensions["database_engine"].dispose)
        result = self.app.test_cli_runner().invoke(args=["init-db"])
        self.assertEqual(result.exit_code, 0, result.output)
        with self.app.app_context():
            self.user_id = database.create_user("reviewer@example.com", "unused")["id"]

    def test_two_submissions_can_spend_one_allowance_only_once(self):
        """Save one concurrent draft and preserve the other in its rejected form."""
        checked_allowance = Barrier(2, timeout=15)
        original_allowance = resumes.resumes_allowed

        def wait_after_read(user_id):
            """Hold both requests after they read the same available allowance."""
            allowed = original_allowance(user_id)
            checked_allowance.wait()
            return allowed

        def submit(content):
            """Post in a separate session and check that a denied draft stays in the form."""
            client = self.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = self.user_id
            response = client.post("/resumes", data={
                "resume": content, "target_field": "Research", "feedback_request": "Check clarity.",
                "private": "1", "input_mode": "paste",
            })
            if response.status_code == 403:
                page = response.get_data(as_text=True)
                self.assertIn(content, page)
                self.assertIn("Check clarity.", page)
                self.assertIn('<option selected>Research</option>', page)
                self.assertIn('name="private" value="1" checked', page)
                self.assertIn("Review someone", page)
            with client.session_transaction() as session:
                self.assertNotIn(content, str(dict(session)))
                return response.status_code, dict(session)

        with patch.object(resumes, "resumes_allowed", side_effect=wait_after_read):
            with ThreadPoolExecutor(max_workers=2) as executor:
                sessions = dict(executor.map(submit, ["A research resume.", "Another research resume."]))
        self.assertEqual(sorted(sessions), [303, 403])
        self.assertNotIn("submitted_resume_id", sessions[403])
        with self.app.app_context():
            self.assertEqual(database.review_balance(self.user_id), {"given": 0, "posted": 1})
            saved = database.list_resumes(user_id=self.user_id)
            self.assertEqual(len(saved), 1)
            self.assertEqual(sessions[303].get("submitted_resume_id"), saved[0]["id"])
            revision = database.get_current_revision(saved[0]["id"])
            self.assertEqual(revision["content"], saved[0]["content"])

    def test_failed_insert_does_not_spend_allowance(self):
        """Check that a failed insert leaves the post count and résumé list untouched."""
        with self.app.app_context():
            with self.assertRaises(IntegrityError):
                database.create_resume(self.user_id, " ", "Research", "")
            self.assertEqual(database.review_balance(self.user_id), {"given": 0, "posted": 0})
            self.assertEqual(database.list_resumes(user_id=self.user_id), [])

    def test_feedback_api_rejects_a_second_post(self):
        """Return 403 without a resource URL once the member has spent their allowance."""
        api = create_feedback_app({**self.config, "FEEDBACK_API_KEY": "quota-test-key"})
        self.addCleanup(api.extensions["database_engine"].dispose)
        with api.test_client() as client:
            headers = {"Authorization": "Bearer quota-test-key", "X-User-ID": str(self.user_id)}
            fields = {"content": "My resume", "target_field": "Research", "feedback_request": "Check clarity."}
            self.assertEqual(client.post("/api/resumes", json=fields, headers=headers).status_code, 201)
            denied = client.post("/api/resumes", json=fields, headers=headers)
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn("Location", denied.headers)

    def test_storage_always_enforces_the_shared_allowance(self):
        """Apply the configured allowance even when callers bypass the HTTP routes."""
        with self.app.app_context(), patch("backend.review_credits.FREE_POSTS", 2):
            for text in ("First", "Second"):
                self.assertIsNotNone(database.create_resume(self.user_id, text, "Research", ""))
            self.assertIsNone(database.create_resume(self.user_id, "Third", "Research", ""))
