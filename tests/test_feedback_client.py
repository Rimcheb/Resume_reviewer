"""Verify the web/API boundary and its failure behavior without a live service."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from flask import g
from backend.app import create_app
from backend.feedback_client import FeedbackClient


class FeedbackClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app({'TESTING': True, 'DATABASE_URL': None,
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

    def test_comment_request_sends_reply_context_and_leaves_timing_to_the_api(self):
        with self.app.test_request_context('/'):
            g.user = {'id': 7}
            client = self.app.extensions['feedback']
            with patch('backend.feedback_client.urlopen', return_value=io.BytesIO(b'{"id": 1}')) as send:
                client.create_comment(3, 7, 'A reply', 360, 1, 'Old line',
                                      revision_id=2, parent_id=5, review_started_at=12345)
            self.assertEqual(json.loads(send.call_args.args[0].data), {
                'content': 'A reply', 'parent_id': 5, 'revision_id': 2, 'line_number': 1, 'line_text': 'Old line',
            })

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
