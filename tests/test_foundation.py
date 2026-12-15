"""Exercise the app factory and stable public health/static contracts."""

import tempfile
import os
import unittest
from unittest.mock import patch
from pathlib import Path

from app_fixtures import create_test_app


class FoundationTests(unittest.TestCase):
    def setUp(self):
        """Create the first test app in an isolated temporary directory."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = self.make_app('first')
        self.client = self.app.test_client()

    def make_app(self, label):
        """Build a test app with its own labeled database and signing key."""
        app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test-only-'+label,
                          'DATABASE': str(Path(self.temp.name) / (label+'.sqlite'))})
        engine = app.extensions.get('database_engine')
        if engine is not None:
            self.addCleanup(engine.dispose)
        return app

    def test_health_get_returns_json_and_head_has_no_body(self):
        """Check that the health route serves JSON for GET and an empty body for HEAD."""
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {'status': 'ok'})
        self.assertEqual(response.mimetype, 'application/json')
        head = self.client.head('/health')
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.data, b'')

    def test_health_is_read_only(self):
        """Reject write methods on the health endpoint."""
        self.assertEqual(self.client.post('/health').status_code, 405)
        self.assertEqual(self.client.get('/health').json, {'status': 'ok'})

    def test_factory_keeps_configuration_independent(self):
        """Confirm two app factory calls keep separate configuration and storage."""
        other = self.make_app('second')
        self.app.config['FEATURE_FLAG'] = 'first-only'
        self.assertNotIn('FEATURE_FLAG', other.config)
        self.assertNotEqual(self.app.config['SECRET_KEY'], other.config['SECRET_KEY'])
        self.assertEqual(other.test_client().get('/health').json, {'status': 'ok'})

    def test_deployment_settings_do_not_redirect_the_local_fixture(self):
        """Keep the local test fixture on its own database when deployment settings are present."""
        with patch.dict(os.environ, {
            "DATABASE_URL": "invalid-database-url",
            "FEEDBACK_API_URL": "http://feedback.invalid",
            "FEEDBACK_API_KEY": "",
            "VERCEL": "1",
        }):
            app = self.make_app("isolated")
            result = app.test_cli_runner().invoke(args=["init-db"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertTrue(Path(app.config["DATABASE"]).is_file())
            self.assertIs(app.extensions["feedback"], app.extensions["storage"])


    def test_shared_stylesheet_is_served(self):
        """Check that the app serves the shared stylesheet."""
        response = self.client.get('/static/style.css')
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'text/css')
        self.assertIn(b'.container', response.data)


if __name__ == '__main__':
    unittest.main()
