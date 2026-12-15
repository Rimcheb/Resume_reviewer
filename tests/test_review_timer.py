import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest import mock

from sqlalchemy import update
from sqlalchemy.exc import OperationalError

from app_fixtures import create_test_app
from backend import database, sqlite_storage

ANSWERS = {'clarity': 'My draft', 'formatting': 'One page', 'role_fit': 'Add SQL', 'top_changes': '1. Lead with impact'}


class ReviewTimerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'WTF_CSRF_ENABLED': False,
                               'DATABASE': str(Path(self.temp.name) / 'db.sqlite'), 'SESSION_COOKIE_SECURE': False})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        with self.app.app_context():
            sqlite_storage.init_db()
            self.owner = database.create_user('owner@example.com', 'x', 'Alex')['id']
            self.peer = database.create_user('peer@example.com', 'x', 'Sam')['id']
            self.resume = database.create_resume(self.owner, 'Resume text', 'Research', '')['id']
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user_id'] = self.peer

    def open_minutes_ago(self, minutes):
        self.client.get(f'/resumes/{self.resume}')          # records when the reviewer opened it
        with self.app.app_context():
            db = sqlite_storage.get_db()
            db.execute(update(sqlite_storage.ReviewStart).values(started_at=int(time.time()) - minutes * 60))
            db.commit()

    def comments(self):
        with self.app.app_context():
            return database.list_comments(self.resume)

    def test_deleted_resume_does_not_prompt_the_owner_to_restart_a_review(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.owner

        original = database.create_comment

        def delete_before_save(resume_id, *args, **kwargs):
            self.assertTrue(database.delete_resume(resume_id))
            return original(resume_id, *args, **kwargs)

        with mock.patch.object(database, 'create_comment', side_effect=delete_before_save):
            response = self.client.post(f'/resumes/{self.resume}/comments', data={'comment': 'Thanks!'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.comments(), [])

    def test_deleted_resume_with_revision_returns_not_found_for_owner(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.owner
        with self.app.app_context():
            revision_id = database.get_current_revision(self.resume)['id']

        create_comment = database.create_comment

        def delete_before_save(resume_id, *args, **kwargs):
            self.assertTrue(database.delete_resume(resume_id))
            return create_comment(resume_id, *args, **kwargs)

        with mock.patch.object(database, 'create_comment', side_effect=delete_before_save):
            response = self.client.post(f'/resumes/{self.resume}/comments',
                                        data={'comment': 'Thanks!', 'revision_id': revision_id})
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Your review may already be posted.', response.text)
        self.assertEqual(self.comments(), [])

    def test_early_post_keeps_draft_for_retry_without_javascript(self):
        self.open_minutes_ago(4)
        response = self.client.post(f'/resumes/{self.resume}/comments', data={**ANSWERS, 'line': '1'})
        page = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn('My draft', page)
        self.assertIn('id="review-timer"', page)
        self.assertIn('<button type="submit">Post comment</button>', page)
        self.assertEqual(self.comments(), [])

        self.open_minutes_ago(6)
        response = self.client.post(f'/resumes/{self.resume}/comments', data={**ANSWERS, 'line': '1'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(len(self.comments()), 1)

    def test_two_submissions_can_consume_the_same_timer_only_once(self):
        self.open_minutes_ago(6)
        checked_timer = Barrier(2, timeout=15)
        get_review_start = database.get_review_start

        def wait_after_read(resume_id, reviewer_id):
            started_at = get_review_start(resume_id, reviewer_id)
            checked_timer.wait()
            return started_at

        def submit(_):
            client = self.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = self.peer
            return client.post(f"/resumes/{self.resume}/comments", data={**ANSWERS, "line": "1"})

        with mock.patch.object(database, "get_review_start", side_effect=wait_after_read):
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = sorted(executor.map(submit, range(2)), key=lambda response: response.status_code)
        self.assertEqual([response.status_code for response in responses], [303, 400])
        duplicate = submit(None)
        self.assertEqual(duplicate.status_code, 400)
        for response in (responses[1], duplicate):
            page = response.get_data(as_text=True)
            self.assertIn("Your review may already be posted. Check the résumé page.", page)
            self.assertIn(ANSWERS["clarity"], page)
        self.assertEqual(len(self.comments()), 1)
        with self.app.app_context():
            self.assertEqual(database.review_balance(self.peer)["given"], 1)
            self.assertIsNone(database.get_review_start(self.resume, self.peer))

    def test_stale_submission_leaves_the_replacement_timer(self):
        self.open_minutes_ago(6)
        with self.app.app_context():
            started = database.get_review_start(self.resume, self.peer)
        self.open_minutes_ago(1)
        with self.app.app_context():
            fresh_start = database.get_review_start(self.resume, self.peer)
            self.assertIsNone(database.create_comment(self.resume, self.peer, "Old review", review_seconds=360,
                                                      review_started_at=started))
            self.assertEqual(database.get_review_start(self.resume, self.peer), fresh_start)
            self.assertEqual(database.list_comments(self.resume), [])

    def test_failed_save_leaves_the_timer_so_a_retry_posts_once(self):
        self.open_minutes_ago(6)
        error = OperationalError("award credit", {}, Exception())
        with mock.patch.object(sqlite_storage, "insert", side_effect=error):
            with self.assertRaises(OperationalError):
                self.client.post(f'/resumes/{self.resume}/comments', data={**ANSWERS, 'line': '1'})
        self.assertEqual(self.comments(), [])              # rolled back together
        self.assertEqual(self.client.post(f'/resumes/{self.resume}/comments', data={**ANSWERS, 'line': '1'}).status_code, 303)
        self.assertEqual(len(self.comments()), 1)
        with self.app.app_context():
            self.assertIsNone(database.get_review_start(self.resume, self.peer))

    def test_review_requires_a_start_and_accepts_exactly_five_minutes(self):
        path = f'/resumes/{self.resume}/comments'
        form = {**ANSWERS, 'line': '1'}
        started_at = 1_700_000_000
        with mock.patch('backend.comments.time') as clock:
            clock.time.return_value = started_at + 299
            missing = self.client.post(path, data=form)
            self.assertEqual(missing.status_code, 400)
            self.assertIn('Your review may already be posted.', missing.text)
            with self.app.app_context():
                database.start_review(self.resume, self.peer, started_at)

            early = self.client.post(path, data=form)
            self.assertEqual(early.status_code, 400)
            self.assertIn('Take about 1 more minute, then post again.', early.text)
            self.assertEqual(self.comments(), [])
            with self.app.app_context():
                self.assertEqual(database.get_review_start(self.resume, self.peer), started_at)

            clock.time.return_value = started_at + 300
            self.assertEqual(self.client.post(path, data=form).status_code, 303)
            self.assertEqual(self.comments()[0]['review_seconds'], 300)
            with self.app.app_context():
                self.assertIsNone(database.get_review_start(self.resume, self.peer))

    def test_head_does_not_start_a_review(self):
        url = f'/resumes/{self.resume}'
        with mock.patch('backend.resumes.time.time', return_value=int(time.time())):
            response = self.client.head(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, 'text/html')
            self.assertEqual(response.data, b'')
            with self.app.app_context():
                self.assertIsNone(database.get_review_start(self.resume, self.peer))
            get = self.client.get(url)
        self.assertEqual(response.content_length, get.content_length)
        with self.app.app_context():
            self.assertIsNotNone(database.get_review_start(self.resume, self.peer))

if __name__ == '__main__':
    unittest.main()
