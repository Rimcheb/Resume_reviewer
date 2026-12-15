import re
import unittest
from contextlib import closing
from pathlib import Path
import sqlite3
from unittest.mock import patch
from backend import database
from backend.rich_text import prepare_content, render_content
from backend.sqlite_upgrade import upgrade_db
import test_identity


class RichTextTests(unittest.TestCase):
    login = test_identity.IdentityTests.login

    def setUp(self):
        """Create a signed-in résumé owner and an isolated app for format validation."""
        test_identity.IdentityTests.setUp(self)
        # The owner has used the first free post. One peer review earns the next.
        with self.app.app_context():
            peer_resume = database.create_resume(self.peer['id'], 'Peer resume', 'Research', '')
            database.create_comment(peer_resume['id'], self.owner['id'], 'Clear experience section')

    def submit(self, content, content_format='html', path='/resumes', target_field='Software'):
        """Post the form contract with a real CSRF token."""
        page = self.client.get('/resumes/new').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        return self.client.post(path, data={'csrf_token': token, 'resume': content,
                    'content_format': content_format, 'target_field': target_field, 'feedback_request': ''})

    def test_html_disabled_until_editor_integration(self):
        """Reject HTML submissions while the rich-text feature is disabled."""
        page = self.client.get('/resumes/new').get_data(as_text=True)
        self.assertNotIn('data-resume-editor', page)
        self.assertEqual(self.submit('<p>Example</p>').status_code, 400)
        self.assertEqual(self.submit('Plain example', 'plain').status_code, 303)

    def test_editor_is_available_on_both_forms_and_after_validation_error(self):
        """Keep the editor and escaped input available on form redisplay."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        path = f'/resumes/{self.resume["id"]}/edit'
        for form_path in ('/resumes/new', path):
            with self.subTest(form_path=form_path):
                page = self.client.get(form_path).get_data(as_text=True)
                self.assertIn('data-resume-editor hidden', page)
                self.assertIn('resume_editor.js', page)
                self.assertIn('name="content_format" value="plain"', page)
        for post_path in ('/resumes', path):
            with self.subTest(post_path=post_path):
                response = self.submit('<ul><li>Project</li></ul>', path=post_path, target_field='')
                self.assertEqual(response.status_code, 400)
                page = response.get_data(as_text=True)
                self.assertIn('role="alert"', page)
                self.assertIn('data-resume-editor hidden', page)
                self.assertIn('name="content_format" value="html"', page)
                self.assertIn('&lt;ul&gt;&lt;li&gt;Project&lt;/li&gt;&lt;/ul&gt;', page)

    def test_formatting_sanitized_saved_rendered_and_reopened(self):
        """Sanitize supported formatting before saving and verify it on display and reopen."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        response = self.submit('<h2 onclick="bad()">Education</h2><p><strong>School</strong><em>Degree</em><span class="ql-size-large evil">Large</span></p><ul><li>Project</li></ul><script>bad()</script><img src=x onerror=bad()>')
        self.assertEqual(response.status_code, 303)
        page = self.client.get(response.location).get_data(as_text=True)
        self.assertIn('<h2>Education</h2>', page)
        self.assertIn('<strong>School</strong>', page)
        self.assertIn('class="ql-size-large"', page)
        self.assertNotIn('bad()', page)
        self.assertNotIn('evil', page)
        resume_html = page.split('<div class="resume-text rich-resume">', 1)[1].split('</div>', 1)[0]
        self.assertNotIn('<img', resume_html)
        with self.app.app_context():
            stored = database.list_resumes()[0]
            self.assertEqual(stored['content_format'], 'html')
            self.assertEqual(prepare_content(stored['content'], 'html'), stored['content'])
        edit_page = self.client.get(response.location + '/edit').get_data(as_text=True)
        self.assertIn('name="content_format" value="html"', edit_page)
        self.assertIn('&lt;h2&gt;Education&lt;/h2&gt;', edit_page)
        updated = self.submit('<p><u>Updated</u></p>', path=response.location + '/edit')
        self.assertEqual(updated.status_code, 303)
        self.assertIn('<u>Updated</u>', self.client.get(response.location).get_data(as_text=True))

    def test_empty_invalid_and_oversize_submissions_rejected(self):
        """Reject empty, invalid, and oversized formatted submissions."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        for content in ('<p><br></p>', '<p>&nbsp;\u200b</p>', '<script>only script</script>', '<img src=x>', '<p>'+'x'*20001+'</p>', '<p>'+' '*100001+'</p>'):
            with self.subTest(content=content[:40]):
                self.assertEqual(self.submit(content).status_code, 400)
        self.assertEqual(self.submit('Example', 'unknown').status_code, 400)
        self.assertEqual(self.submit('<p>Example</p>', path=f'/resumes/{self.resume["id"]}/edit').status_code, 303)
        self.login(self.peer['id'])
        self.assertEqual(self.submit('<p>Forbidden</p>', path=f'/resumes/{self.resume["id"]}/edit').status_code, 403)

    def test_plain_and_formatted_length_errors_use_the_shared_limit(self):
        """Check that plain and rich text use the same character limit in validation and form hints."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        text = 'x' * 1235
        with patch('backend.resume_limits.RESUME_LIMIT', 1234):
            for content_format, content in (('plain', text), ('html', f'<p>{text}</p>')):
                with self.subTest(content_format=content_format):
                    response = self.submit(content, content_format)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn('Enter resume text with 1 to 1,234 characters.', response.text)
                    self.assertIn('Up to 1,234 characters.', response.text)

    def test_plain_text_is_never_inferred_as_html(self):
        """Treat ordinary résumé text as plain even if it resembles markup."""
        result = self.submit('<strong>literal</strong>', 'plain')
        page = self.client.get(result.location).get_data(as_text=True)
        self.assertIn('&lt;strong&gt;literal&lt;/strong&gt;', page)
        self.assertEqual(str(render_content('<script>bad()</script><p>Safe</p>', 'html')), '<p>Safe</p>')

    def test_create_and_edit_redact_across_formatting(self):
        """Remove contact details split across formatting tags on creation and edit."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        response = self.submit('<p><strong>Contact:</strong> sam@<em>example.org</em></p>')
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            saved = database.list_resumes()[0]
            self.assertEqual(saved['content'], '<p><strong>Contact:</strong> [email]<em></em></p>')
        updated = self.submit('<p>+44 20 <b>7946</b> 0958</p><p>2019 - 2023 Analyst</p>',
                              path=response.location + '/edit')
        self.assertEqual(updated.status_code, 303)
        with self.app.app_context():
            saved = database.get_resume_by_id(saved['id'])
            self.assertEqual(saved['content'], '<p>[phone]<b></b></p><p>2019 - 2023 Analyst</p>')

    def test_length_limit_also_applies_after_contact_redaction(self):
        """Enforce the visible-text size limit after redacting contact details."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        response = self.submit('<p>' + 'a@b.c ' * 3000 + '</p>')
        self.assertEqual(response.status_code, 400)
        self.assertIn('20,000 characters', response.get_data(as_text=True))

    def test_version_three_upgrade_marks_existing_resumes_plain(self):
        """Classify existing résumé content as plain text when migrating version three."""
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute('ALTER TABLE resumes DROP COLUMN content_format')
            conn.execute('PRAGMA user_version = 3')
            conn.commit()
        with self.app.app_context():
            self.assertTrue(upgrade_db(Path(self.temp.name) / 'v3.sqlite'))
            record = database.get_resume_by_id(self.resume['id'])
            self.assertEqual(record['content_format'], 'plain')
            self.assertEqual(record['content'], 'Resume text')
            self.assertFalse(upgrade_db(Path(self.temp.name) / 'unused.sqlite'))
