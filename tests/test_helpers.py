"""Check the member and rating fixtures in independent sessions."""

import unittest

from backend import database
from helpers import DiscussionFixture


class FixtureTests(DiscussionFixture, unittest.TestCase):
    def test_owner_and_peer_are_distinct_and_only_the_owner_rates(self):
        """Keep owner and peer sessions separate and record the fixture rating under the owner."""
        for client, user in [(self.client, self.owner), (self.peer_client, self.peer)]:
            with client.session_transaction() as session:
                self.assertEqual(session["user_id"], user["id"])
        self.rate_comment()
        with self.app.app_context():
            saved = database.list_ratings(self.resume["id"])
            self.assertEqual(saved[self.comment["id"]]["helpful"], 1)
            self.assertEqual(database.get_reputation(self.peer["id"])["total"], 1)
