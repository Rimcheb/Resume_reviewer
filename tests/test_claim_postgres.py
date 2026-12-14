"""Exercise claim uniqueness and replacement on an isolated Postgres schema."""

import os
import unittest
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database, sqlite_storage
from backend.app import create_app


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresClaimTests(unittest.TestCase):
    def test_single_open_claim_and_reassignment_after_expiry(self):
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
        app = create_app({
            "TESTING": True, "SECRET_KEY": "local-only", "FEEDBACK_API_URL": None,
            "DATABASE_URL": isolated.render_as_string(hide_password=False),
        })
        engine = app.extensions["database_engine"]
        self.addCleanup(engine.dispose)
        with app.app_context():
            sqlite_storage.init_db()
            owner, peer, other = [
                database.create_user(f"{name}@example.test", "unused")["id"]
                for name in ("owner", "first", "second")
            ]
            resume = database.create_resume(owner, "Example", "Finance", "")["id"]
            self.assertEqual(database.claim_review(resume, peer, 48)["reviewer_id"], peer)
            self.assertIsNone(database.claim_review(resume, other, 48))
            self.assertEqual(database.list_resumes(viewer_id=other), [])
        with engine.begin() as connection:
            connection.exec_driver_sql("UPDATE review_claims SET due_at = '2000-01-01 00:00:00'")
        with app.app_context():
            self.assertEqual(database.get_reliability(peer)["expired"], 1)
            self.assertEqual(database.list_resumes(viewer_id=other)[0]["id"], resume)
            self.assertEqual(database.claim_review(resume, other, 48)["reviewer_id"], other)
            self.assertEqual(database.get_reliability(peer)["expired"], 1)
