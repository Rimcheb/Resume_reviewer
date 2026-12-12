"""Verify the web/API boundary and its failure behavior without a live service."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from flask import g
from app_fixtures import create_test_app
from backend.feedback_client import FeedbackClient


class FeedbackClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_test_app({'TESTING': True, 'DATABASE_URL': None,
                               'DATABASE': str(Path(folder.name) / 'web.sqlite'),
                               'SECRET_KEY': 'test-web-key', 'FEEDBACK_API_KEY': 'test-api-key',
                               'FEEDBACK_API_URL': 'http://feedback:10000', 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        self.app.test_cli_runner().invoke(args=['init-db'])

    def test_service_identity_comes_from_session_not_supplied_author(self):
        with self.app.test_request_context('/', headers={'X-User-ID': '9999'}):
            g.user = {'id': 7}
            client = self.app.extensions['feedback']
            with patch('backend.feedback_client.urlopen', return_value=io.BytesIO(b'{"id": 1}')) as send:
                client.create_comment(3, 9999, 'Useful advice')
            sent = send.call_args.args[0]
            self.assertEqual(sent.get_header('X-user-id'), '7')
            self.assertEqual(json.loads(sent.data), {'content': 'Useful advice'})
            self.assertEqual(sent.full_url, 'http://feedback:10000/api/resumes/3/comments')

    def test_web_readiness_sends_the_key_without_a_user_and_handles_rejection(self):
        web = self.app.test_client()
        with patch('backend.feedback_client.urlopen', return_value=io.BytesIO(b'{"status": "ready"}')) as send:
            self.assertEqual(web.get('/ready').status_code, 200)
        sent = send.call_args.args[0]
        self.assertEqual(sent.full_url, 'http://feedback:10000/ready')
        self.assertEqual(sent.get_header('Authorization'), 'Bearer test-api-key')
        self.assertIsNone(sent.get_header('X-user-id'))

        for status in (400, 401, 403, 404):
            error = HTTPError(sent.full_url, status, 'Probe rejected', None, io.BytesIO())
            with self.subTest(status=status), patch('backend.feedback_client.urlopen', side_effect=error):
                response = web.get('/ready')
                self.assertEqual((response.status_code, response.json), (503, {'status': 'unavailable'}))

    def test_web_readiness_rejects_unexpected_payloads(self):
        web = self.app.test_client()
        for body in (b'null', b'[]', b'{"status": "ok"}', b'not JSON'):
            with self.subTest(body=body), patch('backend.feedback_client.urlopen', return_value=io.BytesIO(body)):
                response = web.get('/ready')
                self.assertEqual((response.status_code, response.json), (503, {'status': 'unavailable'}))

    def test_outage_marks_web_unready_and_returns_a_plain_retryable_page(self):
        web = self.app.test_client()
        from backend import database
        with self.app.app_context():
            user = database.create_user('test@example.com', 'unused', 'Test')
        with web.session_transaction() as session:
            session['user_id'] = user['id']
        with patch('backend.feedback_client.urlopen', side_effect=URLError('private-internal-host')):
            self.assertEqual(web.get('/health').status_code, 200)
            self.assertEqual(web.get('/ready').status_code, 503)
            self.assertEqual(web.get('/account').status_code, 200)
            response = web.get('/resumes')
            self.assertEqual(response.status_code, 503)
            self.assertIn('temporarily unavailable', response.text)
            self.assertNotIn('private-internal-host', response.text)
            self.assertNotIn('test-api-key', response.text)

    def test_configured_service_requires_a_key(self):
        with self.assertRaises(RuntimeError):
            FeedbackClient('http://feedback:10000', '')
