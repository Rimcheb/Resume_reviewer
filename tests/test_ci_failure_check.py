"""Temporary failure used to verify CI rejects a failing test; remove after the run."""

import unittest


class CIFailureCheck(unittest.TestCase):
    def test_ci_reports_a_failing_test(self):
        self.fail('Intentional CI validation failure for issue #29.')
