from pathlib import Path
import sqlite3
from contextlib import closing
import unittest
from sqlalchemy import select, func
import test_uploads as fixtures
from backend import database, sqlite_storage
from backend.models import ResumeRevision
from backend.sqlite_upgrade import upgrade_db
from helpers import upgrade_sample


class FeedbackIntegrationTests(unittest.TestCase):
    setUp = fixtures.UploadTests.setUp
    post = fixtures.UploadTests.post

    def test_imported_replacement_stays_plain_and_snapshots_only_on_save(self):
        """Keep an imported replacement plain and create a revision only when it is saved."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        with self.app.app_context():
            record = database.create_resume(self.owner['id'], '<p><strong>Original</strong></p>', 'Software engineering', '', content_format='html')
            original_revision = database.get_current_revision(record['id'])
            comment = database.create_comment(record['id'], self.other['id'], 'About the original', revision_id=original_revision['id'])
        result = self.post(f'/resumes/{record["id"]}/import', data={'content_format': 'html', 'resume': '<p>Draft</p>'}, payload=fixtures.docx_bytes())
        self.assertEqual(result.status_code, 200)
        self.assertIn('name="content_format" value="plain"', result.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(database.get_current_revision(record['id'])['id'], original_revision['id'])
            self.assertEqual(database.get_resume_by_id(record['id'])['content_format'], 'html')
        saved = self.post(f'/resumes/{record["id"]}/edit', data={'resume': 'Corrected import', 'content_format': 'plain'})
        self.assertEqual(saved.status_code, 303)
        with self.app.app_context():
            updated = database.get_resume_by_id(record['id'])
            self.assertEqual(updated['content_format'], 'plain')
            self.assertEqual(updated['target_field'], 'Software engineering')
            self.assertNotEqual(database.get_current_revision(record['id'])['id'], original_revision['id'])
            self.assertEqual(database.get_comment_by_id(comment['id'])['revision_id'], original_revision['id'])
            self.assertEqual(database.get_revision(record['id'], original_revision['id'])['content_format'], 'html')

    def test_import_failure_preserves_rich_text_draft_format(self):
        """Retain the editable formatted draft when file import fails."""
        result = self.post(data={'content_format': 'html', 'resume': '<p>Keep draft</p>'}, filename='bad.pdf', payload=b'bad')
        self.assertEqual(result.status_code, 400)
        page = result.get_data(as_text=True)
        self.assertIn('name="content_format" value="html"', page)
        self.assertIn('&lt;p&gt;Keep draft&lt;/p&gt;', page)

    def test_import_failure_uses_plain_for_an_unknown_draft_format(self):
        """Use plain text when a failed import receives an unrecognized draft format."""
        result = self.post(data={'content_format': 'unknown', 'resume': 'Keep my draft'},
                           filename='bad.pdf', payload=b'bad')
        self.assertEqual(result.status_code, 400)
        page = result.get_data(as_text=True)
        self.assertIn('name="content_format" value="plain"', page)
        self.assertIn('Keep my draft', page)



class SchemaTwoTests(unittest.TestCase):
    def test_complete_v2_upgrade_preserves_accounts_ratings_and_unknown_history(self):
        """Upgrade version-two data while retaining accounts and ratings and leaving unknown review history unset."""
        backup = upgrade_sample(self)
        with closing(sqlite3.connect(backup)) as original:
            self.assertEqual(original.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(original.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
        with self.app.app_context():
            self.assertTrue(database.is_ready())
            self.assertEqual(database.get_user_by_id(1)['display_name'], 'Reviewer')
            self.assertEqual(database.get_user_by_id(1)['review_fields'], [])
            self.assertEqual(database.get_resume_by_id(1)['content_format'], 'plain')
            self.assertEqual(database.get_resume_by_id(1)['content'], '<b>Literal old text</b>')
            self.assertEqual(len(database.list_resumes(target_field='Software engineering')), 1)
            comment = database.get_comment_by_id(1)
            self.assertIsNone(comment['revision_id'])
            self.assertIsNone(comment['parent_id'])
            self.assertEqual(database.get_reputation(2)['total'], 1)
            self.assertFalse(upgrade_db(Path(self.temp.name) / 'unused.sqlite'))
            self.assertEqual(sqlite_storage.get_db().scalar(select(func.count()).select_from(ResumeRevision)), 1)
