import re
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app_fixtures import create_test_app
from backend import database, sqlite_storage
from backend.sqlite_upgrade import upgrade_db


class IdentityTests(unittest.TestCase):
    def setUp(self):
        """Create a disposable app and test accounts for public identity checks."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'test.sqlite')
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test-key',
                               'DATABASE': self.path, 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('private-owner@example.com', 'unused', 'Alex')
            self.peer = database.create_user('private-peer@example.com', 'unused', 'Sam')
            self.resume = database.create_resume(self.owner['id'], 'Resume text', 'Software', '')
            database.create_comment(self.resume['id'], self.peer['id'], 'Add project details')
        self.client = self.app.test_client()
        self.login(self.owner['id'])

    def login(self, user_id):
        """Set the active user directly in the test client's session."""
        with self.client.session_transaction() as session:
            session['user_id'] = user_id

    def post_account(self, data):
        """Fetch the account form token and submit the requested profile changes."""
        page = self.client.get('/account').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        return self.client.post('/account', data={**data, 'csrf_token': token})

    def test_resume_delete_confirmation_and_permissions(self):
        """Only the owner can confirm deletion of a resume and its comments."""
        resume_id = self.resume['id']
        detail_url = f'/resumes/{resume_id}'
        delete_url = f'{detail_url}/delete'

        self.login(self.peer['id'])
        detail = self.client.get(detail_url).get_data(as_text=True)
        self.assertNotIn(delete_url, detail)
        token = re.search(r'name="csrf_token" value="([^"]+)"', detail).group(1)
        self.assertEqual(self.client.get(delete_url).status_code, 403)
        self.assertEqual(self.client.post(delete_url, data={'csrf_token': token}).status_code, 403)

        self.login(self.owner['id'])
        detail = self.client.get(detail_url).get_data(as_text=True)
        self.assertIn(f'<a class="button-danger" href="{delete_url}">Delete résumé</a>', detail)
        confirmation = self.client.get(delete_url)
        self.assertEqual(confirmation.status_code, 200)
        page = confirmation.get_data(as_text=True)
        self.assertIn('will also delete all its comments.', page)
        form_start = f'<form method="post" action="{delete_url}">'
        self.assertIn(form_start, page)
        delete_form = page.split(form_start)[1]
        self.assertIn('class="button-danger"', delete_form)
        self.assertIn(f'href="{detail_url}">Cancel</a>', delete_form)
        self.assertIn('Resume text', self.client.get(detail_url).get_data(as_text=True))
        self.assertEqual(self.client.post(delete_url).status_code, 400)
        self.assertIn('Resume text', self.client.get(detail_url).get_data(as_text=True))

        token = re.search(r'name="csrf_token" value="([^"]+)"', delete_form).group(1)
        self.assertEqual(self.client.post(delete_url, data={'csrf_token': token}).status_code, 303)
        self.assertEqual(self.client.get(delete_url).status_code, 404)
        with self.app.app_context():
            self.assertEqual(database.list_comments(resume_id), [])

    def test_comment_delete_confirmation_and_permissions(self):
        """Only the comment author can confirm deletion of their comment."""
        resume_id = self.resume['id']
        detail_url = f'/resumes/{resume_id}'
        with self.app.app_context():
            comment_id = database.list_comments(resume_id)[0]['id']
        delete_url = f'/comments/{comment_id}/delete'

        detail = self.client.get(detail_url).get_data(as_text=True)
        self.assertNotIn(delete_url, detail)
        token = re.search(r'name="csrf_token" value="([^"]+)"', detail).group(1)
        self.assertEqual(self.client.get(delete_url).status_code, 403)
        self.assertEqual(self.client.post(delete_url, data={'csrf_token': token}).status_code, 403)

        self.login(self.peer['id'])
        detail = self.client.get(detail_url).get_data(as_text=True)
        self.assertIn(f'<a class="button-danger" href="{delete_url}">Delete comment</a>', detail)
        confirmation = self.client.get(delete_url)
        self.assertEqual(confirmation.status_code, 200)
        page = confirmation.get_data(as_text=True)
        self.assertIn('This will permanently delete your comment.', page)
        form_start = f'<form method="post" action="{delete_url}">'
        self.assertIn(form_start, page)
        delete_form = page.split(form_start)[1]
        self.assertIn('class="button-danger"', delete_form)
        self.assertIn(f'href="{detail_url}#comment-{comment_id}">Cancel</a>', delete_form)
        self.assertIn('Add project details', self.client.get(detail_url).get_data(as_text=True))
        self.assertEqual(self.client.post(delete_url).status_code, 400)
        self.assertIn('Add project details', self.client.get(detail_url).get_data(as_text=True))

        token = re.search(r'name="csrf_token" value="([^"]+)"', delete_form).group(1)
        self.assertEqual(self.client.post(delete_url, data={'csrf_token': token}).status_code, 303)
        self.assertEqual(self.client.get(delete_url).status_code, 404)
        self.assertIn('Resume text', self.client.get(detail_url).get_data(as_text=True))

    def test_names_and_ownership_visible_without_private_email(self):
        """Show public names and ownership on résumés while keeping email addresses private."""
        detail = self.client.get(f'/resumes/{self.resume["id"]}').get_data(as_text=True)
        self.assertIn('Sam</a>', detail)
        self.assertNotIn('private-peer@example.com', detail)
        profile = self.client.get(f'/reviewers/{self.peer["id"]}').get_data(as_text=True)
        self.assertIn('Sam feedback', profile)
        self.assertNotIn('private-peer@example.com', profile)
        self.assertIn('Your résumé', self.client.get('/resumes').get_data(as_text=True))
        self.login(self.peer['id'])
        self.assertNotIn('Your résumé', self.client.get('/resumes').get_data(as_text=True))

    def test_name_update_uses_session_identity_and_escapes_html(self):
        """Update the signed-in account and render its public name with HTML escaping."""
        response = self.post_account({'display_name': '<b>Alex</b>', 'user_id': self.peer['id']})
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_user_by_id(self.peer['id'])['display_name'], 'Sam')
        page = self.client.get(f'/reviewers/{self.owner["id"]}').get_data(as_text=True)
        self.assertIn('&lt;b&gt;Alex&lt;/b&gt;', page)
        self.assertNotIn('<b>Alex</b>', page)

    def test_invalid_names_and_csrf_rejected(self):
        """Reject invalid public names and requests without a valid form token."""
        for name in (' ', 'x' * 81, 'email@example.com', 'hidden\x00name'):
            with self.subTest(name=name):
                self.assertEqual(self.post_account({'display_name': name}).status_code, 400)
        self.assertEqual(self.client.post('/account', data={'display_name': 'Forged'}).status_code, 400)
        with self.app.app_context():
            self.assertEqual(database.get_user_by_id(self.owner['id'])['display_name'], 'Alex')

    def test_existing_account_migration_preserves_data_and_is_repeatable(self):
        """Upgrade an existing account twice and preserve its saved data."""
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute('ALTER TABLE users DROP COLUMN display_name')
            conn.execute('PRAGMA user_version = 2')
            conn.commit()
        backup = Path(self.temp.name) / 'before.sqlite'
        with self.app.app_context():
            self.assertTrue(upgrade_db(backup))
            self.assertEqual(database.get_user_by_id(self.owner['id'])['display_name'], 'Reviewer')
            self.assertEqual(database.get_resume_by_id(self.resume['id'])['content'], 'Resume text')
            self.assertFalse(upgrade_db(Path(self.temp.name) / 'unused.sqlite'))
        with closing(sqlite3.connect(backup)) as conn:
            self.assertNotIn('display_name', [row[1] for row in conn.execute('PRAGMA table_info(users)')])
        self.assertFalse((Path(self.temp.name) / 'unused.sqlite').exists())

    def test_registration_saves_public_name(self):
        """Confirm registration stores the chosen public display name."""
        client = self.app.test_client()
        page = client.get('/register').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        response = client.post('/register', data={
            'email': 'new@example.com', 'password': 'long-test-password',
            'display_name': '  Taylor  ', 'csrf_token': token,
        })
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_user_by_email('new@example.com')['display_name'], 'Taylor')

    def test_anonymous_account_updates_redirect(self):
        """Redirect anonymous attempts to update an account to sign-in."""
        self.client = self.app.test_client()
        page = self.client.get('/login').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        self.assertEqual(self.client.post('/account', data={'display_name': 'No', 'csrf_token': token}).status_code, 302)

    def test_registration_requires_name_and_preserves_first_error(self):
        """Keep the first validation error when registration also lacks a display name."""
        client = self.app.test_client()
        token = re.search(r'name="csrf_token" value="([^"]+)"', client.get('/register').get_data(as_text=True)).group(1)
        for name in ('', '   ', 'email@example.com'):
            response = client.post('/register', data={'email': 'missing@example.com',
                'password': 'long-test-password', 'display_name': name, 'csrf_token': token})
            self.assertEqual(response.status_code, 400)
        with self.app.app_context():
            self.assertIsNone(database.get_user_by_email('missing@example.com'))
        response = client.post('/register', data={'email': 'missing@example.com',
            'password': 'short', 'display_name': '@invalid', 'csrf_token': token})
        self.assertIn('Use a password', response.get_data(as_text=True))
        self.assertNotIn('Use a display name', response.get_data(as_text=True))
        response = client.post('/register', data={'email': 'invalid',
            'password': 'short', 'display_name': '@invalid', 'csrf_token': token})
        self.assertIn('Enter a valid email', response.get_data(as_text=True))

    def test_duplicate_names_have_distinct_public_reviewer_numbers(self):
        """Distinguish reviewers who chose the same display name by their public numbers."""
        with self.app.app_context():
            duplicate = database.create_user('duplicate@example.com', 'unused', 'Sam')
            database.create_comment(self.resume['id'], duplicate['id'], 'Different advice')
        page = self.client.get(f'/resumes/{self.resume["id"]}').get_data(as_text=True)
        for user in (self.peer, duplicate):
            self.assertIn(f'(reviewer #{user["id"]})', page)
            profile = self.client.get(f'/reviewers/{user["id"]}').get_data(as_text=True)
            self.assertIn(f'Reviewer #{user["id"]}', profile)
        self.assertNotIn('duplicate@example.com', page)
        self.assertIn('class="badge">Your résumé', self.client.get('/resumes').get_data(as_text=True))

    def test_version_three_upgrade_adds_identity_without_losing_flags(self):
        """Upgrade a version-three fixture with identity fields while retaining feedback flags."""
        with self.app.app_context():
            comment = database.list_comments(self.resume['id'])[0]
            database.flag_exaggeration(comment['id'], 1)
            database.save_rating(comment['id'], self.owner['id'], 1)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute('ALTER TABLE users DROP COLUMN display_name')
            conn.execute('PRAGMA user_version = 3')
            conn.commit()
        with self.app.app_context():
            self.assertFalse(database.is_ready())
            self.assertTrue(upgrade_db(Path(self.temp.name) / 'v3-backup.sqlite'))
            self.assertTrue(database.is_ready())
            self.assertEqual(database.get_comment_by_id(comment['id'])['pushes_exaggeration'], 1)
            self.assertEqual(database.get_reputation(self.peer['id'])['total'], 1)
        profile = self.client.get(f'/reviewers/{self.peer["id"]}').get_data(as_text=True)
        self.assertIn('3 rated reviews (1 so far)', profile)
        self.assertNotIn('rated comments marked helpful', profile)
        self.assertEqual(self.client.get('/resumes?field=Software+engineering').status_code, 200)
