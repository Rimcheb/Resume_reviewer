"""#141: oversize files get a red "File too big" message, never the host's error page."""
from io import BytesIO
from unittest.mock import patch
import re
import unittest
from backend import database
from test_auth import AuthTests

TOO_BIG = 'File too big. Upload something under 2 MB'


class UploadLimitTests(unittest.TestCase):
    setUp = AuthTests.setUp

    def sign_in(self):
        """Sign in a fixture owner who can access the résumé upload form."""
        with self.app.app_context():
            owner = database.create_user('owner@example.com', 'unused')
        with self.client.session_transaction() as session:
            session['user_id'] = owner['id']
        return self.client.get('/resumes/new').get_data(as_text=True)

    def test_form_carries_the_limit_and_a_hidden_red_message(self):
        """Expose the upload limit and keep its error hidden before selecting a file."""
        page = self.sign_in()
        self.assertIn(f'data-max-bytes="{2 * 1024 * 1024}"', page)
        self.assertIn('Up to 2 MB.', page)
        self.assertIn('Up to 20,000 characters.', page)
        self.assertRegex(page, r'<input id="resume_file"[^>]*aria-describedby="resume-file-note"')
        self.assertRegex(page, r'id="file-too-big" class="message-error" role="alert" hidden>' + re.escape(TOO_BIG))
        self.assertIn('upload_limit.js', page)

    def test_form_and_both_oversize_responses_use_the_shared_limit(self):
        """Show the same file size limit in the form and both oversize responses."""
        with patch('backend.resume_limits.MAX_UPLOAD_BYTES', 1024):
            page = self.sign_in()
            message = 'File too big. Upload something under 1,024 bytes'
            self.assertIn('Up to 1,024 bytes.', page)
            self.assertIn('data-max-bytes="1024"', page)
            self.assertIn(message, page)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
            for size in (1025, 300 * 1024):
                with self.subTest(size=size):
                    response = self.client.post('/resumes/import', data={
                        'csrf_token': token, 'target_field': 'Research',
                        'resume_file': (BytesIO(b'x' * size), 'resume.pdf'),
                    })
                    response.request.close()
                    response.request.environ['wsgi.input'].close()
                    self.assertEqual(response.status_code, 413)
                    self.assertIn(message, response.get_data(as_text=True))

    def test_file_size_is_checked_separately_from_the_form(self):
        """Allow form overhead while rejecting an oversized file on its own."""
        limit = 2 * 1024 * 1024
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.sign_in()).group(1)
        with patch('backend.uploads.subprocess.Popen') as parse:
            parse.return_value.communicate.return_value = (b'"Resume text"', None)
            parse.return_value.returncode = 0
            for size, status in ((limit + 1, 413), (limit, 200)):
                with self.subTest(size=size):
                    response = self.client.post('/resumes', data={
                        'csrf_token': token, 'target_field': 'Research',
                        'resume_file': (BytesIO(b'x' * size), 'resume.docx')})
                    response.request.close()
                    response.request.environ['wsgi.input'].close()
                    self.assertEqual(response.status_code, status)
                    if size == limit:
                        self.assertIn('Resume text', response.get_data(as_text=True))
            self.assertEqual(parse.call_count, 1)

    def test_server_gives_the_same_red_message_when_a_big_file_gets_through(self):
        """Use the same error text when server-side validation rejects an oversized file."""
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.sign_in()).group(1)
        response = self.client.post('/resumes', data={
            'csrf_token': token, 'target_field': 'Software engineering', 'resume': '',
            'resume_file': (BytesIO(b'%PDF-' + b'x' * (3 * 1024 * 1024)), 'big.pdf')})
        response.request.close()
        response.request.environ['wsgi.input'].close()
        self.assertEqual(response.status_code, 413)
        page = response.get_data(as_text=True)
        self.assertIn('class="message-error"', page)
        self.assertIn(TOO_BIG, page)


class InputModeTests(unittest.TestCase):
    """#142: the form shows upload OR paste, never both at once."""
    setUp = AuthTests.setUp
    sign_in = UploadLimitTests.sign_in

    def checked_mode(self, page):
        """Read the selected upload or paste mode from the rendered form."""
        return re.search(r'id="mode-(\w+)" name="input_mode" value="\w+" checked', page).group(1)

    def post(self, **data):
        """Submit a résumé form with the given mode, file, and field overrides."""
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get('/resumes/new').get_data(as_text=True)).group(1)
        values = {'csrf_token': token, 'target_field': 'Software engineering', 'resume': 'Pasted text'}
        values.update(data)
        response = self.client.post('/resumes', data=values)
        response.request.close()
        response.request.environ['wsgi.input'].close()
        return response

    def test_new_form_starts_on_upload(self):
        """Select upload mode when rendering a new résumé form."""
        self.assertEqual(self.checked_mode(self.sign_in()), 'upload')

    def test_paste_mode_saves_text_and_ignores_a_leftover_file(self):
        """Save typed text and ignore a leftover file when the user chooses paste mode."""
        self.sign_in()
        response = self.post(input_mode='paste', resume_file=(BytesIO(b'not a resume'), 'old.pdf'))
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.list_resumes()[0]['content'], 'Pasted text')

    def test_upload_mode_without_a_file_asks_for_one_and_stays_on_upload(self):
        """Ask for a file and retain upload mode when no file is supplied."""
        self.sign_in()
        response = self.post(input_mode='upload')
        self.assertEqual(response.status_code, 400)
        page = response.get_data(as_text=True)
        self.assertIn('Choose a PDF or Word file to upload', page)
        self.assertEqual(self.checked_mode(page), 'upload')
        with self.app.app_context():
            self.assertEqual(database.list_resumes(), [])

    def test_paste_errors_stay_on_paste(self):
        """Keep paste mode selected when validating pasted résumé text fails."""
        self.sign_in()
        page = self.post(input_mode='paste', resume=' ').get_data(as_text=True)
        self.assertEqual(self.checked_mode(page), 'paste')


del AuthTests
