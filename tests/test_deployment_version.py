"""Check build identification and detection of an outdated deployment."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app_fixtures import create_test_app
from scripts.check_deployment import check_deployment

COMMIT = "a" * 40


class DeploymentVersionTests(unittest.TestCase):
    def test_version_works_with_a_session_and_no_database(self):
        """Confirm the version endpoint responds with a session and no available database."""
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "missing.sqlite"
            app = create_test_app({"TESTING": True, "SECRET_KEY": "test-only",
                                   "DATABASE_URL": "", "DATABASE": str(database),
                                   "SESSION_COOKIE_SECURE": False, "APP_COMMIT_SHA": COMMIT})
            self.addCleanup(app.extensions["database_engine"].dispose)
            client = app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 1
            response = client.get("/version")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json, {"commit": COMMIT})
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertFalse(database.exists())
            for value in (None, "", "not-a-commit"):
                with self.subTest(value=value):
                    app.config["APP_COMMIT_SHA"] = value
                    self.assertEqual(client.get("/version").json, {"commit": "unknown"})

    def test_deployment_check_rejects_an_old_or_unknown_version(self):
        """Check that deployment verification rejects stale or unknown commit versions."""
        # These responses replace HTTP calls; no public site or real database is used.
        for deployed in (COMMIT, "b" * 40, "unknown", None):
            with self.subTest(deployed=deployed):
                login = io.BytesIO(b"Resume Reviewer")
                login.url = "https://example.com/login"
                responses = [login, io.BytesIO(b'{"status":"ok"}'),
                             io.BytesIO(b'{"status":"ready"}'),
                             io.BytesIO(json.dumps({"commit": deployed}).encode())]
                with patch("scripts.check_deployment.urlopen", side_effect=responses), redirect_stdout(io.StringIO()):
                    if deployed == COMMIT:
                        check_deployment("https://example.com", COMMIT)
                    else:
                        with self.assertRaisesRegex(ValueError, "does not match"):
                            check_deployment("https://example.com", COMMIT)


if __name__ == "__main__":
    unittest.main()
