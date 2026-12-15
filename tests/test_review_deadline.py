import re
import time
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy.exc import OperationalError

from backend.app import create_app
from backend import database, feedback_api, sqlite_storage

REVIEW = {'clarity': 'Fix typos', 'formatting': 'One page', 'role_fit': 'Add SQL', 'top_changes': '1. Lead with impact', 'line': '1'}


class ReviewDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'db.sqlite')
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE_URL': None, 'FEEDBACK_API_URL': None,
                               'DATABASE': self.path, 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.other = database.create_user('other@example.com', 'x', 'Kim')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
        self.client = self.login(self.peer)
        with self.app.app_context():
            database.start_review(self.resume, self.peer, int(time.time()) - 600)

    def login(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = user_id
        return client

    def raw(self, sql):
        connection = sqlite3.connect(self.path)
        with connection:
            connection.execute(sql)
        connection.close()

    def reliability(self):
        with self.app.app_context():
            return database.get_reliability(self.peer)

    def test_late_review_counts_as_missed_without_any_page_visit(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        self.raw("UPDATE review_claims SET due_at = datetime('now', '-1 minute')")  # deadline passed, nobody browsed
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        self.assertEqual((self.reliability()['done'], self.reliability()['expired']), (0, 1))

    def test_on_time_review_counts_as_done(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        self.assertEqual((self.reliability()['done'], self.reliability()['expired']), (1, 0))

    def test_active_claim_limits_reviewer_until_the_review_is_posted(self):
        """Keep a second résumé available until the first claim is finished."""
        with self.app.app_context():
            second = database.create_resume(self.other, "Second résumé", "Research", "")["id"]
        self.assertEqual(self.client.post(f"/resumes/{self.resume}/claim").status_code, 303)
        denied = self.client.post(f"/resumes/{second}/claim", follow_redirects=True)
        self.assertIn("You already have an active review claim", denied.text)
        with self.app.app_context():
            self.assertIsNone(database.get_open_claim(second))
            self.assertIn(second, [resume["id"] for resume in database.list_resumes(viewer_id=self.owner)])
        self.assertEqual(self.client.post(f"/resumes/{self.resume}/comments", data=REVIEW).status_code, 303)
        self.assertEqual(self.client.post(f"/resumes/{second}/claim").status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_open_claim(second)["reviewer_id"], self.peer)

    def test_competing_claim_gets_already_claimed_not_500(self):
        locker = sqlite3.connect(self.path, isolation_level=None)
        locker.execute('BEGIN IMMEDIATE')                     # another claim holds the write lock
        locker.execute(f"INSERT INTO review_claims (resume_id, reviewer_id, due_at) "
                       f"VALUES ({self.resume}, {self.other}, datetime('now', '+48 hours'))")
        try:
            response = self.client.post(f'/resumes/{self.resume}/claim')  # the claim itself, while locked
        finally:
            locker.execute('COMMIT')
            locker.close()
        self.assertEqual(response.status_code, 503)
        self.assertIn('Please try again', response.get_data(as_text=True))
        response = self.client.post(f'/resumes/{self.resume}/claim', follow_redirects=True)  # after it committed
        self.assertIn('already reviewing', response.get_data(as_text=True))

    def test_private_claim_follows_the_same_audience_as_the_resume(self):
        with self.app.app_context():
            record = database.create_resume(self.other, 'Private text', 'Research', '', share_token='review-invite')
        url = f"/resumes/{record['id']}/claim"
        self.assertEqual(self.client.post(url).status_code, 404)
        with self.app.app_context():
            self.assertIsNone(database.get_open_claim(record['id']))
        self.client.get('/r/review-invite', follow_redirects=True)
        self.assertEqual(self.client.post(url).status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_open_claim(record['id'])['reviewer_id'], self.peer)

    def test_storage_failure_asks_to_retry_without_recording_a_claim(self):
        real_flush = sqlite_storage.Session.flush

        def fail_claim(session, *args, **kwargs):
            if any(isinstance(row, sqlite_storage.ReviewClaim) for row in session.new):
                raise OperationalError('save', {}, OSError())
            return real_flush(session, *args, **kwargs)

        with mock.patch.object(sqlite_storage.Session, 'flush', fail_claim):
            response = self.client.post(f'/resumes/{self.resume}/claim')
        self.assertEqual(response.status_code, 503)
        self.assertIn('Please try again', response.get_data(as_text=True))
        self.assertNotIn('already reviewing', response.get_data(as_text=True))
        with self.app.app_context():
            self.assertIsNone(database.get_open_claim(self.resume))

    def test_review_and_claim_outcome_commit_together(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        with mock.patch.object(sqlite_storage, 'case', side_effect=OperationalError('settle', {}, Exception())):
            with self.assertRaises(OperationalError):
                self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        with self.app.app_context():
            self.assertEqual(database.list_comments(self.resume), [])
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        with self.app.app_context():
            self.assertEqual(len(database.list_comments(self.resume)), 1)
        self.assertEqual(self.reliability()['done'], 1)

    def test_on_time_waits_for_three_resolved_claims(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        page = self.login(self.owner).get(f'/reviewers/{self.peer}').get_data(as_text=True)
        self.assertIn('finished or missed claims (1 so far)', page)
        self.assertNotIn('(100%)', page)


    def test_expiry_hides_only_until_deadline_and_allows_reassignment(self):
        path = f'/resumes/{self.resume}/claim'
        self.assertEqual(self.login(self.owner).post(path).status_code, 403)
        self.assertEqual(self.client.post(path).status_code, 303)
        with self.app.app_context():
            claim = database.get_open_claim(self.resume)
            self.assertEqual(claim['reviewer_id'], self.peer)
            self.assertEqual(database.list_resumes(viewer_id=self.other), [])
            self.assertEqual(database.list_resumes(viewer_id=self.owner)[0]['id'], self.resume)
            self.assertEqual(database.list_resumes(viewer_id=self.peer)[0]['id'], self.resume)
        self.raw("UPDATE review_claims SET due_at = datetime('now', '-1 minute')")
        self.assertEqual(self.reliability()['expired'], 1)
        with self.app.app_context():
            self.assertIsNone(database.get_open_claim(self.resume))
            self.assertEqual(database.list_resumes(viewer_id=self.other)[0]['id'], self.resume)
        self.assertEqual(self.login(self.other).post(path).status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_open_claim(self.resume)['reviewer_id'], self.other)
            self.assertEqual(database.get_reliability(self.peer)['expired'], 1)
            self.assertTrue(database.delete_resume(self.resume))
            self.assertIsNone(database.get_open_claim(self.resume))

    def test_api_filters_claims_by_authenticated_viewer(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        api = feedback_api.create_app({'TESTING': True, 'DATABASE': self.path,
                                       'DATABASE_URL': None, 'FEEDBACK_API_KEY': 'test-only'})
        self.addCleanup(api.extensions['database_engine'].dispose)
        for member, count in ((self.peer, 1), (self.other, 0), (self.owner, 1)):
            with self.subTest(member=member):
                response = api.test_client().get(f'/api/resumes?viewer_id={self.peer}', headers={
                    'Authorization': 'Bearer test-only', 'X-User-ID': str(member),
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json), count)

    def test_claim_form_requires_csrf_and_uses_session_identity(self):
        self.app.config['WTF_CSRF_ENABLED'] = True
        path = f'/resumes/{self.resume}/claim'
        page = self.client.get(f'/resumes/{self.resume}')
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
        self.assertEqual(self.client.post(path).status_code, 400)
        forged = {'csrf_token': token, 'reviewer_id': str(self.other)}
        self.assertEqual(self.client.post(path, data=forged).status_code, 400)
        large = self.client.post(path, data={'csrf_token': token, 'padding': 'x' * 300_000})
        self.assertEqual(large.status_code, 413)
        large.request.close()
        large.request.environ['wsgi.input'].close()
        self.assertEqual(self.client.post('/resumes/' + '9' * 30 + '/claim',
                                          data={'csrf_token': token}).status_code, 404)
        self.assertEqual(self.client.post(path, data={'csrf_token': token}).status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_open_claim(self.resume)['reviewer_id'], self.peer)

    def test_reply_does_not_finish_a_claim(self):
        with self.app.app_context():
            parent = database.create_comment(self.resume, self.owner, "Which result?")['id']
        self.client.post(f'/resumes/{self.resume}/claim')
        result = self.client.post(f'/resumes/{self.resume}/comments',
                                  data={'parent_id': parent, 'comment': 'The second result.'})
        self.assertEqual(result.status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_open_claim(self.resume)['reviewer_id'], self.peer)
            self.assertEqual(database.get_reliability(self.peer)['total'], 0)
            self.assertIsNotNone(database.get_review_start(self.resume, self.peer))

    def test_three_resolved_claims_show_the_percentage(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        for _ in range(2):
            self.client.post(f'/resumes/{self.resume}/claim')
            self.raw("UPDATE review_claims SET due_at = datetime('now', '-1 minute') WHERE status = 'open'")
        page = self.login(self.owner).get(f'/reviewers/{self.peer}')
        self.assertIn('1 of 3', page.text)
        self.assertIn('claimed reviews posted within 48 hours (33%)', page.text)


if __name__ == '__main__':
    unittest.main()
