"""Check category filtering on a real Postgres connection using read-only values."""

import os
import unittest
from sqlalchemy import Integer, String, column, create_engine, select, values
from backend.fields import ALIASES, CANONICAL, normalize_field, postgres_field


@unittest.skipUnless(os.getenv('TEST_POSTGRES_URL'), 'Set TEST_POSTGRES_URL for Postgres checks')
class PostgresFieldTests(unittest.TestCase):
    def setUp(self):
        """Connect to the configured Postgres test database and register engine cleanup."""
        self.engine = create_engine(os.environ['TEST_POSTGRES_URL'], hide_parameters=True)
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

    def test_filter_happens_before_pagination(self):
        """Confirm the role filter is applied before taking a page of results."""
        rows = values(column('id', Integer), column('label', String), name='sample').data([
            (1, 'Unknown'), (2, 'SWE'), (3, 'Finance'),
            (4, 'Software Engineering intern'), (5, 'software developer'),
        ])
        query = (select(rows.c.id).where(postgres_field(rows.c.label) == 'Software engineering')
                 .order_by(rows.c.id).limit(1).offset(1))
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(query).scalars().all(), [4])
