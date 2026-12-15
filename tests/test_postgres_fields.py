"""Check category filtering and feed pagination against real Postgres."""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import String, column, create_engine, select, values
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend import database
from backend.feedback_api import create_app
from backend.fields import ALIASES, CANONICAL, normalize_field, postgres_field


@unittest.skipUnless(os.getenv('TEST_POSTGRES_URL'), 'Set TEST_POSTGRES_URL for Postgres checks')
class PostgresFieldTests(unittest.TestCase):
    def setUp(self):
        """Connect to the configured Postgres test database and register engine cleanup."""
        self.url = make_url(os.environ['TEST_POSTGRES_URL'])
        self.engine = create_engine(self.url, hide_parameters=True)
        self.addCleanup(self.engine.dispose)

    def test_normalization_matches_python(self):
        """Compare Postgres role normalization with the Python implementation."""
        labels = list(ALIASES) + list(CANONICAL)
        labels += [' SWE ', ' SOFTWARE\t ENGINEERING INTERN ', 'Data scientist internship',
                   'Unlisted role', 'SWE-not-real', '', '%', '_', ' ' * 101 + 'SWE']
        rows = values(column('label', String), name='sample').data([(label,) for label in labels])
        with self.engine.connect() as connection:
            actual = connection.execute(select(rows.c.label, postgres_field(rows.c.label))).all()
        self.assertEqual(actual, [(label, normalize_field(label)) for label in labels])

    @patch("backend.review_credits.FREE_POSTS", 5)
    def test_filter_happens_before_pagination(self):
        """Confirm the role filter is applied before taking a page of results."""
        schema = f'test_feed_{uuid4().hex}'
        with self.engine.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop_schema():
            """Remove the isolated schema used for the PostgreSQL feed test."""
            with self.engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop_schema)
        app = create_app({
            'TESTING': True,
            'DATABASE_URL': self.url.update_query_dict({'options': f'-csearch_path={schema}'}),
            'FEEDBACK_API_KEY': 'test-feed-key',
        })
        self.addCleanup(app.extensions['database_engine'].dispose)
        init = app.test_cli_runner().invoke(args=['init-db'])
        self.assertEqual(init.exit_code, 0, init.output)
        with app.app_context():
            member = database.create_user('reader@example.com', 'unused', 'Reader')
            member_id = member['id']
            database.create_resume(member_id, 'Oldest example', 'SWE', '')
            expected = database.create_resume(member_id, 'Second matching example', 'software developer', '')
            database.create_resume(member_id, 'Another category', 'Finance', '')
            database.create_resume(member_id, 'Newest matching example', 'Software engineering intern', '')
            database.create_resume(member_id, 'Newest example overall', 'Research', '')

        result = app.test_client().get('/api/resumes', query_string={
            'field': 'Software engineering', 'limit': 1, 'offset': 1,
        }, headers={'Authorization': 'Bearer test-feed-key', 'X-User-ID': str(member_id)})
        self.assertEqual(result.status_code, 200)
        self.assertEqual([row['id'] for row in result.json], [expected['id']])
