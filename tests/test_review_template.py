import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.app import create_app
from backend import database, sqlite_storage
from backend.comments import review_sections

ANSWERS = {'clarity': 'Fix typos', 'formatting': 'One page', 'role_fit': 'Add SQL', 'top_changes': '1. Lead with impact'}


class ReviewTemplateTests(unittest.TestCase):
    def setUp(self):
        """Seed the owner, reviewer, and résumé for exercising the review template."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
        self.client = self.app.test_client()
        timed = mock.patch('backend.comments.review_seconds', return_value=600)  # past the 5-minute minimum (#97)
        timed.start()
        self.addCleanup(timed.stop)

    def login(self, user_id):
        """Sign in the selected user by setting the test session's user ID."""
        with self.client.session_transaction() as session:
            session['user_id'] = user_id

    def comment(self, comment_id):
        """Read the stored text of a comment by its ID."""
        with self.app.app_context():
            return database.get_comment_by_id(comment_id)['content']

    def post_review(self, answers):
        """Submit section answers against the first line of the fixture résumé."""
        return self.client.post(f'/resumes/{self.resume}/comments', data={**answers, 'line': '1'})  # reviews name a line (#101)

    def test_edit_keeps_the_four_sections(self):
        """Save an edited peer review with all four labeled sections intact."""
        self.login(self.peer)
        self.assertEqual(self.post_review(ANSWERS).status_code, 303)
        with self.app.app_context():
            comment_id = database.list_comments(self.resume)[0]['id']
        page = self.client.get(f'/comments/{comment_id}/edit').get_data(as_text=True)
        self.assertIn('One page', page)                     # sections are prefilled
        before = self.comment(comment_id)
        response = self.client.post(f'/comments/{comment_id}/edit', data={'comment': 'Looks good'})
        self.assertEqual(response.status_code, 400)          # free text cannot replace the template
        self.assertEqual(self.comment(comment_id), before)
        crlf = {**ANSWERS, 'clarity': 'Fix typos\r\nin line 2'}
        self.assertEqual(self.client.post(f'/comments/{comment_id}/edit', data=crlf).status_code, 303)
        self.assertEqual(review_sections(self.comment(comment_id))['clarity'], 'Fix typos\nin line 2')

    def test_owner_follow_up_stays_free_text(self):
        """Keep the owner's follow-up as plain text when editing it."""
        self.login(self.owner)
        self.client.post(f'/resumes/{self.resume}/comments', data={'comment': 'Thanks!'})
        with self.app.app_context():
            comment_id = database.list_comments(self.resume)[0]['id']
        self.assertEqual(self.client.post(f'/comments/{comment_id}/edit', data={'comment': 'Thanks again'}).status_code, 303)

    def test_parser_reads_back_exactly_what_was_entered(self):
        """Round-trip section answers while keeping heading-like prose in the right answer."""
        self.login(self.peer)
        quoted = {**ANSWERS, 'clarity': 'Fix this\n\nFormatting:\nnot a heading'}
        self.assertEqual(self.post_review(quoted).status_code, 400)  # ambiguous line refused, draft kept
        self.assertEqual(self.post_review({**ANSWERS, 'clarity': 'Formatting: use bold less'}).status_code, 303)
        with self.app.app_context():
            content = database.list_comments(self.resume)[0]['content']
        self.assertEqual(review_sections(content), {**ANSWERS, 'clarity': 'Formatting: use bold less'})
        self.assertEqual(review_sections(content.replace('\n', '\r\n')), review_sections(content))
        self.assertIsNone(review_sections('Just a free-text comment'))


if __name__ == '__main__':
    unittest.main()
