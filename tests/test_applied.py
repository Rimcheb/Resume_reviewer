import tempfile
import unittest
from pathlib import Path
from app_fixtures import create_test_app
from backend import database


class AppliedTests(unittest.TestCase):
    def test_applied_mark_and_exaggeration_flag_together(self):
        """Check that a comment can be marked as applied and flagged as exaggerated."""
        with tempfile.TemporaryDirectory() as folder:
            app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test', 'DATABASE': str(Path(folder) / 'db.sqlite')})
            try:
                app.test_cli_runner().invoke(args=['init-db'])
                with app.app_context():
                    owner = database.create_user('owner@example.com', 'x')['id']
                    reviewer = database.create_user('reviewer@example.com', 'x')['id']
                    resume = database.create_resume(owner, 'Resume text', 'Research', '')['id']
                    comment = database.create_comment(resume, reviewer, 'Add numbers')['id']

                    database.mark_applied(comment, 1)
                    database.flag_exaggeration(comment, 1)
                    database.save_rating(comment, owner, 1)
                    saved = database.get_comment_by_id(comment)
                    self.assertEqual((saved['applied'], saved['pushes_exaggeration']), (1, 1))

                    database.update_comment(comment, 'Add numbers')  # unchanged text keeps the endorsements
                    self.assertEqual(database.get_comment_by_id(comment)['applied'], 1)
                    self.assertIn(comment, database.list_ratings(resume))

                    database.update_comment(comment, 'Different advice')  # changed text clears them
                    self.assertEqual(database.get_comment_by_id(comment)['applied'], 0)
                    self.assertNotIn(comment, database.list_ratings(resume))
            finally:
                app.extensions['database_engine'].dispose()


if __name__ == '__main__':
    unittest.main()
