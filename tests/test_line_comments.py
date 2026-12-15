import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.app import create_app
from backend import database, sqlite_storage

ANSWERS = {'clarity': 'Quantify this', 'formatting': 'One page', 'role_fit': 'Add SQL', 'top_changes': '1. Lead with impact'}


class LineCommentTests(unittest.TestCase):
    def setUp(self):
        """Seed a résumé and reviewers for testing feedback attached to particular lines."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.resume = database.create_resume(self.owner, 'Summary\nSystems project\nSkills', 'Research', '')['id']
        self.client = self.app.test_client()
        timed = mock.patch('backend.comments.review_seconds', return_value=600)  # past the 5-minute minimum (#97)
        timed.start()
        self.addCleanup(timed.stop)
        with self.client.session_transaction() as session:
            session['user_id'] = self.peer

    def version(self):
        """Read the revision fingerprint embedded in the rendered review form."""
        page = self.client.get(f'/resumes/{self.resume}').get_data(as_text=True)
        return re.search(r'name="version" value="([^"]+)"', page).group(1)

    def post(self, line, version=None):
        """Post the fixture review with the given line and optional revision fingerprint."""
        data = {**ANSWERS, 'line': line}
        if version is not None:
            data['version'] = version
        return self.client.post(f'/resumes/{self.resume}/comments', data=data)

    def edit_resume(self, content):
        """Replace the résumé text in storage to simulate an edit by its owner."""
        with self.app.app_context():
            database.update_resume(self.resume, content, 'Research', '')

    def page(self):
        """Render the current résumé page and return its HTML."""
        return self.client.get(f'/resumes/{self.resume}').get_data(as_text=True)

    def test_legacy_line_number_without_a_quote_stays_plain_text(self):
        """Show an old line number as plain text when the comment has no stored quote."""
        with self.app.app_context():
            database.create_comment(self.resume, self.peer, 'Older feedback', line_number=2)

        for content in ('Summary\nSystems project', 'Summary'):
            self.edit_resume(content)
            page = self.page()
            self.assertIn('Originally on line 2', page)
            self.assertNotIn('href="#line-2"', page)

    def test_link_is_withheld_once_the_line_changes(self):
        """Remove the jump link when the current line differs from the quoted text."""
        self.assertEqual(self.post('2', self.version()).status_code, 303)
        self.assertIn('href="#line-2">On line 2', self.page())
        self.edit_resume('Heading\nSummary\nSystems project\nSkills')   # owner inserts a line above
        self.assertNotIn('href="#line-2"', self.page())
        self.assertIn('which has changed since: “Systems project”', self.page())
        self.edit_resume('Summary')                                      # line 2 no longer exists
        self.assertIn('which has changed since', self.page())

    def test_form_opened_before_an_edit_must_recheck_the_line(self):
        """Ask a reviewer to recheck the line when the form predates the owner's edit."""
        stale = self.version()
        self.edit_resume('Heading\nSummary\nSystems project\nSkills')
        response = self.post('2', stale)
        self.assertEqual(response.status_code, 400)
        page = response.get_data(as_text=True)
        self.assertIn('The resume changed while you were reviewing', page)
        self.assertIn('Quantify this', page)                             # draft kept
        fresh = re.search(r'name="version" value="([^"]+)"', page).group(1)
        self.assertEqual(self.post('3', fresh).status_code, 303)

    def test_bad_line_values_keep_the_draft(self):
        """Reject invalid line numbers and return the review text for correction."""
        for value in ('²', '0', '4', 'two', '1.5'):
            response = self.post(value, self.version())
            self.assertEqual(response.status_code, 400, value)
            self.assertIn('Choose a line number from 1 to 3', response.get_data(as_text=True))
            self.assertIn('Quantify this', response.get_data(as_text=True))

    def test_lines_use_pre_wrap_on_items_not_the_list(self):
        """Preserve line whitespace on each résumé list item."""
        css = Path(self.app.static_folder, 'style.css').read_text()
        lines_rule = re.search(r'\.resume-review \.resume-lines \{([^}]*)\}', css).group(1)
        item_rule = re.search(r'\.resume-review \.resume-lines li \{([^}]*)\}', css).group(1)
        self.assertIn('white-space: normal', lines_rule)
        self.assertIn('white-space: pre-wrap', item_rule)


if __name__ == '__main__':
    unittest.main()
