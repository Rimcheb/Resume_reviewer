"""Regression checks for the UTC label used on resumes and comments."""
import unittest
from backend.sqlite_storage import utc_timestamp


class TimestampTests(unittest.TestCase):
    def test_postgres_offset_is_converted_to_utc(self):
        self.assertEqual(utc_timestamp("2026-11-27 16:00:00+08"), "2026-11-27 08:00:00")
        self.assertEqual(utc_timestamp("2026-11-27 01:00:00+08"), "2026-11-26 17:00:00")

    def test_existing_sqlite_timestamp_is_preserved(self):
        self.assertEqual(utc_timestamp("2026-11-27 08:00:00"), "2026-11-27 08:00:00")
