import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy.exc import OperationalError

from app_fixtures import create_test_app
from backend import database, sqlite_storage
from backend.sqlite_upgrade import upgrade_db


class ReviewCreditTests(unittest.TestCase):
    def setUp(self):
        """Create résumé owners and peers with isolated posting and review balances."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        sqlite_storage.init_db()
        self.me = database.create_user('me@example.com', 'x', 'Me')['id']
        self.peer = database.create_user('peer@example.com', 'x', 'Peer')['id']

    def balance(self):
        """Read the recorded review and posting balance for the selected member."""
        return database.review_balance(self.me)

    def test_deleting_my_resume_does_not_free_a_post(self):
        """Keep a used posting allowance after the author deletes their résumé."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.me
        self.assertIn('You can post 1 more resume.', client.get('/account').text)
        self.assertEqual(client.get('/resumes/new').status_code, 200)

        mine = database.create_resume(self.me, 'Mine', 'Research', '')['id']
        database.delete_resume(mine)
        self.assertEqual(self.balance(), {'given': 0, 'posted': 1})
        self.assertNotIn('more resume', client.get('/account').text)
        self.assertEqual(client.get('/resumes/new').status_code, 403)

    def test_account_and_submission_follow_a_two_post_starting_allowance(self):
        """Confirm the account and submission pages both apply the two-post starting allowance."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.me
        with mock.patch('backend.review_credits.FREE_POSTS', 2):
            self.assertIn('You can post 2 more resumes.', client.get('/account').text)
            self.assertEqual(client.post('/resumes', data={
                'resume': 'My first resume', 'target_field': 'Research',
            }).status_code, 303)
            self.assertIn('You can post 1 more resume.', client.get('/account').text)
            self.assertEqual(client.post('/resumes', data={
                'resume': 'My second resume', 'target_field': 'Research',
            }).status_code, 303)
            self.assertNotIn('more resume', client.get('/account').text)
            self.assertEqual(client.get('/resumes/new').status_code, 403)

    def test_withdrawing_every_comment_removes_the_credit_owner_deleting_keeps_it(self):
        """Drop credit when a reviewer withdraws all feedback and keep it on owner deletion."""
        theirs = database.create_resume(self.peer, 'Theirs', 'Research', '')['id']
        first = database.create_comment(theirs, self.me, 'One')['id']
        second = database.create_comment(theirs, self.me, 'Two')['id']
        self.assertEqual(self.balance()['given'], 1)          # two comments, one credit
        database.delete_comment(first)
        self.assertEqual(self.balance()['given'], 1)
        database.delete_comment(second)
        self.assertEqual(self.balance()['given'], 0)
        database.create_comment(theirs, self.me, 'Again')
        database.delete_resume(theirs)
        self.assertEqual(self.balance()['given'], 1)

    @mock.patch("backend.review_credits.FREE_POSTS", 2)
    def test_a_reused_resume_id_earns_a_new_credit(self):
        """Award a new credit when a different résumé reuses a deleted résumé's ID."""
        old = database.create_resume(self.peer, 'Old', 'Research', '')['id']
        database.create_comment(old, self.me, 'Review')
        database.delete_resume(old)
        new = database.create_resume(self.peer, 'New', 'Research', '')['id']
        self.assertEqual(new, old)                               # SQLite reused the id
        database.create_comment(new, self.me, 'Review')
        self.assertEqual(self.balance()['given'], 2)

    def test_comment_and_credit_commit_together(self):
        """Save a review and its earned credit together in one transaction."""
        theirs = database.create_resume(self.peer, 'Theirs', 'Research', '')['id']
        real_insert = sqlite_storage.insert
        with mock.patch.object(sqlite_storage, 'insert', side_effect=OperationalError('x', {}, Exception())):
            with self.assertRaises(OperationalError):
                database.create_comment(theirs, self.me, 'Review')
        self.assertEqual(database.list_comments(theirs), [])    # nothing half-saved
        self.assertIs(sqlite_storage.insert, real_insert)
        database.create_comment(theirs, self.me, 'Review')       # the retry saves it once
        self.assertEqual(len(database.list_comments(theirs)), 1)
        self.assertEqual(self.balance()['given'], 1)

    def test_upgrade_backfills_credits_and_posted_counts(self):
        """Backfill review credits and posting counts from legacy records during upgrade."""
        theirs = database.create_resume(self.peer, 'Theirs', 'Research', '')['id']
        database.create_resume(self.me, 'Mine', 'Research', '')
        database.create_comment(theirs, self.me, 'Review')
        database.create_comment(theirs, self.me, 'Second')
        database.create_comment(theirs, self.peer, 'Owner follow-up')
        with self.app.extensions['database_engine'].begin() as connection:  # database from before #105
            connection.exec_driver_sql('DROP TABLE review_credits')
            connection.exec_driver_sql('ALTER TABLE users DROP COLUMN resumes_posted')
        self.assertTrue(upgrade_db(Path(self.temp.name) / 'backup.sqlite'))
        self.assertEqual(database.review_balance(self.me), {'given': 1, 'posted': 1})
        self.assertEqual(database.review_balance(self.peer), {'given': 0, 'posted': 1})
        database.delete_resume(theirs)                            # owner deletes: credit stays
        self.assertEqual(self.balance()['given'], 1)


class AccountWordingTests(unittest.TestCase):
    """The exchange is review-for-review; the account page must never read like a paywall."""
    setUp = ReviewCreditTests.setUp

    def test_account_page_explains_the_exchange_without_payment_words(self):
        """Check that the account page describes the exchange in terms of reviews and posts."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.me
        page = client.get('/account').get_data(as_text=True)
        self.assertIn('You can post your first resume right away', page)
        self.assertIn('never asks for payment', page)
        for word in ('is free', 'fee ', 'price', 'pay now'):
            self.assertNotIn(word, page.lower())


if __name__ == '__main__':
    unittest.main()
