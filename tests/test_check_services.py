"""Check how the service smoke script handles reusable state files."""

from http.client import responses
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import check_services


READY = ['{"status": "ok"}', '{"status": "ready"}']


class ServiceStateTests(unittest.TestCase):
    def setUp(self):
        """Reserve a temporary directory and leave the state path unused for the first run."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / 'state.json'

    def run_check(self, mode):
        """Invoke the smoke script with the given mode and the test state path."""
        argv = ['check_services.py', mode, '--state', str(self.state)]
        with patch.object(sys, 'argv', argv):
            check_services.main()

    def test_failed_preflight_leaves_path_available_and_later_failure_keeps_state(self):
        """Confirm readiness failures leave the path free and later failures retain progress."""
        url = 'http://127.0.0.1:5001/ready'
        unavailable = HTTPError(url, 503, responses[503], {}, io.BytesIO())
        with patch.object(check_services.Browser, 'get', side_effect=[READY[0], unavailable]):
            with self.assertRaisesRegex(SystemExit, '/ready returned HTTP 503'):
                self.run_check('create')
        self.assertFalse(self.state.exists())

        with patch.object(check_services.Browser, 'get', side_effect=READY):
            with patch.object(check_services.Browser, 'post', return_value=('/register', '')):
                with self.assertRaisesRegex(SystemExit, "writer's registration"):
                    self.run_check('create')
        state = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertEqual(set(state), {'tag', 'password'})

    def test_create_keeps_an_existing_file(self):
        """Confirm a second create attempt preserves the existing file and skips registration."""
        old_content = b'previous run state'
        self.state.write_bytes(old_content)
        with patch.object(check_services.Browser, 'get', side_effect=READY):
            with patch.object(check_services.Browser, 'post') as post:
                with self.assertRaisesRegex(SystemExit, 'state file already exists'):
                    self.run_check('create')
        self.assertEqual(self.state.read_bytes(), old_content)
        post.assert_not_called()

    def test_verify_rejects_bad_state_before_requesting_services(self):
        """Reject missing or malformed state before any HTTP request."""
        with patch.object(check_services.Browser, 'get') as get:
            with self.assertRaisesRegex(SystemExit, 'state file is missing'):
                self.run_check('verify')
            for invalid in ('broken JSON', '[]', '{"tag": "fixture", "password": "test-only"}'):
                with self.subTest(invalid=invalid):
                    self.state.write_text(invalid, encoding='utf-8')
                    with self.assertRaisesRegex(SystemExit, 'state file is invalid or incomplete') as failure:
                        self.run_check('verify')
                    self.assertNotIn('test-only', str(failure.exception))
        get.assert_not_called()
