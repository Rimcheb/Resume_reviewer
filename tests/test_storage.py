import os
import stat
import tempfile
import unittest
from pathlib import Path
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from app_fixtures import create_test_app
from backend import database

class StorageTests(unittest.TestCase):
    def test_failed_backup_leaves_no_file_and_can_be_retried(self):
        """Clean up an incomplete backup so the same destination can be used on retry."""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.sqlite'
            destination = Path(folder) / 'backup.sqlite'
            invalid_contents = b'Invalid SQLite fixture'
            source.write_bytes(invalid_contents)
            app = create_test_app({'TESTING': True, 'SECRET_KEY': 'test-only',
                              'DATABASE': str(source), 'DATABASE_URL': None})
            try:
                runner = app.test_cli_runner()
                backup_args = ['backup-db', '--backup', str(destination)]
                failure = runner.invoke(args=backup_args)
                self.assertEqual(failure.exit_code, 1, failure.output)
                self.assertIn('Backup failed', failure.output)
                self.assertFalse(destination.exists())
                self.assertEqual(source.read_bytes(), invalid_contents)

                source.unlink()
                self.assertEqual(runner.invoke(args=['init-db']).exit_code, 0)
                success = runner.invoke(args=backup_args)
                self.assertEqual(success.exit_code, 0, success.output)
                snapshot = destination.read_bytes()
                self.assertTrue(snapshot.startswith(b'SQLite format 3'))
                if os.name == 'posix':
                    self.assertEqual(stat.S_IMODE(destination.stat().st_mode) & 0o077, 0)
                self.assertEqual(runner.invoke(args=backup_args).exit_code, 1)
                self.assertEqual(destination.read_bytes(), snapshot)
            finally:
                app.extensions['database_engine'].dispose()

    def test_explicit_initialization_preserves_existing_rows_and_constraints(self):
        """Require explicit storage setup and keep existing records and constraints intact."""
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'db.sqlite'
            app=create_test_app({'TESTING':True,'SECRET_KEY':'test-only','DATABASE':str(path)})
            try:
                self.assertFalse(path.exists())
                runner=app.test_cli_runner()
                self.assertEqual(runner.invoke(args=['init-db']).exit_code,0)
                with app.app_context():
                    user=database.create_user('test@example.com','hashed-value')
                    self.assertIsNone(database.create_user('test@example.com','another'))
                    self.assertEqual(database.get_user_by_id(user['id'])['email'],'test@example.com')
                result=runner.invoke(args=['init-db'])
                self.assertNotEqual(result.exit_code,0)
                self.assertIn('Nothing was changed',result.output)
                with app.extensions['database_engine'].begin() as connection:
                    self.assertEqual(
                        set(inspect(connection).get_table_names()),
                        {'users', 'resumes', 'resume_revisions', 'comments', 'comment_ratings', 'review_claims', 'review_credits', 'review_starts'},
                    )
                    self.assertEqual(connection.exec_driver_sql('SELECT count(*) FROM users').scalar(),1)
                    self.assertEqual(connection.exec_driver_sql('PRAGMA foreign_keys').scalar(),1)
                with self.assertRaises(IntegrityError):
                    with app.extensions['database_engine'].begin() as connection:
                        connection.exec_driver_sql("INSERT INTO resumes(user_id,content) VALUES (999,'Invalid owner')")
            finally:
                app.extensions['database_engine'].dispose()
