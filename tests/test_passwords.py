"""Exercise account recovery only against synthetic members and temporary storage."""

import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash, generate_password_hash

from app_fixtures import create_test_app
from backend import database, passwords, sqlite_storage


class PasswordTests(unittest.TestCase):
    def setUp(self):
        """Create two synthetic accounts in a disposable app and prepare password form values."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_test_app({
            "TESTING": True, "DATABASE": str(Path(folder.name) / "accounts.sqlite"),
            "DATABASE_URL": None, "FEEDBACK_API_URL": None, "SECRET_KEY": "test-only",
            "SESSION_COOKIE_SECURE": False, "RECOVERY_CONTACT_EMAIL": "",
        })
        self.addCleanup(self.app.extensions["database_engine"].dispose)
        self.email = "alex@example.com"
        self.current = "old-example-pass"
        self.new = "new-example-pass"
        with self.app.app_context():
            sqlite_storage.init_db()
            self.user = database.create_user(self.email, generate_password_hash(self.current), "Alex")
            self.peer = database.create_user("casey@example.com", generate_password_hash(self.current), "Casey")
        self.client = self.app.test_client()
        self.reset = "/login?reset=1"
        self.fields = {"email": self.email, "new_password": self.new, "confirmation": self.new}

    def post(self, client, path, **data):
        """Read the form’s CSRF token before submitting the password or login fields."""
        page = client.get(path)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
        return client.post(path, data={**data, "csrf_token": token})

    def login(self, client, password):
        """Sign in to the given client as the fixture account."""
        return self.post(client, "/login", email=self.email, password=password)

    def issue_code(self):
        """Confirm account verification at the CLI and return the resulting recovery code."""
        result = self.app.test_cli_runner().invoke(args=["issue-reset"], input=f"y\n{self.email}\n")
        self.assertEqual(result.exit_code, 0)
        return result.output.strip().splitlines()[-1]

    def test_change_checks_password_csrf_owner_and_previous_sessions(self):
        """Validate the change form, update only the signed-in account, and expire its previous sessions."""
        other = self.app.test_client()
        for client in (self.client, other):
            self.assertEqual(self.login(client, self.current).status_code, 303)
        self.assertNotIn("<details open>", self.client.get("/account").text)
        fields = dict(self.fields, action="change_password", current_password=self.current, user_id=self.peer["id"])
        self.assertEqual(self.client.post("/account", data=fields).status_code, 400)
        for invalid in ({"current_password": "incorrect"}, {"new_password": "short"},
                        {"confirmation": "different"}, {"new_password": "x" * 129}):
            result = self.post(self.client, "/account", **{**fields, **invalid})
            self.assertEqual(result.status_code, 400)
            self.assertIn("<details open>", result.text)
            self.assertNotIn(self.new, result.text)
        self.assertEqual(self.post(self.client, "/account", **fields).location, "/login")
        self.assertIn("Password updated. Log in with your new password.", self.client.get("/login").text)
        for client in (self.client, other):
            self.assertEqual(client.get("/account").status_code, 302)
        self.assertEqual(self.login(self.client, self.current).status_code, 400)
        self.assertEqual(self.login(self.client, self.new).status_code, 303)
        with self.app.app_context():
            self.assertEqual(database.get_user_by_id(self.peer["id"])["password_hash"], self.peer["password_hash"])

    def test_reset_page_shows_the_configured_recovery_contact(self):
        """Show the configured contact on the password recovery page."""
        self.assertIn('no public recovery contact', self.client.get(self.reset).text)
        with patch.dict(self.app.config, RECOVERY_CONTACT_EMAIL='help@example.com'):
            self.assertIn('href="mailto:help@example.com"', self.client.get(self.reset).text)

    def test_verified_operator_code_works_once_and_revokes_existing_session(self):
        """Accept the operator’s code once and revoke the account’s previous browser session."""
        self.assertIn("Forgot password?", self.client.get("/login").text)
        signed_in = self.app.test_client()
        self.assertEqual(self.login(signed_in, self.current).status_code, 303)
        code = self.issue_code()
        fields = dict(self.fields, code=code)
        self.assertEqual(self.client.post(self.reset, data=fields).status_code, 400)
        wrong_member = self.post(self.client, self.reset, **dict(fields, email=self.peer["email"]))
        self.assertEqual(wrong_member.status_code, 400)
        self.assertEqual(self.post(self.client, self.reset, **fields).location, "/login")
        self.assertEqual(signed_in.get("/account").status_code, 302)
        self.assertEqual(self.post(self.client, self.reset, **fields).status_code, 400)
        with self.app.app_context():
            self.assertFalse(database.replace_password(self.user["id"], self.user["password_hash"], "unused"))
            current = database.get_user_by_id(self.user["id"])
            self.assertTrue(check_password_hash(current["password_hash"], self.new))

    def test_expired_codes_fail_and_the_public_error_is_generic(self):
        """Reject expired codes and keep public recovery errors the same across addresses."""
        code = self.issue_code()
        with self.app.app_context():
            with patch("time.time", return_value=time.time() + passwords.RESET_SECONDS + 2):
                self.assertFalse(passwords.accepts_code(self.user, code))
        for address in (self.email, "other@example.com", "invalid"):
            result = self.post(self.client, self.reset, **dict(self.fields, email=address, code="invalid"))
            self.assertEqual(result.status_code, 400)
            self.assertIn("Check the email and recovery code", result.text)
            self.assertNotIn('value="' + address + '"', result.text)
            self.assertNotIn(self.new, result.text)
        self.assertEqual(self.login(self.client, self.current).status_code, 303)

    def test_operator_must_confirm_verification(self):
        """Require the operator to confirm account verification before issuing a recovery code."""
        result = self.app.test_cli_runner().invoke(args=["issue-reset"], input="n\n")
        self.assertNotEqual(result.exit_code, 0)
        self.assertNotIn("single-use code", result.output)
