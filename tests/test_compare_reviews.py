import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.app import create_app
from backend import database, sqlite_storage

A = {'clarity': 'Clarity A', 'formatting': 'Formatting A', 'role_fit': 'Fit A', 'top_changes': 'Top A'}
B = {'clarity': 'Clarity B', 'formatting': 'Formatting B', 'role_fit': 'Fit B', 'top_changes': 'Top B'}


class CompareReviewsTests(unittest.TestCase):
    def setUp(self):
        """Seed a résumé and two reviewers for the comparison view."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.a = database.create_user('a@example.com', 'x', 'Ana')['id']
            self.b = database.create_user('b@example.com', 'x', 'Ben')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
        self.client = self.app.test_client()
        timed = mock.patch('backend.comments.review_seconds', return_value=600)  # past the 5-minute minimum (#97)
        timed.start()
        self.addCleanup(timed.stop)

    def post_as(self, user_id, answers):
        """Submit the supplied review answers under the selected reviewer's session."""
        with self.client.session_transaction() as session:
            session['user_id'] = user_id
        return self.client.post(f'/resumes/{self.resume}/comments', data={**answers, 'line': '1'})  # reviews name a line (#101)

    def cells(self):
        """Read the review text cells from the comparison section in display order."""
        page = self.client.get(f'/resumes/{self.resume}').get_data(as_text=True)
        section = page.split('id="compare-heading"')[1].split('</section>')[0] if 'compare-heading' in page else ''
        return re.findall(r'<div class="comment-text">(.*?)</div>', section, re.S)

    def test_unchanged_crlf_save_keeps_both_reviews_in_the_comparison(self):
        """Save a review with CRLF line breaks and confirm both reviews remain comparable."""
        self.post_as(self.a, A)
        self.post_as(self.b, B)
        with self.app.app_context():
            first = [c for c in database.list_comments(self.resume) if c['author_id'] == self.a][0]['id']
        crlf = {key: value + '\r\nsecond line' for key, value in A.items()}  # browsers send CRLF
        with self.client.session_transaction() as session:
            session['user_id'] = self.a
        self.assertEqual(self.client.post(f'/comments/{first}/edit', data=crlf).status_code, 303)
        self.assertEqual(len(self.cells()), 8)
        page = self.client.get(f'/resumes/{self.resume}').get_data(as_text=True)
        self.assertIn('Ben', page)  # display names, not "Member N"

    def test_quoted_heading_stays_in_its_own_cell(self):
        """Keep heading-like text inside the section where the reviewer typed it."""
        self.post_as(self.a, {**A, 'clarity': 'Formatting: fine as is'})
        self.post_as(self.b, B)
        cells = self.cells()
        self.assertIn('Formatting: fine as is', cells[0])
        self.assertEqual(cells[2].strip(), 'Formatting A')


if __name__ == '__main__':
    unittest.main()
