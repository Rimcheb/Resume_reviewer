import re
import sqlite3
import unittest
from unittest.mock import patch
from contextlib import closing
from pathlib import Path
from backend import database
from backend.sqlite_upgrade import upgrade_db
from helpers import DiscussionFixture


class ProfileTests(DiscussionFixture, unittest.TestCase):

    def post(self, path, data):
        """Submit profile settings with the token from the account page."""
        page = self.client.get('/account').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        return self.client.post(path, data={**data, 'csrf_token': token})

    def test_legacy_name_update_leaves_other_profile_fields_alone(self):
        """An actionless POST may only change the display name."""
        self.assertIn('name="action" value="save_profile"', self.client.get('/account').text)
        self.post('/account', dict(action='save_profile', display_name='Alex',
                                   expertise_bio='Original', review_fields=['Finance']))
        response = self.post('/account', dict(display_name='Morgan', expertise_bio='Ignored',
                                              review_fields=['Research']))
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            user = database.get_user_by_id(self.owner['id'])
            self.assertEqual(user['display_name'], 'Morgan')
            self.assertEqual(user['expertise_bio'], 'Original')
            self.assertEqual(user['review_fields'], ['Finance'])

    def test_combined_profile_validates_before_saving_and_keeps_edits(self):
        """Reject the whole update while redisplaying the attempted edits."""
        saved = dict(display_name='Alex', expertise_bio='Original', review_fields=['Finance'])
        self.assertEqual(self.post('/account', {'action': 'save_profile', **saved}).status_code, 303)
        edits = dict(display_name='Morgan', expertise_bio='New bio', review_fields=['Research'])
        for invalid in (dict(display_name='bad@name'), dict(expertise_bio='x' * 501),
                        dict(review_fields=['Research', 'unknown'])):
            with self.subTest(invalid=invalid):
                submitted = {**edits, **invalid}
                response = self.post('/account', {'action': 'save_profile', **submitted})
                self.assertEqual(response.status_code, 400)
                self.assertIn('role="alert"', response.text)
                self.assertIn(submitted['display_name'], response.text)
                self.assertIn(submitted['expertise_bio'], response.text)
                self.assertRegex(response.text, r'value="Research"\s+checked')
                with self.app.app_context():
                    user = database.get_user_by_id(self.owner['id'])
                    self.assertEqual({key: user[key] for key in saved}, saved)
        page = self.client.get('/account').text
        self.assertIn(f'href="/reviewers/{self.owner["id"]}"', page)
        self.assertEqual(self.client.get(f'/reviewers/{self.owner["id"]}').status_code, 200)

    def test_public_profile_has_name_fields_bio_without_private_account_data(self):
        """Show the reviewer's name, specialties, and bio while keeping account data private."""
        self.assertEqual(self.post('/account/fields', {'review_fields': ['Data science', 'Software engineering', 'invalid']}).status_code, 303)
        self.assertEqual(self.post('/account/bio', {'expertise_bio': 'Built Python projects and reviewed internship résumés.'}).status_code, 303)
        page = self.client.get(f'/reviewers/{self.owner["id"]}').get_data(as_text=True)
        for text in ('Alex feedback', 'Software engineering', 'Data science', 'Built Python projects', 'self-reported', 'Edit your expertise'):
            self.assertIn(text, page)
        self.assertNotIn('private-owner@example.com', page)
        self.assertNotIn('unused', page)
        self.assertNotIn('<li>invalid</li>', page)
        self.login(self.peer['id'])
        self.assertNotIn('Edit your expertise', self.client.get(f'/reviewers/{self.owner["id"]}').get_data(as_text=True))

    def test_bio_updates_use_session_identity_and_escape_markup(self):
        """Update the signed-in reviewer's bio and escape markup in the public profile."""
        self.post('/account/bio', {'expertise_bio': '<script>alert(1)</script>', 'user_id': self.peer['id']})
        with self.app.app_context():
            self.assertEqual(database.get_user_by_id(self.peer['id'])['expertise_bio'], '')
        page = self.client.get(f'/reviewers/{self.owner["id"]}').get_data(as_text=True)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', page)
        self.assertNotIn('<script>alert(1)</script>', page)

    def test_empty_bio_can_be_cleared_and_limits_reject_invalid_updates(self):
        """Allow clearing a bio and reject a replacement that fails validation."""
        self.post('/account/bio', {'expertise_bio': 'Experience'})
        for bio in ('x'*501, 'Bad\x00bio'):
            self.assertEqual(self.post('/account/bio', {'expertise_bio': bio}).status_code, 400)
        with self.app.app_context():
            self.assertEqual(database.get_user_by_id(self.owner['id'])['expertise_bio'], 'Experience')
        self.assertEqual(self.post('/account/bio', {'expertise_bio': '  '}).status_code, 303)
        page = self.client.get(f'/reviewers/{self.owner["id"]}').get_data(as_text=True)
        self.assertIn('No expertise bio shared yet.', page)
        self.assertIn('No review fields shared yet.', page)
        self.assertEqual(self.client.post('/account/bio', data={'expertise_bio': 'No token'}).status_code, 400)

    @patch("backend.review_credits.FREE_POSTS", 2)
    def test_preferences_prioritize_known_aliases_without_hiding_other_fields(self):
        """Rank preferred roles and their aliases first while keeping other results visible."""
        self.post('/account/fields', {'review_fields': ['Software engineering']})
        with self.app.app_context():
            database.create_resume(self.peer['id'], 'Finance example', 'Finance', '')
            database.create_resume(self.peer['id'], 'SWE example', 'SWE', '')
            records = database.list_resumes(preferred_fields=['Software engineering'])
            self.assertEqual(records[0]['target_field'], 'SWE')
        page = self.client.get('/resumes').get_data(as_text=True)
        self.assertIn('Resumes in your fields', page)
        self.assertLess(page.index('>SWE</a>'), page.index('>Finance</a>'))
        cards = re.findall(r"<article\b[^>]*>(.*?)</article>", page, re.S)
        self.assertIn("In your fields", next(card for card in cards if ">SWE</a>" in card))
        self.assertIn("Outside your fields", next(card for card in cards if ">Finance</a>" in card))

    def test_profiles_and_updates_require_login(self):
        """Require sign-in to access reviewer profiles and update their settings."""
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get(f'/reviewers/{self.owner["id"]}').status_code, 302)
        page = anonymous.get('/login').get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        self.assertEqual(anonymous.post('/account/bio', data={'expertise_bio': 'No', 'csrf_token': token}).status_code, 302)
        self.assertEqual(self.client.get('/reviewers/999999').status_code, 404)

    def test_v6_upgrade_keeps_accounts_and_data_and_can_repeat(self):
        """Repeat the version-six upgrade and confirm existing account data remains available."""
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute('ALTER TABLE users DROP COLUMN review_fields')
            conn.execute('ALTER TABLE users DROP COLUMN expertise_bio')
            conn.execute('PRAGMA user_version = 6')
            conn.commit()
        backup = Path(self.temp.name) / 'v6.sqlite'
        with self.app.app_context():
            self.assertTrue(upgrade_db(backup))
            user = database.get_user_by_id(self.owner['id'])
            self.assertEqual(user['display_name'], 'Alex')
            self.assertEqual(user['review_fields'], [])
            self.assertEqual(user['expertise_bio'], '')
            self.assertEqual(database.get_resume_by_id(self.resume['id'])['content'], 'Resume text')
            self.assertFalse(upgrade_db(Path(self.temp.name) / 'unused.sqlite'))
        with closing(sqlite3.connect(backup)) as conn:
            self.assertNotIn('expertise_bio', [r[1] for r in conn.execute('PRAGMA table_info(users)')])
