"""Exercise PostgreSQL review-credit changes in an isolated schema."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database
from backend.app import create_app


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresReviewCreditTests(unittest.TestCase):
    def setUp(self):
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
        with self.admin.begin() as connection:
            connection.execute(DropSchema(self.schema, cascade=True))

    def test_two_withdrawals_remove_the_last_review_credit(self):
        cleanup_checked = Barrier(2, timeout=6)

        def pause_after_credit_cleanup(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("DELETE FROM review_credits") and "EXISTS" in statement:
                try:
                    cleanup_checked.wait()
                except BrokenBarrierError:
                    # With a résumé row lock the second withdrawal waits until the first commits.
                    return

        def withdraw(comment_id):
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
        with self.app.app_context():
            self.assertTrue(database.delete_resume(self.resume))
            self.assertEqual(database.review_balance(self.reviewer)["given"], 1)

