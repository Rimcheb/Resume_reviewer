import tempfile
import unittest
from pathlib import Path

from sqlalchemy.exc import IntegrityError

from app_fixtures import create_test_app
from backend import database, sqlite_storage
from backend.sqlite_upgrade import upgrade_db


class RepBreakdownTests(unittest.TestCase):
    def setUp(self):
        """Seed a reviewer and résumé owners who can give independent ratings."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'db.sqlite'
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(self.path), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
            self.comments = [database.create_comment(self.resume, self.peer, f'Advice {n}')['id'] for n in range(3)]

    def profile(self):
        """Load the fixture reviewer's profile and return its rendered HTML."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.owner
        return client.get(f'/reviewers/{self.peer}').get_data(as_text=True)

    def test_each_score_waits_for_three_votes(self):
        """Check that helpfulness and specificity each need three votes to show a score."""
        with self.app.app_context():
            for comment in self.comments:
                database.save_rating(comment, self.owner, 1)
            database.save_specificity(self.comments[0], self.owner, 1)
        page = self.profile()
        self.assertIn('3 of 3', page)               # helpful has 3 votes: percentage shown
        self.assertIn('(1 so far)', page)           # specific has 1 vote: count only
        self.assertNotIn('1 of 1', page)

    def test_changed_text_clears_both_votes_unchanged_keeps_them(self):
        """Keep both votes for unchanged feedback and clear them when its text changes."""
        with self.app.app_context():
            database.save_rating(self.comments[0], self.owner, 1)
            database.save_specificity(self.comments[0], self.owner, 1)
            database.update_comment(self.comments[0], 'Advice 0')
            self.assertEqual(database.list_ratings(self.resume)[self.comments[0]], {'helpful': 1, 'specific': 1})
            database.update_comment(self.comments[0], 'Completely different')
            self.assertNotIn(self.comments[0], database.list_ratings(self.resume))
            self.assertEqual(database.get_reputation(self.peer)['specific_total'], 0)

    def assert_specific_is_constrained(self):
        """Check the specificity column accepts only zero, one, or no vote."""
        with self.app.app_context():
            database.save_rating(self.comments[1], self.owner, 1)
            with self.assertRaises(IntegrityError):
                database.save_specificity(self.comments[1], self.owner, 2)

    def test_specific_is_0_1_or_null_on_a_fresh_database(self):
        """Check the specificity constraint in a newly initialized database."""
        self.assert_specific_is_constrained()

    def test_specific_is_0_1_or_null_on_an_upgraded_database(self):
        """Check the specificity constraint after upgrading a legacy database."""
        with self.app.extensions['database_engine'].begin() as connection:
            connection.exec_driver_sql('ALTER TABLE comment_ratings DROP COLUMN specific')  # database from before #99
        with self.app.app_context():
            self.assertTrue(upgrade_db(Path(self.temp.name) / 'backup.sqlite'))
        self.assert_specific_is_constrained()


if __name__ == '__main__':
    unittest.main()
