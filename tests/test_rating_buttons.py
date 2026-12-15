import re
import tempfile
import unittest
from pathlib import Path

from app_fixtures import create_test_app
from backend import database, sqlite_storage


class RatingButtonStateTests(unittest.TestCase):
    """The owner can see which rating they chose, and list titles hide database IDs."""

    def setUp(self):
        """Seed a résumé owner and peer feedback for testing the rating controls."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'),
                               'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
            self.rated, self.unhelpful, self.unrated = [
                database.create_comment(self.resume, self.peer, f'Advice {n}')['id'] for n in range(3)]
            database.save_rating(self.rated, self.owner, 1)
            database.save_specificity(self.rated, self.owner, 0)
            database.save_rating(self.unhelpful, self.owner, 0)

    def get(self, url):
        """Load a page as the owner and return the rendered HTML."""
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.owner
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def comment_html(self, page, comment_id):
        """Return the HTML of one comment, from its anchor to the next comment."""
        start = page.index(f'id="comment-{comment_id}"')
        following = page.find('id="comment-', start + 1)
        return page[start:following if following != -1 else len(page)]

    def pressed(self, html, name, value):
        """Find a rating button and return its pressed state and visible text."""
        button = re.search(rf'<button[^>]*name="{name}" value="{value}"[^>]*>(.*?)</button>', html)
        self.assertIsNotNone(button, f'{name}={value} button missing')
        return 'aria-pressed="true"' in button.group(0), button.group(1).strip()

    def test_chosen_rating_is_marked_and_announced(self):
        """Check that the chosen rating is visible and has the correct pressed state."""
        page = self.get(f'/resumes/{self.resume}')
        rated = self.comment_html(page, self.rated)
        self.assertEqual(self.pressed(rated, 'helpful', 1), (True, '<span aria-hidden="true">✓</span> Helpful'))
        self.assertEqual(self.pressed(rated, 'helpful', 0), (False, 'Not helpful'))
        self.assertEqual(self.pressed(rated, 'specific', 1), (False, 'Specific'))
        self.assertEqual(self.pressed(rated, 'specific', 0), (True, '<span aria-hidden="true">✓</span> Vague'))

        unhelpful = self.comment_html(page, self.unhelpful)
        self.assertEqual(self.pressed(unhelpful, 'helpful', 1), (False, 'Helpful'))
        self.assertEqual(self.pressed(unhelpful, 'helpful', 0), (True, '<span aria-hidden="true">✓</span> Not helpful'))

    def test_unrated_comment_has_no_chosen_option(self):
        """Leave all rating options unpressed when there is no rating."""
        unrated = self.comment_html(self.get(f'/resumes/{self.resume}'), self.unrated)
        self.assertEqual(self.pressed(unrated, 'helpful', 1), (False, 'Helpful'))
        self.assertEqual(self.pressed(unrated, 'helpful', 0), (False, 'Not helpful'))
        self.assertNotIn('name="specific"', unrated)  # specificity is asked only after rating

    def test_feedback_destinations_and_dates_have_semantic_markup(self):
        """Verify review links and dates use accessible HTML elements."""
        page = self.get(f'/resumes/{self.resume}')
        self.assertIn(f'id="comment-{self.rated}" tabindex="-1"', page)
        self.assertIn('id="line-1" tabindex="-1"', page)
        utc_time = r'<time [^>]*datetime="\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"'
        self.assertGreaterEqual(len(re.findall(utc_time, page)), 2)
        self.assertRegex(self.get('/my-resumes'), utc_time)

    def test_owner_updates_feedback_and_removes_only_the_rating(self):
        """Change the rating and remove it while preserving the peer's review."""
        path = f'/resumes/{self.resume}'
        actions = f'/comments/{self.rated}'
        owner = self.app.test_client()
        peer = self.app.test_client()
        with owner.session_transaction() as session:
            session['user_id'] = self.owner
        with peer.session_transaction() as session:
            session['user_id'] = self.peer

        denied = peer.post(actions + '/specificity', data={'specific': '1'})
        self.assertEqual(denied.status_code, 403)
        review = self.comment_html(peer.get(path).text, self.rated)
        self.assertIn('Owner rated this helpful and vague.', review)

        no_rating = owner.post(f'/comments/{self.unrated}/specificity', data={'specific': '1'})
        self.assertEqual(no_rating.status_code, 400)
        self.assertIn('Rate whether it was helpful first.', no_rating.text)
        updates = [
            ('/specificity', {'specific': '1'}),
            ('/applied', {'applied': '1'}),
            ('/exaggeration', {'flagged': '1'}),
        ]
        for endpoint, fields in updates:
            with self.subTest(endpoint=endpoint):
                response = owner.post(actions + endpoint, data=fields)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.location, f'{path}#comment-{self.rated}')

        review = self.comment_html(peer.get(path).text, self.rated)
        self.assertIn('Owner rated this helpful and specific.', review)
        self.assertIn('The owner applied this advice.', review)
        self.assertIn('The owner says this advice pushes them to exaggerate.', review)

        removed = owner.post(actions + '/rating/delete')
        self.assertEqual(removed.status_code, 303)
        review = self.comment_html(peer.get(path).text, self.rated)
        self.assertNotIn('Owner rated this', review)
        self.assertIn('Advice 0', review)
        self.assertIn('The owner applied this advice.', review)
        self.assertIn('The owner says this advice pushes them to exaggerate.', review)

    def test_head_keeps_both_feedback_notices_for_the_next_get(self):
        """Keep rating and applied notices until the next GET displays them."""
        owner = self.app.test_client()
        with owner.session_transaction() as session:
            session['user_id'] = self.owner
        path = f'/resumes/{self.resume}'
        actions = f'/comments/{self.unrated}'
        rating = owner.post(actions + '/rating', data={'helpful': '1'})
        applied = owner.post(actions + '/applied', data={'applied': '1'})
        self.assertEqual(rating.status_code, 303)
        self.assertEqual(applied.status_code, 303)

        head = owner.head(path)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.data, b'')

        first_view = owner.get(path)
        self.assertEqual(first_view.status_code, 200)
        for notice in ('Feedback rating saved.', 'Marked as applied.'):
            self.assertEqual(first_view.text.count(notice), 1)
        self.assertEqual(head.content_length, first_view.content_length)

        next_view = owner.get(path)
        self.assertEqual(next_view.status_code, 200)
        for notice in ('Feedback rating saved.', 'Marked as applied.'):
            self.assertNotIn(notice, next_view.text)

    def test_list_titles_hide_database_ids(self):
        """Keep internal résumé IDs out of the text of list titles."""
        page = self.get('/my-resumes')
        self.assertIn('>Research</a>', page)
        self.assertNotIn(f'Research #{self.resume}', page)
        self.assertIn('aria-label="Research résumé, submitted', page)


if __name__ == '__main__':
    unittest.main()
