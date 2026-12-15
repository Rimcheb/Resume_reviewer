"""Compare actual storage reads with and without secondary indexes on a fresh file."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import event

from app_fixtures import create_test_app
from backend import sqlite_storage as storage
from backend.models import Comment, CommentRating, Resume, User


def add_examples(connection):
    """Use tied timestamps to exercise the ID tiebreaker on both pages."""
    connection.execute(User.__table__.insert(), [
        {"id": i, "email": f"member{i}@example.com", "password_hash": "fixture"}
        for i in range(1, 5)
    ])
    resumes, comments, ratings = [], [], []
    for number in range(1, 101):
        owner = 1 if number % 2 else 2
        resumes.append({
            "id": number, "user_id": owner, "content": "Project",
            "created_at": "2026-01-01 00:00:00",
            "target_field": "Finance" if number % 3 == 0 else "SWE",
            "share_token": "private" if number == 99 else None,
        })
        for reviewer in (3, 4):
            key = len(comments) + 1
            comments.append({"id": key, "resume_id": number, "author_id": reviewer,
                             "content": "Example feedback", "created_at": "2026-01-02 00:00:00"})
            ratings.append({"comment_id": key, "rater_id": owner, "helpful": key % 2})
    connection.execute(Resume.__table__.insert(), resumes)
    connection.execute(Comment.__table__.insert(), comments)
    connection.execute(CommentRating.__table__.insert(), ratings)


def read_examples(engine, show_plans):
    """Capture generated SELECTs and reuse their bound parameters for EXPLAIN."""
    def explain(connection, cursor, statement, parameters, context, many):
        """Print SQLite's plan for each SELECT using its original bound parameters."""
        if statement.startswith("SELECT"):
            print(statement, parameters)
            cursor.execute("EXPLAIN QUERY PLAN " + statement, parameters)
            for row in cursor.fetchall():
                print("  ", row[3])

    if show_plans:
        event.listen(engine, "before_cursor_execute", explain)
    try:
        return {
            "first": storage.list_resumes(limit=3),
            "second": storage.list_resumes(limit=3, offset=3),
            "mine": storage.list_resumes(user_id=1, limit=3),
            "filtered": storage.list_resumes(target_field="Finance", limit=3, offset=3),
            "comments": storage.list_comments(50),
            "ratings": storage.list_ratings(50),
            "reputation": storage.get_reputation(3),
        }
    finally:
        if show_plans:
            event.remove(engine, "before_cursor_execute", explain)


def compare_reads(show_plans=False):
    """Only change indexes inside this temporary database. Keep unique constraints."""
    with tempfile.TemporaryDirectory() as folder:
        app = create_test_app({
            "TESTING": True, "SECRET_KEY": "fixture", "DATABASE_URL": None,
            "FEEDBACK_API_URL": None, "DATABASE": str(Path(folder) / "plans.sqlite"),
        })
        engine = app.extensions["database_engine"]
        indexes = Resume.__table__.indexes | Comment.__table__.indexes
        try:
            with app.app_context():
                storage.init_db()
            with engine.begin() as connection:
                for index in indexes:
                    index.drop(connection)
                add_examples(connection)
            if show_plans:
                print("SQLite", sqlite3.sqlite_version, "without secondary indexes")
            with app.app_context():
                before = read_examples(engine, show_plans)
            with engine.begin() as connection:
                for index in indexes:
                    index.create(connection)
            if show_plans:
                print("With model indexes")
            with app.app_context():
                after = read_examples(engine, show_plans)
            return before, after
        finally:
            engine.dispose()


class QueryPlanTests(unittest.TestCase):
    def test_indexes_preserve_order_visibility_and_scores(self):
        """Compare ordered feed pages, visibility, and feedback scores before and after indexing."""
        before, after = compare_reads()
        self.assertEqual(before, after)
        for name, ids in {"first": [100, 98, 97], "second": [96, 95, 94],
                          "mine": [99, 97, 95], "filtered": [87, 84, 81],
                          "comments": [99, 100]}.items():
            self.assertEqual([row["id"] for row in after[name]], ids, name)
        self.assertEqual(set(after["ratings"]), {99, 100})
        self.assertEqual(after["reputation"]["helpful"], 100)
        self.assertEqual(after["reputation"]["total"], 100)
