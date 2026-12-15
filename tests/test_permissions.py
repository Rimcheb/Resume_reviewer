"""Exercise the same record policies used by the web app and feedback API."""

import unittest

from flask import Flask, g, session
from werkzeug.exceptions import Forbidden, NotFound

from backend import permissions


class PermissionTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        self.enterContext(app.test_request_context())
        g.user = {"id": 1}
        self.private = {"user_id": 2, "share_token": "current"}

    def test_ownership_depends_on_the_record_and_authorship(self):
        permissions.require_owner(1)
        with self.assertRaises(Forbidden):
            permissions.require_owner(2)
        permissions.require_peer_feedback_owner(1, 2)
        for owner, author in [(1, 1), (2, 1), (2, 3)]:
            with self.subTest(owner=owner, author=author), self.assertRaises(Forbidden):
                permissions.require_peer_feedback_owner(owner, author)

    def test_visibility_follows_current_grant_but_never_transfers_ownership(self):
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
        permissions.grant_shared_view("current")
        g.share_tokens = []
        self.assertFalse(permissions.can_view(self.private))
        g.share_tokens = ["current"]
        self.assertTrue(permissions.can_view(self.private))

    def test_reopening_refreshes_the_grant_without_growing_the_cookie(self):
        for i in range(permissions.KEPT_SHARE_TOKENS):
            permissions.grant_shared_view(str(i))
        permissions.grant_shared_view("0")
        permissions.grant_shared_view("new")
        tokens = session["share_tokens"]
        self.assertEqual(len(tokens), permissions.KEPT_SHARE_TOKENS)
        self.assertEqual(tokens[-2:], ["0", "new"])
        self.assertNotIn("1", tokens)
