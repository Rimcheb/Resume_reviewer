"""Exercise claim uniqueness and replacement on an isolated Postgres schema."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database, sqlite_storage
from backend.app import create_app


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresClaimTests(unittest.TestCase):
    def setUp(self):
        """Create a disposable schema and three members for this test."""
        url = make_url(os.environ["TEST_POSTGRES_URL"])
        admin = create_engine(url, hide_parameters=True)
        self.addCleanup(admin.dispose)
        schema = "claims_" + uuid4().hex
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop_schema():
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop_schema)
        isolated = url.update_query_dict({"options": f"-csearch_path={schema} -cTimeZone=Asia/Tokyo"})
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "local-only", "FEEDBACK_API_URL": None,
            "DATABASE_URL": isolated.render_as_string(hide_password=False),
        })
        self.engine = self.app.extensions["database_engine"]
        self.addCleanup(self.engine.dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner, self.peer, self.other = [
                database.create_user(f"{name}@example.test", "unused")["id"]
                for name in ("owner", "first", "second")
            ]
            self.resume = database.create_resume(self.owner, "Example", "Finance", "")["id"]

    def expire_claims(self):
        """Move existing deadlines into the past without touching their stored status."""
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE review_claims SET due_at = '2000-01-01 00:00:00'")

    def test_single_open_claim_and_reassignment_after_expiry(self):
        """Reject a second reviewer until the résumé's first claim expires."""
        with self.app.app_context():
            self.assertEqual(database.claim_review(self.resume, self.peer, 48)["reviewer_id"], self.peer)
            self.assertIsNone(database.claim_review(self.resume, self.other, 48))
            self.assertEqual(database.list_resumes(viewer_id=self.other), [])
        self.expire_claims()
        with self.app.app_context():
            self.assertEqual(database.get_reliability(self.peer)["expired"], 1)
            self.assertEqual(database.list_resumes(viewer_id=self.other)[0]["id"], self.resume)
            self.assertEqual(database.claim_review(self.resume, self.other, 48)["reviewer_id"], self.other)
            self.assertEqual(database.get_reliability(self.peer)["expired"], 1)

    def test_one_reviewer_cannot_claim_two_resumes_concurrently(self):
        """Let one concurrent claim through and free its slot at expiry."""
        with self.app.app_context():
            second = database.create_resume(self.other, "Second résumé", "Finance", "")["id"]
        ready = Barrier(2, timeout=10)

        def claim(resume_id):
            """Start a claim in its own database session."""
            with self.app.app_context():
                ready.wait()
                try:
                    return database.claim_review(resume_id, self.peer, 48)
                except database.ReviewerAlreadyHasClaim:
                    return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            claims = list(executor.map(claim, (self.resume, second)))
        claimed = [row["resume_id"] for row in claims if row is not None]
        self.assertEqual(len(claimed), 1)
        available, = {self.resume, second} - set(claimed)
        with self.app.app_context():
            self.assertIsNone(database.get_open_claim(available))
        self.expire_claims()
        with self.app.app_context():
            self.assertEqual(database.claim_review(available, self.peer, 48)["resume_id"], available)
            self.assertEqual(database.get_reliability(self.peer)["expired"], 1)
