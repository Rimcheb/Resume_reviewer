"""Exercise the same record policies used by the web app and feedback API."""

import unittest

from flask import Flask, g, session
from werkzeug.exceptions import Forbidden, NotFound

from backend import permissions


class PermissionTests(unittest.TestCase):
    def setUp(self):
        """Prepare a request context and member records for checking permissions."""
        app = Flask(__name__)
        app.secret_key = "test-only"
        self.enterContext(app.test_request_context())
        g.user = {"id": 1}
        self.private = {"user_id": 2, "share_token": "current"}

    def test_ownership_depends_on_the_record_and_authorship(self):
        """Check résumé ownership and comment authorship against the current member."""
        permissions.require_owner(1)
        with self.assertRaises(Forbidden):
            permissions.require_owner(2)
        permissions.require_peer_feedback_owner(1, 2)
        for owner, author in [(1, 1), (2, 1), (2, 3)]:
            with self.subTest(owner=owner, author=author), self.assertRaises(Forbidden):
                permissions.require_peer_feedback_owner(owner, author)

    def test_visibility_follows_current_grant_but_never_transfers_ownership(self):
        """Allow a shared résumé to be viewed through its current grant while retaining owner-only operations."""
        self.assertTrue(permissions.can_view({"user_id": 2, "share_token": None}))
        with self.assertRaises(NotFound):
            permissions.require_viewer(self.private)
        permissions.grant_shared_view("current")
        permissions.require_viewer(self.private)
        with self.assertRaises(Forbidden):
            permissions.require_owner(self.private["user_id"])
        self.private["share_token"] = "replacement"
        self.assertFalse(permissions.can_view(self.private))
        g.user = {"id": 2}
        self.assertTrue(permissions.can_view(self.private))

    def test_service_grants_take_precedence_over_browser_grants(self):
        """Use the feedback service’s share tokens when both service and browser grants are present."""
        permissions.grant_shared_view("current")
        g.share_tokens = []
        self.assertFalse(permissions.can_view(self.private))
        g.share_tokens = ["current"]
        self.assertTrue(permissions.can_view(self.private))

    def test_reopening_refreshes_the_grant_without_growing_the_cookie(self):
        """Refresh an existing grant and keep the browser’s share-token list within its limit."""
        for i in range(permissions.KEPT_SHARE_TOKENS):
            permissions.grant_shared_view(str(i))
        permissions.grant_shared_view("0")
        permissions.grant_shared_view("new")
        tokens = session["share_tokens"]
        self.assertEqual(len(tokens), permissions.KEPT_SHARE_TOKENS)
        self.assertEqual(tokens[-2:], ["0", "new"])
        self.assertNotIn("1", tokens)
