import time
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy.exc import OperationalError

from backend.app import create_app
from backend import database, sqlite_storage

REVIEW = {'clarity': 'Fix typos', 'formatting': 'One page', 'role_fit': 'Add SQL', 'top_changes': '1. Lead with impact', 'line': '1'}


class ReviewDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'db.sqlite')
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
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

    def test_overlapping_submissions_can_only_consume_one_timer(self):
        # Both requests already passed the web timer check before either saved.
        with self.app.app_context():
            first = database.create_comment(self.resume, self.peer, 'Feedback', 600, 1, 'Resume text')
            retry = database.create_comment(self.resume, self.peer, 'Feedback', 600, 1, 'Resume text')
            self.assertIsNotNone(first)
            self.assertIsNone(retry)
            self.assertEqual(len(database.list_comments(self.resume)), 1)

    def test_on_time_review_counts_as_done(self):
        self.client.post(f'/resumes/{self.resume}/claim')
        self.client.post(f'/resumes/{self.resume}/comments', data=REVIEW)
        self.assertEqual((self.reliability()['done'], self.reliability()['expired']), (1, 0))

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
            record = database.create_resume(self.owner, 'Private text', 'Research', '', share_token='review-invite')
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


if __name__ == '__main__':
    unittest.main()
