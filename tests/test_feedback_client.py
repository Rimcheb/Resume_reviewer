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
from backend import database
from backend.comments import resume_version
from backend.feedback_client import FeedbackClient


class FeedbackClientTests(unittest.TestCase):
    def setUp(self):
        """Build a web app wired to a test feedback-service URL and key."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_test_app({'TESTING': True, 'DATABASE_URL': None,
                               'DATABASE': str(Path(folder.name) / 'web.sqlite'),
                               'SECRET_KEY': 'test-web-key', 'FEEDBACK_API_KEY': 'test-api-key',
                               'FEEDBACK_API_URL': 'http://feedback:10000', 'SESSION_COOKIE_SECURE': False,
                               'WTF_CSRF_ENABLED': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        self.app.test_cli_runner().invoke(args=['init-db'])

    def comment_form(self, *, peer=False):
        """Return a signed-in browser and a two-line résumé owned by the user or a peer."""
        with self.app.app_context():
            user = database.create_user('author@example.com', 'unused', 'Author')
        resume = {'id': 3, 'user_id': user['id'] + int(peer), 'content': 'First line\nOld line',
                  'target_field': 'Research', 'share_token': None}
        web = self.app.test_client()
        with web.session_transaction() as session:
            session['user_id'] = user['id']
        return web, resume

    def post_comment(self, web, fields, *responses):
        """Submit the web comment form with scripted responses from the feedback service."""
        results = [io.BytesIO(json.dumps(value).encode()) if isinstance(value, dict) else value
                   for value in responses]
        with patch('backend.feedback_client.urlopen', side_effect=results):
            return web.post('/resumes/3/comments', data=fields)

    def comment_error(self, status, body=b'{"error":"Bad Request"}'):
        """Build a feedback-service HTTP error with the supplied status and body."""
        return HTTPError('http://feedback:10000/api/resumes/3/comments', status, 'Rejected',
                         None, io.BytesIO(body))

    def test_rejected_owner_followup_keeps_the_draft_without_a_timer_prompt(self):
        """Keep an owner's draft and show a retry message when the service rejects it."""
        web, resume = self.comment_form()
        draft = {'comment': 'Please clarify the next steps.'}
        for body in (b'{"error":"Bad Request"}', b'not JSON'):
            with self.subTest(body=body):
                response = self.post_comment(web, draft, resume, self.comment_error(400, body))
                self.assertEqual(response.status_code, 400)
                self.assertIn(draft['comment'], response.text)
                self.assertIn('Check your comment and try posting this draft again.', response.text)
                self.assertNotIn('Your review may already be posted.', response.text)
                self.assertNotIn('Open the resume in a new tab', response.text)

    def test_changed_line_refreshes_the_form_and_allows_a_corrected_retry(self):
        """Refresh the changed résumé, clear the old line choice, and accept a corrected retry."""
        web, resume = self.comment_form()
        current_resume = {**resume, 'content': 'Updated first line'}
        draft = {'comment': 'Please clarify the next steps.', 'line': '2', 'version': resume_version(resume)}
        response = self.post_comment(web, draft, resume, self.comment_error(400), current_resume)
        self.assertEqual(response.status_code, 400)
        self.assertIn(draft['comment'], response.text)
        self.assertIn('The resume changed while you were posting.', response.text)
        self.assertIn(f'name="version" value="{resume_version(current_resume)}"', response.text)
        self.assertIn('max="1" value=""', response.text)
        self.assertIn('target="_blank" rel="noopener">Open the resume in a new tab', response.text)
        self.assertNotIn('Your review may already be posted.', response.text)

        corrected = {**draft, 'line': '1', 'version': resume_version(current_resume)}
        retried = self.post_comment(web, corrected, current_resume, {'id': 17})
        self.assertEqual((retried.status_code, retried.location), (303, '/resumes/3#comment-17'))

    def test_only_review_timer_errors_remove_the_countdown_and_suggest_reopening(self):
        """Keep the draft on rejection and show the reopen prompt only for timer errors."""
        web, resume = self.comment_form(peer=True)
        draft = {'line': '1', 'clarity': 'My review draft', 'formatting': 'Use shorter headings.',
                 'role_fit': 'Mention the intended role.', 'top_changes': 'Lead with your result.'}
        cases = (
            (400, b'{"error":"Bad Request"}', False),
            (400, b'{"code":"review_timer_not_ready"}', True),
            (409, b'{"error":"Conflict"}', True),
        )
        for status, body, stale in cases:
            with self.subTest(status=status, body=body):
                reply = self.comment_error(status, body)
                with patch('backend.database.get_review_start', return_value=100):
                    response = self.post_comment(web, draft, resume, reply, resume)
                self.assertEqual(response.status_code, 400)
                self.assertIn(draft['clarity'], response.text)
                self.assertEqual('Your review may already be posted.' in response.text, stale)
                self.assertEqual('target="_blank" rel="noopener">Open the resume in a new tab' in response.text, stale)
                self.assertEqual('id="review-timer"' in response.text, not stale)

    def test_timer_conflict_checks_that_the_resume_still_exists(self):
        """Show a 404 page when checking the résumé after a timer conflict finds it gone."""
        web, resume = self.comment_form(peer=True)
        draft = {'line': '1', 'clarity': 'My review draft', 'formatting': 'Use shorter headings.',
                 'role_fit': 'Mention the intended role.', 'top_changes': 'Lead with your result.'}
        with patch('backend.database.get_review_start', return_value=100):
            response = self.post_comment(web, draft, resume, self.comment_error(409), self.comment_error(404))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Your review may already be posted.', response.text)

    def test_service_identity_comes_from_session_not_supplied_author(self):
        """Confirm the outbound request uses session identity instead of the given author ID."""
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
        """Send the service key without user context and report unready if the feedback API rejects it."""
        web = self.app.test_client()
        with patch('backend.feedback_client.urlopen', return_value=io.BytesIO(b'{"status": "ready"}')) as send:
            self.assertEqual(web.get('/ready').status_code, 200)
        sent = send.call_args.args[0]
        self.assertEqual(sent.full_url, 'http://feedback:10000/ready')
        self.assertEqual(sent.get_header('Authorization'), 'Bearer test-api-key')
        self.assertIsNone(sent.get_header('X-user-id'))
        self.assertIsNone(sent.get_header('X-share-tokens'))

        for status in (400, 401, 403, 404, 409):
            error = HTTPError(sent.full_url, status, 'Probe rejected', None, io.BytesIO())
            with self.subTest(status=status), patch('backend.feedback_client.urlopen', side_effect=error):
                response = web.get('/ready')
                self.assertEqual((response.status_code, response.json), (503, {'status': 'unavailable'}))

    def test_web_readiness_rejects_unexpected_payloads(self):
        """Report unready on malformed JSON or an unexpected readiness payload."""
        web = self.app.test_client()
        for body in (b'null', b'[]', b'{"status": "ok"}', b'not JSON'):
            with self.subTest(body=body), patch('backend.feedback_client.urlopen', return_value=io.BytesIO(body)):
                response = web.get('/ready')
                self.assertEqual((response.status_code, response.json), (503, {'status': 'unavailable'}))

    def test_comment_request_sends_reply_context_and_leaves_timing_to_the_api(self):
        """Send the parent, revision, and line context while the service owns the timer."""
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
        """Check that an API outage makes the web app unready and shows a retry message."""
        web = self.app.test_client()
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
        """Reject feedback-service configuration without an authentication key."""
        with self.assertRaises(RuntimeError):
            FeedbackClient('http://feedback:10000', '')
