import re
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from app_fixtures import create_test_app
from backend import database, sqlite_storage


class ReviewerFieldTests(unittest.TestCase):
    @patch("backend.review_credits.FREE_POSTS", 10)
    def setUp(self):
        """Seed résumé fields and a reviewer's preferences to exercise browse ordering."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.me = database.create_user('me@example.com', 'x', 'Sam', review_fields=['Software engineering'])['id']
            other = database.create_user('other@example.com', 'x', 'Kim')['id']
            database.create_resume(other, 'r', 'SWE', '')
            database.create_resume(other, 'r', 'Software Engineering intern', '')
            for _ in range(8):  # newer, outside my fields
                database.create_resume(other, 'r', 'Research', '')
            database.create_resume(self.me, 'mine', 'Research', '')
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user_id'] = self.me

    def test_display_name_stays_the_third_argument(self):
        """Keep the third create-user argument mapped to the display name."""
        with self.app.app_context():
            user = database.get_user_by_id(self.me)
        self.assertEqual(user['display_name'], 'Sam')
        self.assertEqual(user['review_fields'], ['Software engineering'])

    def test_aliases_rank_first_and_cards_say_so(self):
        """Place preferred role aliases first and mark the matching cards."""
        page = self.client.get('/resumes').get_data(as_text=True)
        titles = re.findall(r'<h2><a [^>]*>([^<]*)</a></h2>', page)
        self.assertEqual(set(titles[:2]), {'SWE', 'Software Engineering intern'})  # both ahead of 8 newer Research ones
        self.assertEqual(page.count('In your fields</span>'), 2)
        self.assertIn('Outside your fields</span>', page)
        self.assertIn('Your résumé</span>', page)

    def test_filter_and_label_agree(self):
        """Use the same role mapping for filtered results and their displayed labels."""
        page = self.client.get('/resumes?field=Software+engineering').get_data(as_text=True)
        self.assertIn('>Software Engineering intern</a>', page)
        self.assertIn('>SWE</a>', page)


if __name__ == '__main__':
    unittest.main()
