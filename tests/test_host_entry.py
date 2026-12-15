"""Check the deployment entry point without contacting any host or database."""

import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from backend.feedback_client import FeedbackClient


class HostedEntryTests(unittest.TestCase):
    def start(self, **settings):
        environment = {
            "VERCEL": "1",
            "DATABASE_URL": "postgresql://localhost/unused",
            **settings,
        }
        with patch.dict(os.environ, environment, clear=True):
            app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "app.py"))["app"]
        self.addCleanup(app.extensions["database_engine"].dispose)
        return app

    def test_web_defaults_to_the_existing_combined_service(self):
        app = self.start(SECRET_KEY="local-only")
        self.assertIs(app.extensions["feedback"], app.extensions["storage"])
        self.assertEqual(app.test_client().get("/login").status_code, 200)

    def test_web_uses_the_remote_client_only_when_configured(self):
        app = self.start(RESUME_SERVICE="web", SECRET_KEY="local-only",
                         FEEDBACK_API_URL="https://api.example.test/", FEEDBACK_API_KEY="local-test")
        self.assertIsInstance(app.extensions["feedback"], FeedbackClient)
        self.assertEqual(app.extensions["feedback"].url, "https://api.example.test")

    def test_feedback_serves_only_the_api_and_requires_authentication(self):
        app = self.start(RESUME_SERVICE="feedback", FEEDBACK_API_KEY="local-test")
        self.assertNotIn("/login", {rule.rule for rule in app.url_map.iter_rules()})
        client = app.test_client()
        self.assertEqual(client.get("/health").json["service"], "feedback")
        self.assertEqual(client.get("/api/resumes").status_code, 401)

    def test_invalid_settings_stop_startup(self):
        for settings in (
            {"RESUME_SERVICE": "typo"},
            {"RESUME_SERVICE": "feedback", "FEEDBACK_API_KEY": "local-test", "DATABASE_URL": ""},
            {"RESUME_SERVICE": "feedback", "FEEDBACK_API_KEY": "local-test",
             "FEEDBACK_API_URL": "https://api.example.test"},
            {"RESUME_SERVICE": "feedback"},
            {"FEEDBACK_API_URL": "https://api.example.test"},
        ):
            with self.subTest(settings=settings), self.assertRaises(RuntimeError):
                self.start(SECRET_KEY="local-only", **settings)

    def test_hosted_web_requires_a_plain_https_origin(self):
        for url in ("http://example.test", "https://user@example.test", "https://example.test/api",
                    "https://example.test?query=1", "https://example.test/#fragment", "https://"):
            with self.subTest(url=url), self.assertRaisesRegex(RuntimeError, "HTTPS origin"):
                self.start(SECRET_KEY="local-only", FEEDBACK_API_KEY="local-test", FEEDBACK_API_URL=url)
