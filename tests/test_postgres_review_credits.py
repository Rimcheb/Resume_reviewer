"""Exercise PostgreSQL review-credit changes in an isolated schema."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError, Event
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database, sqlite_storage
from backend.app import create_app


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresReviewCreditTests(unittest.TestCase):
    def setUp(self):
        """Seed two reviews sharing one credit in a fresh PostgreSQL schema."""
        url = make_url(os.environ["TEST_POSTGRES_URL"])
        self.admin = create_engine(url, hide_parameters=True)
        self.addCleanup(self.admin.dispose)
        self.schema = "review_credit_test_" + uuid4().hex
        with self.admin.begin() as connection:
            connection.execute(CreateSchema(self.schema))
        self.addCleanup(self.drop_schema)

        url = url.update_query_dict({"options": f"-csearch_path={self.schema}"})
        self.app = create_app({
            "SECRET_KEY": "test",
            "TESTING": True,
            "FEEDBACK_API_URL": None,
            "DATABASE_URL": url.render_as_string(hide_password=False),
        })
        self.engine = self.app.extensions["database_engine"]
        self.addCleanup(self.engine.dispose)
        result = self.app.test_cli_runner().invoke(args=["init-db"])
        self.assertEqual(result.exit_code, 0, result.exception or result.output)
        with self.app.app_context():
            owner = database.create_user("owner@example.com", "hash")["id"]
            self.reviewer = database.create_user("reviewer@example.com", "hash")["id"]
            self.resume = database.create_resume(owner, "Shared resume", "Research", "")["id"]
            self.comments = [
                database.create_comment(self.resume, self.reviewer, f"Review {number}")["id"]
                for number in range(2)
            ]
            self.assertEqual(database.review_balance(self.reviewer)["given"], 1)

    def drop_schema(self):
        """Remove the isolated test schema and its data."""
        with self.admin.begin() as connection:
            connection.execute(DropSchema(self.schema, cascade=True))

    def test_two_withdrawals_remove_the_last_review_credit(self):
        """Remove the shared credit when both reviews are withdrawn concurrently."""
        cleanup_checked = Barrier(2, timeout=6)

        def pause_after_credit_cleanup(connection, cursor, statement, parameters, context, executemany):
            """Wait at credit cleanup so an unserialized second withdrawal can overlap."""
            if statement.startswith("DELETE FROM review_credits") and "EXISTS" in statement:
                try:
                    cleanup_checked.wait()
                except BrokenBarrierError:
                    # With a résumé row lock the second withdrawal waits until the first commits.
                    return

        def withdraw(comment_id):
            """Withdraw a review in this worker's own app context."""
            with self.app.app_context():
                return database.delete_comment(comment_id)

        event.listen(self.engine, "after_cursor_execute", pause_after_credit_cleanup)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                self.assertEqual(list(workers.map(withdraw, self.comments)), [True, True])
        finally:
            event.remove(self.engine, "after_cursor_execute", pause_after_credit_cleanup)

        with self.app.app_context():
            self.assertEqual(database.list_comments(self.resume), [])
            self.assertEqual(database.review_balance(self.reviewer)["given"], 0)

    def test_owner_removing_resume_keeps_earned_credit(self):
        """Keep the reviewer's earned credit when the résumé owner deletes the résumé."""
        with self.app.app_context():
            self.assertTrue(database.delete_resume(self.resume))
            self.assertEqual(database.review_balance(self.reviewer)["given"], 1)

    def test_timer_start_waits_until_resume_deletion_finishes(self):
        """Check that timer creation waits for résumé deletion and leaves no timer behind."""
        timers_cleared = Event()
        start_attempted = Event()
        finish_deletion = Event()

        def pause_after_timer_cleanup(connection, cursor, statement, parameters, context, executemany):
            """Pause deletion after it clears timers and before it commits."""
            if statement.startswith("DELETE FROM review_starts"):
                timers_cleared.set()
                if not finish_deletion.wait(20):
                    raise TimeoutError("The test did not let résumé deletion finish.")

        def delete_resume():
            """Delete the fixture résumé in the deletion worker's app context."""
            with self.app.app_context():
                return database.delete_resume(self.resume)

        def start_review():
            """Signal the timer attempt and start a review in a separate app context."""
            with self.app.app_context():
                start_attempted.set()
                return database.start_review(self.resume, self.reviewer, 123456)

        event.listen(self.engine, "after_cursor_execute", pause_after_timer_cleanup)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                deletion = workers.submit(delete_resume)
                try:
                    self.assertTrue(timers_cleared.wait(15))
                    start = workers.submit(start_review)
                    self.assertTrue(start_attempted.wait(15))
                    with self.assertRaises(TimeoutError):
                        start.result(timeout=2)
                finally:
                    finish_deletion.set()
                self.assertTrue(deletion.result(timeout=15))
                self.assertIsNone(start.result(timeout=15))
        finally:
            event.remove(self.engine, "after_cursor_execute", pause_after_timer_cleanup)

        with self.app.app_context():
            self.assertIsNone(database.get_resume_by_id(self.resume))
            self.assertIsNone(database.get_review_start(self.resume, self.reviewer))
            self.assertEqual(database.review_balance(self.reviewer)["given"], 1)

    def test_owner_follow_up_waiting_on_a_deleted_resume_returns_none(self):
        """Return None and leave no comment when a pending follow-up loses to deletion."""
        deletion_written = Event()
        follow_up_lock = Event()
        finish_deletion = Event()

        def pause_after_delete(connection, cursor, statement, parameters, context, executemany):
            """Hold the deletion transaction open after it removes the résumé row."""
            if statement.startswith("DELETE FROM resumes "):
                deletion_written.set()
                if not finish_deletion.wait(20):
                    raise TimeoutError("The test did not let the resume deletion commit.")

        def observe_follow_up_lock(connection, cursor, statement, parameters, context, executemany):
            """Signal when the follow-up attempts to lock the résumé row."""
            if deletion_written.is_set() and "FROM resumes" in statement and "FOR NO KEY UPDATE" in statement:
                follow_up_lock.set()

        def delete_resume():
            """Delete the fixture résumé in the deletion worker's app context."""
            with self.app.app_context():
                return database.delete_resume(self.resume)

        def post_follow_up():
            """Attempt the owner follow-up and check that its transaction ends."""
            with self.app.app_context():
                resume = database.get_resume_by_id(self.resume)
                self.assertIsNotNone(resume)
                comment = database.create_comment(self.resume, resume["user_id"], "Owner follow-up")
                self.assertFalse(sqlite_storage.get_db().in_transaction())
                return comment

        event.listen(self.engine, "after_cursor_execute", pause_after_delete)
        event.listen(self.engine, "before_cursor_execute", observe_follow_up_lock)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                deletion = workers.submit(delete_resume)
                try:
                    self.assertTrue(deletion_written.wait(15))
                    follow_up = workers.submit(post_follow_up)
                    self.assertTrue(follow_up_lock.wait(15))
                    with self.assertRaises(TimeoutError):
                        follow_up.result(timeout=1)
                finally:
                    finish_deletion.set()
                self.assertTrue(deletion.result(timeout=15))
                self.assertIsNone(follow_up.result(timeout=15))
        finally:
            event.remove(self.engine, "before_cursor_execute", observe_follow_up_lock)
            event.remove(self.engine, "after_cursor_execute", pause_after_delete)

        with self.app.app_context():
            self.assertIsNone(database.get_resume_by_id(self.resume))
            self.assertEqual(database.list_comments(self.resume), [])
            self.assertIsNone(database.get_review_start(self.resume, self.reviewer))
            self.assertEqual(database.review_balance(self.reviewer)["given"], 1)
