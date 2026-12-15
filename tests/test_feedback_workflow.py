"""Run the private résumé review workflow through the actual feedback HTTP client."""

import os
from pathlib import Path
import re
import tempfile
from threading import Thread
from time import time
import unittest
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import create_engine, update
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema
from werkzeug.serving import make_server

from app_fixtures import create_test_app
from backend.feedback_api import create_app as create_feedback_app
from backend.models import ReviewStart


class FeedbackWorkflowTests(unittest.TestCase):
    def database_settings(self):
        """Provide a fresh SQLite database path shared by the web app and feedback service."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / "workflow.sqlite"
        return {"DATABASE": str(path), "DATABASE_URL": None}

    def setUp(self):
        """Start an isolated feedback server on loopback and configure the web test app to use it."""
        settings = self.database_settings()
        api_key = "workflow-test-key"
        feedback = create_feedback_app({**settings, "TESTING": True, "FEEDBACK_API_KEY": api_key})
        self.addCleanup(feedback.extensions["database_engine"].dispose)
        init = feedback.test_cli_runner().invoke(args=["init-db"])
        self.assertEqual(init.exit_code, 0, init.output)

        server = make_server("127.0.0.1", 0, feedback)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        self.web = create_test_app({
            **settings, "TESTING": True, "SECRET_KEY": "workflow-session-key",
            "FEEDBACK_API_URL": f"http://127.0.0.1:{server.server_port}", "FEEDBACK_API_KEY": api_key,
            "SESSION_COOKIE_SECURE": False,
        })
        self.addCleanup(self.web.extensions["database_engine"].dispose)

    def submit(self, client, source, action, **fields):
        """Read a CSRF token from the form page and submit it with the supplied fields."""
        page = client.get(source)
        self.assertEqual(page.status_code, 200, source)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        self.assertIsNotNone(token, source)
        return client.post(action, data={**fields, "csrf_token": token.group(1)})

    def register_and_log_in(self, name):
        """Register a synthetic member and return its signed-in browser."""
        client = self.web.test_client()
        credentials = {"email": f"{name.lower()}@example.com", "password": "workflow-test-password"}
        registered = self.submit(client, "/register", "/register", display_name=name, **credentials)
        self.assertEqual(registered.status_code, 303)
        self.assertEqual(registered.location, "/login")
        logged_in = self.submit(client, "/login", "/login", **credentials)
        self.assertEqual(logged_in.status_code, 303)
        self.assertEqual(logged_in.location, "/resumes")
        return client

    def share_path(self, page):
        """Extract the path from the résumé’s private share link."""
        link = re.search(r'id="share-link" readonly value="([^"]+)"', page.text)
        self.assertIsNotNone(link)
        return urlsplit(link.group(1)).path

    def post_review(self, peer, path, **answers):
        """Age the saved timer and submit a structured review through the web form."""
        # Age the timer created by the detail page so both services see an eligible review.
        resume_id = int(path.rsplit("/", 1)[1])
        with peer.session_transaction() as session:
            reviewer_id = session["user_id"]
        with self.web.extensions["database_engine"].begin() as connection:
            timer = update(ReviewStart).where(
                ReviewStart.resume_id == resume_id, ReviewStart.reviewer_id == reviewer_id,
            ).values(started_at=int(time()) - 6 * 60)
            self.assertEqual(connection.execute(timer).rowcount, 1)
        posted = self.submit(peer, path, path + "/comments", **answers)
        self.assertEqual(posted.status_code, 303)
        comment_anchor = urlsplit(posted.location).fragment
        self.assertRegex(comment_anchor, r"^comment-\d+$")
        return comment_anchor.removeprefix("comment-")

    def test_private_review_and_rating_cross_the_service_boundary(self):
        """Exercise private sharing, timed feedback, and owner ratings through the live local feedback API."""
        owner = self.register_and_log_in("Writer")
        peer = self.register_and_log_in("Reviewer")
        self.assertEqual(owner.get("/ready").json, {"status": "ready"})

        resume_text = "Built a calendar for the student club."
        created = self.submit(owner, "/resumes/new", "/resumes", input_mode="paste",
                              resume=resume_text, target_field="Software engineering", private="1")
        self.assertEqual(created.status_code, 303)
        path = created.location
        invite = self.share_path(owner.get(path))
        feed = peer.get("/resumes")
        self.assertEqual(feed.status_code, 200)
        self.assertNotIn(resume_text, feed.text)
        self.assertNotRegex(feed.text, rf'href="{re.escape(path)}[?"]')
        self.assertEqual(peer.get(path).status_code, 404)
        opened = peer.get(invite)
        self.assertEqual(opened.status_code, 302, "Open private invitation")
        self.assertEqual(opened.location, path)
        self.assertIn(resume_text, peer.get(path).text)

        answers = {
            "line": "1", "clarity": "Explain who used the calendar.", "formatting": "Use one page.",
            "role_fit": "Mention scheduling tradeoffs.", "top_changes": "Lead with the result.",
        }
        early = self.submit(peer, path, path + "/comments", **answers)
        self.assertEqual(early.status_code, 400)
        self.assertIn(answers["clarity"], early.text)
        self.assertIn("No comments yet.", owner.get(path).text)

        comment_id = self.post_review(peer, path, **answers)
        saved = owner.get(path)
        self.assertEqual(saved.status_code, 200, "Reload saved review")
        detail = saved.text
        self.assertIn(answers["clarity"], detail)
        self.assertIn('href="#line-1">On line 1', detail)
        self.assertIn("Peer feedback received", detail)

        rating = f"/comments/{comment_id}/rating"
        self.assertEqual(self.submit(peer, path, rating, helpful="1").status_code, 403)
        self.assertNotIn("Owner rated this helpful", owner.get(path).text)
        self.assertEqual(self.submit(owner, path, rating, helpful="1").status_code, 303)
        self.assertIn("Owner rated this helpful", peer.get(path).text)

        deletable_text = "State which events this calendar helped schedule."
        deletable_id = self.post_review(peer, path, **{**answers, "clarity": deletable_text})
        self.assertIn(deletable_text, owner.get(path).text)

        replaced = self.submit(owner, path, path + "/share-link")
        self.assertEqual(replaced.status_code, 303)
        replacement = self.share_path(owner.get(path))
        self.assertNotEqual(replacement, invite)
        self.assertEqual(peer.get(invite).status_code, 404)
        self.assertEqual(peer.get(path).status_code, 404)
        delete_path = f"/comments/{deletable_id}/delete"
        confirmation = peer.get(delete_path)
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn(f'action="{delete_path}"', confirmation.text)
        cancel = re.search(r'<a href="([^"]+)">Cancel</a>', confirmation.text)
        self.assertIsNotNone(cancel)
        self.assertEqual(cancel.group(1), "/resumes")
        self.assertEqual(peer.get(cancel.group(1)).status_code, 200)
        self.assertIn(deletable_text, owner.get(path).text)

        deleted = self.submit(peer, delete_path, delete_path)
        self.assertEqual(deleted.status_code, 303)
        self.assertEqual(deleted.location, "/resumes")
        browse = peer.get(deleted.location)
        self.assertEqual(browse.status_code, 200)
        self.assertIn("Comment deleted.", browse.text)
        writer_detail = owner.get(path)
        self.assertEqual(writer_detail.status_code, 200)
        self.assertNotIn(deletable_text, writer_detail.text)
        self.assertEqual(peer.get(path).status_code, 404)

        self.assertEqual(peer.get(replacement).location, path)
        self.assertIn("Owner rated this helpful", peer.get(path).text)


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresFeedbackWorkflowTests(FeedbackWorkflowTests):
    def database_settings(self):
        """Provide a fresh PostgreSQL schema shared by both apps."""
        url = make_url(os.environ["TEST_POSTGRES_URL"])
        engine = create_engine(url, hide_parameters=True)
        self.addCleanup(engine.dispose)
        schema = f"test_feedback_{uuid4().hex}"
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop_schema():
            """Remove the schema created for this workflow test."""
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop_schema)
        return {"DATABASE_URL": url.update_query_dict({"options": f"-csearch_path={schema}"})}
