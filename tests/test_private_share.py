import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from app_fixtures import create_test_app
from backend import database, sqlite_storage


class PrivateShareTests(unittest.TestCase):
    def setUp(self):
        """Seed a private résumé and the accounts used to test its audience."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '', share_token='tok-1')['id']

    def as_owner(self):
        """Return a fresh test client authenticated as the owner."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.owner
        return client

    def token(self):
        """Read the current sharing token from the résumé record."""
        with self.app.app_context():
            return database.get_resume_by_id(self.resume)['share_token']

    def test_head_share_link_redirects_without_changing_the_session(self):
        """Check that HEAD redirects without granting access to the private résumé."""
        client = self.as_owner()
        response = client.head('/r/tok-1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, f'/resumes/{self.resume}')
        self.assertEqual(response.data, b'')
        with client.session_transaction() as session:
            self.assertNotIn('share_tokens', session)

    def in_browse(self):
        """Return whether the private-résumé fixture appears in the browse results."""
        with self.app.app_context():
            return any(r['id'] == self.resume for r in database.list_resumes())

    def test_content_only_update_keeps_it_private(self):
        """Keep a résumé private when its owner changes only the content."""
        with self.app.app_context():
            database.update_resume(self.resume, 'New text', 'Research', '')
        self.assertEqual(self.token(), 'tok-1')
        self.assertFalse(self.in_browse())

    def test_edit_preserves_visibility_until_the_owner_chooses(self):
        """Retain the current audience until the owner submits a visibility change."""
        client = self.as_owner()
        url = f'/resumes/{self.resume}/edit'
        fields = {'resume': 'Updated research', 'target_field': 'Research'}
        self.assertEqual(client.post(url, data=fields).status_code, 303)
        self.assertEqual(self.token(), 'tok-1')
        self.assertEqual(client.post(url, data={**fields, 'private': '0'}).status_code, 303)
        self.assertIsNone(self.token())
        self.assertEqual(client.post(url, data={**fields, 'private': '1'}).status_code, 303)
        self.assertTrue(self.token())
        self.assertFalse(self.in_browse())

    def test_replace_link_in_one_step_and_stay_private(self):
        """Rotate a private sharing token without making the résumé public."""
        response = self.as_owner().post(f'/resumes/{self.resume}/share-link')
        self.assertEqual(response.status_code, 303)
        self.assertNotIn(self.token(), (None, 'tok-1'))
        self.assertFalse(self.in_browse())
        with self.app.app_context():
            self.assertIsNone(database.get_resume_by_token('tok-1'))

    def test_replace_link_preserves_an_overlapping_edit(self):
        """Retain an overlapping edit when the owner rotates a share link."""
        with self.app.app_context():
            snapshot = database.get_resume_by_id(self.resume)
            database.update_resume(self.resume, 'Edited draft', 'Finance', 'Check my projects')

        # The link request read the original résumé before the edit committed.
        with patch.object(database, 'get_resume_by_id', return_value=snapshot):
            response = self.as_owner().post(f'/resumes/{self.resume}/share-link')
        self.assertEqual(response.status_code, 303)
        with self.app.app_context():
            saved = database.get_resume_by_id(self.resume)
            self.assertEqual(saved['content'], 'Edited draft')
            self.assertEqual(saved['target_field'], 'Finance')
            self.assertEqual(saved['feedback_request'], 'Check my projects')
            self.assertIsNone(database.get_resume_by_token('tok-1'))
            self.assertTrue(saved['share_token'])

    def test_overlapping_private_edit_keeps_the_replacement_link(self):
        """Keep the replacement token when an overlapping private edit is saved."""
        with self.app.app_context():
            snapshot = database.get_resume_by_id(self.resume)
        client = self.as_owner()
        client.post(f'/resumes/{self.resume}/share-link')
        new_token = self.token()

        # The edit request already read the résumé before the link was replaced.
        with patch.object(database, 'get_resume_by_id', return_value=snapshot):
            response = client.post(f'/resumes/{self.resume}/edit', data={
                'resume': 'Edited draft', 'target_field': 'Finance', 'private': '1'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.token(), new_token)

    def test_new_member_lands_on_the_invite_after_signup(self):
        """Continue to the private invitation after a new member completes registration."""
        client = self.app.test_client()
        login_page = client.get('/r/tok-1', follow_redirects=True).get_data(as_text=True)
        signup = re.search(r'href="(/register[^"]*)"', login_page).group(1).replace('&amp;', '&')
        response = client.post(signup, data={'email': 'new@example.com', 'password': 'long-enough-1',
                                             'display_name': 'Neo'})
        self.assertEqual(response.status_code, 303)
        login_url = response.headers['Location']
        response = client.post(login_url, data={'email': 'new@example.com', 'password': 'long-enough-1'})
        self.assertEqual(urlsplit(response.headers['Location']).path, '/r/tok-1')
        page = client.get('/r/tok-1', follow_redirects=True).get_data(as_text=True)
        self.assertIn('Resume text', page)

    def test_comment_author_can_delete_after_the_share_link_is_replaced(self):
        """Allow the comment author to delete their comment after the share link changes."""
        reviewer = self.app.test_client()
        with self.app.app_context():
            reviewer_id = database.create_user('reviewer@example.com', 'x', 'Sam')['id']
            comment_id = database.create_comment(self.resume, reviewer_id, 'My review')['id']
        with reviewer.session_transaction() as session:
            session['user_id'] = reviewer_id
        discussion = f'/resumes/{self.resume}'
        delete_page = f'/comments/{comment_id}/delete'
        self.assertEqual(reviewer.get('/r/tok-1', follow_redirects=True).status_code, 200)
        self.assertIn(f'<a href="{discussion}#comment-{comment_id}">Cancel</a>',
                      reviewer.get(delete_page).text)

        self.assertEqual(self.as_owner().post(discussion + '/share-link').status_code, 303)
        self.assertEqual(reviewer.get(discussion).status_code, 404)
        confirmation = reviewer.get(delete_page)
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn('<a href="/resumes">Cancel</a>', confirmation.text)
        result = reviewer.post(delete_page, follow_redirects=True)
        self.assertEqual((result.status_code, result.request.path), (200, '/resumes'))
        self.assertIn('Comment deleted.', result.text)
        with self.app.app_context():
            self.assertIsNone(database.get_comment_by_id(comment_id))

    @patch("backend.review_credits.FREE_POSTS", 2)
    def test_notices_name_the_real_audience(self):
        """Check that privacy notices describe who can see the résumé and discussion."""
        client = self.as_owner()
        detail = client.get(f'/resumes/{self.resume}').get_data(as_text=True)
        edit = client.get(f'/resumes/{self.resume}/edit').get_data(as_text=True)
        self.assertIn('people who have', detail)
        self.assertNotIn('All signed-in members can read', detail)
        self.assertIn('id="private-visibility" name="private" value="1" checked', edit)
        with self.app.app_context():
            public = database.create_resume(self.owner, 'Public text', 'Research', '')['id']
        self.assertIn('All signed-in members can read', client.get(f'/resumes/{public}/edit').get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
