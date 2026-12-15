"""Exercise the local demo command without using deployment settings."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app_fixtures import create_test_app
from backend import database, demo, sqlite_storage
from backend.models import Comment, CommentRating, Resume, ResumeRevision, ReviewCredit, User


class DemoTests(unittest.TestCase):
    def setUp(self):
        """Initialize an empty SQLite database and a runner for the demo CLI."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_test_app({
            "TESTING": True, "SECRET_KEY": "fixture", "DATABASE_URL": None,
            "FEEDBACK_API_URL": None, "DATABASE": str(Path(folder.name) / "demo.sqlite"),
        })
        self.addCleanup(self.app.extensions["database_engine"].dispose)
        self.runner = self.app.test_cli_runner()
        self.assertEqual(self.runner.invoke(args=["init-db"]).exit_code, 0)

    def counts(self):
        """Count accounts, résumés, revisions, comments, ratings, and credits in fixture order."""
        with self.app.app_context():
            db = sqlite_storage.get_db()
            return [db.scalar(select(func.count()).select_from(model))
                    for model in (User, Resume, ResumeRevision, Comment, CommentRating, ReviewCredit)]

    def test_repeated_run_preserves_accounts_and_complete_discussions(self):
        """Rerun the seed without duplicating discussions or replacing an existing demo account’s edits."""
        first = self.runner.invoke(args=["seed-demo"])
        self.assertEqual(first.exit_code, 0, first.output)
        self.assertEqual(self.counts(), [3, 3, 3, 6, 3, 3])
        with self.app.app_context():
            user = database.get_user_by_email("jordan@example.com")
            self.assertTrue(check_password_hash(user["password_hash"], demo.DEMO_PASSWORD))
            database.update_display_name(user["id"], "Changed")
            resume = database.list_resumes(user_id=user["id"])[0]
            review, reply = database.list_comments(resume["id"])
            self.assertEqual(reply["parent_id"], review["id"])
            self.assertEqual(database.list_ratings(resume["id"])[review["id"]]["helpful"], 1)
        second = self.runner.invoke(args=["seed-demo"])
        self.assertEqual(second.exit_code, 0, second.output)
        self.assertIn("Added 0", second.output)
        self.assertEqual(self.counts(), [3, 3, 3, 6, 3, 3])
        with self.app.app_context():
            saved = database.get_user_by_id(user["id"])
            self.assertEqual(saved["display_name"], "Changed")
            self.assertEqual(saved["password_hash"], user["password_hash"])

    def test_refuses_existing_accounts_even_with_a_matching_address(self):
        """Reject a non-demo account whose email matches a demo account."""
        with self.app.app_context():
            database.create_user("jordan@example.com", generate_password_hash("another password"), "Existing")
        result = self.runner.invoke(args=["seed-demo"])
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("non-demo", result.output)
        self.assertEqual(self.counts(), [1, 0, 0, 0, 0, 0])

    def test_refuses_an_unrelated_member(self):
        """Reject seeding a database that already contains an unrelated member."""
        with self.app.app_context():
            database.create_user("member@example.com", "unused", "Member")
        result = self.runner.invoke(args=["seed-demo"])
        self.assertIn("non-demo", result.output)
        self.assertEqual(self.counts(), [1, 0, 0, 0, 0, 0])

    def test_refuses_service_settings_before_reading_storage(self):
        """Reject database or feedback service settings before seeding any rows."""
        for key in ("DATABASE_URL", "FEEDBACK_API_URL"):
            with patch.dict(self.app.config, {key: "unused"}):
                result = self.runner.invoke(args=["seed-demo"])
                self.assertNotEqual(result.exit_code, 0)
                self.assertIn("local SQLite", result.output)
        self.assertEqual(self.counts(), [0] * 6)

    def test_failed_seed_rolls_back_all_rows(self):
        """Leave every fixture table empty when creating a demo discussion fails."""
        with patch.object(demo, "add_discussion", side_effect=RuntimeError("stop")):
            result = self.runner.invoke(args=["seed-demo"])
        self.assertIsInstance(result.exception, RuntimeError)
        self.assertEqual(self.counts(), [0] * 6)
