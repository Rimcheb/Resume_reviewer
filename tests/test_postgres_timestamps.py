"""Exercise ordering and a legacy timestamp migration on disposable Postgres tables."""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import DateTime, create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database
from backend.app import create_app


@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL for Postgres checks")
class PostgresTimestampTests(unittest.TestCase):
    def setUp(self):
        """Create an isolated Postgres schema for legacy timestamp fixtures."""
        url = make_url(os.environ["TEST_POSTGRES_URL"])
        self.admin = create_engine(url, hide_parameters=True)
        self.addCleanup(self.admin.dispose)
        self.schema = "timestamp_test_" + uuid4().hex
        with self.admin.begin() as connection:
            connection.execute(CreateSchema(self.schema))
        self.addCleanup(self.drop_schema)

        url = url.update_query_dict({"options": f"-csearch_path={self.schema} -cTimeZone=Asia/Tokyo"})
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test",
            "DATABASE_URL": url.render_as_string(hide_password=False),
            "FEEDBACK_API_URL": None,
        })
        self.engine = self.app.extensions["database_engine"]
        self.addCleanup(self.engine.dispose)
        self.run_command("init-db")

    def drop_schema(self):
        """Remove the schema created for this test after its database work is done."""
        with self.admin.begin() as connection:
            connection.execute(DropSchema(self.schema, cascade=True))

    def run_command(self, name):
        """Run a Flask database command and require it to finish successfully."""
        result = self.app.test_cli_runner().invoke(args=[name])
        self.assertEqual(result.exit_code, 0, result.exception or result.output)

    @patch("backend.review_credits.FREE_POSTS", 3)
    def test_legacy_text_upgrade_preserves_instants_and_database_order(self):
        """Convert legacy timestamp text while preserving instants and chronological order."""
        with self.app.app_context():
            owner = database.create_user("owner@example.com", "owner-hash")["id"]
            reviewer = database.create_user("reviewer@example.com", "reviewer-hash")["id"]
            newer = database.create_resume(owner, "Newer public text", "Research", "")["id"]
            older = database.create_resume(owner, "Older public text", "Research", "")["id"]
            newest_comment = database.create_comment(newer, reviewer, "Later review")["id"]
            oldest_comment = database.create_comment(newer, owner, "Earlier follow-up")["id"]
            naive_comment = database.create_comment(newer, reviewer, "Imported review")["id"]

        with self.engine.begin() as connection:
            for table in ("resumes", "comments", "resume_revisions"):
                columns = {column["name"]: column["type"] for column in inspect(connection).get_columns(table)}
                self.assertIsInstance(columns["created_at"], DateTime)
                self.assertTrue(columns["created_at"].timezone)
                connection.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN created_at DROP DEFAULT")
                connection.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN created_at TYPE TEXT")
                connection.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP")

            connection.exec_driver_sql("UPDATE resumes SET created_at = %s WHERE id = %s",
                                       ("2001-11-10 00:05:00+00", newer))
            connection.exec_driver_sql("UPDATE resumes SET created_at = %s WHERE id = %s",
                                       ("2001-11-10 02:00:00+02", older))
            for comment_id, stored in (
                (newest_comment, "2001-11-10 00:05:00+00"),
                (oldest_comment, "2001-11-10 02:00:00+02"),
                (naive_comment, "2001-11-10 00:10:00"),
            ):
                connection.exec_driver_sql("UPDATE comments SET created_at = %s WHERE id = %s", (stored, comment_id))

        self.assertEqual(self.app.test_client().get("/ready").status_code, 503)
        self.run_command("upgrade-postgres")
        self.run_command("upgrade-postgres")
        self.assertEqual(self.app.test_client().get("/ready").status_code, 200)
        with self.app.app_context():
            first_page = database.list_resumes(limit=1)
            self.assertEqual([(row["id"], row["created_at"], row["content"]) for row in first_page],
                             [(newer, "2001-11-10 00:05:00", "Newer public text")])
            second_page = database.list_resumes(limit=1, offset=1)
            self.assertEqual([(row["id"], row["created_at"], row["user_id"]) for row in second_page],
                             [(older, "2001-11-10 00:00:00", owner)])
            comments = database.list_comments(newer)
            self.assertEqual([(row["id"], row["author_id"], row["created_at"]) for row in comments],
                             [(oldest_comment, owner, "2001-11-10 00:00:00"),
                              (newest_comment, reviewer, "2001-11-10 00:05:00"),
                              (naive_comment, reviewer, "2001-11-10 00:10:00")])
            self.assertEqual(database.get_user_by_id(reviewer)["password_hash"], "reviewer-hash")
            self.assertEqual(database.review_balance(reviewer)["given"], 1)
            new_row = database.create_resume(owner, "Saved after upgrade", "Research", "")
            self.assertGreater(new_row["created_at"], first_page[0]["created_at"])
