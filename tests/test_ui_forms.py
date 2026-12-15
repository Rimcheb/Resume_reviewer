"""Keep the current account and ownership workflows usable after the redesign."""

from html.parser import HTMLParser
from urllib.parse import urlsplit
import unittest

from backend import database
from test_auth import AuthTests


class Page(HTMLParser):
    """Read actual form controls so tests submit only fields the UI exposes."""

    def __init__(self, html):
        """Initialize the HTML parser's collections for forms, fields, and links."""
        super().__init__()
        self.forms = {}
        self.links = set()
        self.current = None
        self.select = None
        self.option = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        """Capture form controls, option values, and links from opening tags."""
        attrs = dict(attrs)
        if tag == 'form':
            self.current = {'fields': {}, 'choices': {}}
            self.forms[attrs.get('action', '')] = self.current
        elif tag == 'a':
            self.links.add(attrs.get('href'))
        elif self.current is not None:
            if tag == 'input' and attrs.get('type') in ('radio', 'checkbox') and 'checked' not in attrs:
                return
            if tag in ('input', 'textarea', 'select') and attrs.get('name'):
                self.current['fields'][attrs['name']] = attrs.get('value', '')
            if tag == 'select':
                self.select = attrs['name']
                self.current['choices'][self.select] = []
            elif tag == 'option' and self.select:
                self.option = attrs.get('value')
                if self.option is not None:
                    self.current['choices'][self.select].append(self.option)

    def handle_data(self, data):
        """Use an option's visible text when the HTML supplies no explicit value."""
        if self.current is not None and self.select and self.option is None and data.strip():
            self.current['choices'][self.select].append(data.strip())

    def handle_endtag(self, tag):
        """Clear parser state when the current form, select, or option ends."""
        if tag == 'form':
            self.current = None
        elif tag == 'select':
            self.select = None


class UIFormTests(unittest.TestCase):
    setUp = AuthTests.setUp

    def page(self, path):
        """Load a page successfully and parse its visible controls."""
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return Page(response.get_data(as_text=True))

    def submit_form(self, page, action, values):
        """Submit the fields rendered by a form with the supplied user values."""
        fields = page.forms[action]['fields']
        self.assertTrue(values.keys() <= fields.keys(), 'A required field is missing from the UI')
        return self.client.post(action, data={**fields, **values})

    def test_registration_submission_and_filter_use_visible_controls(self):
        """Drive registration, résumé submission, and filtering through rendered forms."""
        credentials = {'display_name': 'Taylor', 'email': 'taylor@example.com',
                       'password': 'long-test-password'}
        self.assertEqual(self.submit_form(self.page('/register'), '/register', credentials).status_code, 303)
        login_page = self.page('/login')
        login_action = next(action for action in login_page.forms if action.startswith('/login'))
        self.assertEqual(self.submit_form(login_page, login_action, {
            'email': credentials['email'], 'password': credentials['password'],
        }).status_code, 303)
        page = self.page('/resumes/new')
        fields = page.forms['/resumes']['choices']['target_field']
        self.assertIn('Software engineering', fields)
        response = self.submit_form(page, '/resumes', {
            'input_mode': 'paste', 'target_field': 'Software engineering', 'resume': 'Built a scheduling tool.',
            'feedback_request': 'Check clarity.',
        })
        self.assertEqual(response.status_code, 303)
        feed = self.page('/resumes')
        self.assertIn('Software engineering', feed.forms['/resumes']['choices']['field'])
        links = self.page('/resumes?field=Software+engineering').links
        self.assertIn(response.location, {urlsplit(link).path for link in links})
        logout = self.client.post('/logout', data=feed.forms['/logout']['fields'])
        self.assertEqual(logout.status_code, 303)
        self.assertEqual(self.client.get('/account').status_code, 302)

    def test_owner_and_reviewer_keep_their_own_actions(self):
        """Show each discussion action only to the owner or reviewer who may use it."""
        with self.app.app_context():
            owner = database.create_user('owner@example.com', 'unused', 'Alex')
            peer = database.create_user('peer@example.com', 'unused', 'Sam')
            resume = database.create_resume(owner['id'], 'Resume text', 'Software engineering', '')
            comment = database.create_comment(resume['id'], peer['id'], 'Add project details')
        path = f'/resumes/{resume["id"]}'
        comment_path = f'/comments/{comment["id"]}'
        with self.client.session_transaction() as session:
            session['user_id'] = owner['id']
        owner_page = self.page(path)
        self.assertIn(path + '/edit', owner_page.links)
        self.assertIn(path + '/delete', owner_page.links)
        self.assertIn(path + '/delete', self.page(path + '/delete').forms)
        self.assertNotIn(comment_path + '/edit', owner_page.links)
        rating = owner_page.forms[comment_path + '/rating']['fields']
        self.assertEqual(self.client.post(comment_path + '/rating', data={**rating, 'helpful': '1'}).status_code, 303)
        with self.client.session_transaction() as session:
            session['user_id'] = peer['id']
        peer_page = self.page(path)
        self.assertNotIn(path + '/edit', peer_page.links)
        self.assertNotIn(path + '/delete', peer_page.links)
        self.assertEqual(self.client.get(path + '/delete').status_code, 403)
        self.assertNotIn(comment_path + '/rating', peer_page.forms)
        self.assertIn(comment_path + '/edit', peer_page.links)
        self.assertIn(comment_path + '/delete', peer_page.links)
        self.assertIn(comment_path + '/delete', self.page(comment_path + '/delete').forms)
        response = self.submit_form(self.page(comment_path + '/edit'), comment_path + '/edit',
                                    {'comment': 'Explain the project outcome.'})
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_comment_by_id(comment['id'])['content'], 'Explain the project outcome.')
        self.assertEqual(self.client.get(path + '/edit').status_code, 403)


del AuthTests
