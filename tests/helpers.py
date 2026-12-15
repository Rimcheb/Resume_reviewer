"""Disposable SQLite examples for tests. No deployment connections or real accounts."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import database, sqlite_storage
from backend.app import create_app
from backend.sqlite_upgrade import upgrade_db


def local_app(case):
    """Give a unittest case a new database path and dispose its engine before cleanup."""
    case.temp = tempfile.TemporaryDirectory()
    case.addCleanup(case.temp.cleanup)
    case.path = str(Path(case.temp.name) / "fixture.sqlite")
    with patch.dict(os.environ, {"VERCEL": ""}):
        case.app = create_app({
            "TESTING": True, "SECRET_KEY": "test-key", "SESSION_COOKIE_SECURE": False,
            "DATABASE": case.path, "DATABASE_URL": None, "FEEDBACK_API_URL": None,
        })
    case.addCleanup(case.app.extensions["database_engine"].dispose)


def signed_in_member(app, email, name):
    """Create a member and an independent signed-in client for that member."""
    with app.app_context():
        member = database.create_user(email, "unused", name)
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = member["id"]
    return member, client


class DiscussionFixture:
    """A member, a peer and one unrated comment, with optional owner rating."""

    def setUp(self):
        """Create a signed-in owner and peer with a résumé and one unrated comment."""
        local_app(self)
        with self.app.app_context():
            sqlite_storage.init_db()
        self.owner, self.client = signed_in_member(self.app, "private-owner@example.com", "Alex")
        self.peer, self.peer_client = signed_in_member(self.app, "private-peer@example.com", "Sam")
        with self.app.app_context():
            self.resume = database.create_resume(self.owner["id"], "Resume text", "Software", "")
            self.comment = database.create_comment(self.resume["id"], self.peer["id"], "Add project details")

    def login(self, user_id):
        """Replace the shared browser session with the given member’s session."""
        with self.client.session_transaction() as session:
            session.clear()
            session["user_id"] = user_id

    def rate_comment(self, helpful=1):
        """Record the owner’s helpfulness choice on the fixture comment."""
        with self.app.app_context():
            database.save_rating(self.comment["id"], self.owner["id"], helpful)


def upgrade_sample(case):
    """Build the four historical tables in an empty file and upgrade only this fixture."""
    local_app(case)
    with closing(sqlite3.connect(case.path)) as connection:
        connection.executescript(Path(__file__).with_name("schema_v2.sql").read_text(encoding="utf8"))
    backup = Path(case.temp.name) / "v2-backup.sqlite"
    with case.app.app_context():
        case.assertTrue(upgrade_db(backup))
    return backup
