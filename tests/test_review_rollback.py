"""Fail after SQL writes and check that a retry starts from the last good state."""

import inspect
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

from backend import database, sqlite_storage
from backend.app import create_app


class ReviewRollbackTests(unittest.TestCase):
    def setUp(self):
        """Create a timed review fixture in a disposable SQLite database."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        app = create_app({
            "TESTING": True, "SECRET_KEY": "tests-only",
            "DATABASE": str(Path(folder) / "reviews.sqlite"),
            "DATABASE_URL": None, "FEEDBACK_API_URL": None,
        })
        self.addCleanup(app.extensions["database_engine"].dispose)
        self.enterContext(app.app_context())
        sqlite_storage.init_db()
        self.owner = database.create_user("owner@example.test", "unused")["id"]
        self.reviewer = database.create_user("reviewer@example.test", "unused")["id"]
        self.resume = database.create_resume(self.owner, "Example", "Finance", "")["id"]
        self.started_at = 1000
        database.start_review(self.resume, self.reviewer, self.started_at)

    @contextmanager
    def fail_commit(self):
        """Keep the same request session alive so teardown cannot mask missing rollback."""
        session = sqlite_storage.get_db()

        def interrupt(transaction):
            """Flush pending writes and raise the test error before the transaction commits."""
            transaction.flush()
            raise SQLAlchemyError("Interrupted before commit")

        event.listen(session, "before_commit", interrupt)
        try:
            with self.assertRaisesRegex(SQLAlchemyError, "Interrupted before commit"):
                yield
        finally:
            event.remove(session, "before_commit", interrupt)
        self.assertFalse(session.in_transaction())

    def post_review(self):
        """Save a review against the fixture’s current timer."""
        # Supply the seeded timer on builds that compare its exact start during the write.
        timing = {"review_seconds": 300}
        if "review_started_at" in inspect.signature(database.create_comment).parameters:
            timing["review_started_at"] = self.started_at
        return database.create_comment(
            self.resume, self.reviewer, "Explain your result.", **timing
        )["id"]

    def test_failed_review_keeps_timer_and_does_not_award_credit(self):
        """Roll back the review and credit together and leave the timer available for retry."""
        with self.fail_commit():
            self.post_review()
        self.assertEqual(database.list_comments(self.resume), [])
        self.assertEqual(database.review_balance(self.reviewer)["given"], 0)
        self.assertEqual(database.get_review_start(self.resume, self.reviewer), self.started_at)

        self.post_review()
        self.assertEqual(len(database.list_comments(self.resume)), 1)
        self.assertEqual(database.review_balance(self.reviewer)["given"], 1)
        self.assertIsNone(database.get_review_start(self.resume, self.reviewer))

    def test_failed_rating_change_preserves_score_until_retry(self):
        """Keep the original rating and score after a failed save, then verify the retried change."""
        review = self.post_review()
        database.save_rating(review, self.owner, 1)
        database.save_specificity(review, self.owner, 1)
        with self.fail_commit():
            database.save_rating(review, self.owner, 0)
        self.assertEqual(database.get_reputation(self.reviewer)["percentage"], 100)
        self.assertEqual(database.list_ratings(self.resume)[review], {"helpful": 1, "specific": 1})

        database.save_rating(review, self.owner, 0)
        score = database.get_reputation(self.reviewer)
        self.assertEqual((score["total"], score["percentage"], score["specific"]), (1, 0, 1))

    def test_failed_withdrawal_preserves_review_rating_and_credit(self):
        """Keep the review, rating, and credit if withdrawal fails and remove them on retry."""
        review = self.post_review()
        database.save_rating(review, self.owner, 1)
        with self.fail_commit():
            database.delete_comment(review)
        self.assertEqual(database.get_comment_by_id(review)["content"], "Explain your result.")
        self.assertEqual(database.get_reputation(self.reviewer)["total"], 1)
        self.assertEqual(database.review_balance(self.reviewer)["given"], 1)

        self.assertTrue(database.delete_comment(review))
        self.assertEqual(database.list_comments(self.resume), [])
        self.assertEqual(database.list_ratings(self.resume), {})
        self.assertEqual(database.review_balance(self.reviewer)["given"], 0)
