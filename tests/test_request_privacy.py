"""Check authentication, bound text and application logs with fictional input."""

import logging
import re
import tempfile
import unittest
from pathlib import Path

from werkzeug.security import check_password_hash

from backend import app, database, feedback_api, sqlite_storage


class RequestPrivacyTests(unittest.TestCase):
    def setUp(self):
        """Create isolated web and feedback apps for checking private inputs and service logs."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = {
            "TESTING": True, "SECRET_KEY": "local-session-secret",
            "FEEDBACK_API_KEY": "local-service-secret", "DATABASE_URL": None,
            "FEEDBACK_API_URL": None, "DATABASE": str(Path(directory.name) / "private.sqlite"),
        }
        self.web = app.create_app(self.settings)
        self.addCleanup(self.web.extensions["database_engine"].dispose)
        with self.web.app_context():
            sqlite_storage.init_db()

    def test_salted_passwords_and_private_form_input(self):
        """Check salted hashes, secure session cookies, and responses that omit submitted passwords."""
        password = "fictional-account-password"
        users = []
        with self.assertNoLogs(self.web.logger, level=logging.INFO):
            for name in ("Jordan", "Casey"):
                email = name.lower() + "@example.com"
                client = self.web.test_client()
                page = client.get("/register", base_url="https://localhost")
                token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
                response = client.post("/register", base_url="https://localhost",
                                       headers={"Referer": "https://localhost/register"},
                                       data={"email": email, "password": password,
                                             "display_name": name, "csrf_token": token})
                self.assertEqual(response.status_code, 303)
                self.assertNotIn(password, response.text)
                self.assertIn("Secure", response.headers["Set-Cookie"])
                self.assertIn("HttpOnly", response.headers["Set-Cookie"])
                with self.web.app_context():
                    users.append(database.get_user_by_email(email))
        for user in users:
            self.assertTrue(check_password_hash(user["password_hash"], password))
        self.assertNotEqual(users[0]["password_hash"], users[1]["password_hash"])

    def test_quotes_and_markup_are_data(self):
        """Store quoted résumé text as data and render its markup as escaped text."""
        text = "O'Brien's <em>sample</em> project with 'quoted' labels"
        with self.web.app_context():
            user = database.create_user("jordan@example.com", "unused")
            resume = database.create_resume(user["id"], text, "Finance", "")
            self.assertEqual(database.get_resume_by_id(resume["id"])["content"], text)
        client = self.web.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user["id"]
        page = client.get(f'/resumes/{resume["id"]}')
        self.assertEqual(page.status_code, 200)
        self.assertIn("&lt;em&gt;sample&lt;/em&gt;", page.text)
        self.assertNotIn("<em>sample</em>", page.text)

    def test_service_logs_route_templates_without_request_values(self):
        """Log the route template and status while keeping credentials and request values out of the logs."""
        with self.web.app_context():
            user = database.create_user("casey@example.com", "unused")
        service = feedback_api.create_app(self.settings)
        self.addCleanup(service.extensions["database_engine"].dispose)
        client = service.test_client()
        headers = {"Authorization": "Bearer local-service-secret", "X-User-ID": str(user["id"])}
        with self.assertLogs(service.logger, level=logging.INFO) as captured:
            result = client.post("/api/resumes?note=private-query", headers=headers, json={
                "content": "private-resume-body", "target_field": "Finance", "feedback_request": "",
            })
            self.assertEqual(result.status_code, 201)
            self.assertEqual(client.get(result.headers["Location"], headers=headers).status_code, 200)
            self.assertEqual(client.get("/api/private-unknown-path", headers=headers).status_code, 404)
        output = "\n".join(captured.output)
        self.assertIn("POST /api/resumes -> 201", output)
        self.assertIn("GET /api/resumes/<int:resume_id> -> 200", output)
        self.assertIn("GET <unmatched> -> 404", output)
        for value in ("local-service-secret", "private-query", "private-resume-body", "private-unknown-path"):
            self.assertNotIn(value, output)
