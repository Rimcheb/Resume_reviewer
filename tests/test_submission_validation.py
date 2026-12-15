import unittest

from backend.resumes import submission_error


class SubmissionValidationTests(unittest.TestCase):
    def test_valid_resume_returns_no_error(self):
        """Accept a valid résumé and return no validation message."""
        result = submission_error(
            "I built a website using Python.", "Software engineering", "Check clarity"
        )
        self.assertIsNone(result)

    def test_empty_resume_returns_error(self):
        """Reject résumé text containing no usable content."""
        result = submission_error("", "Software engineering", "Check clarity")
        self.assertEqual(result, "Enter resume text with 1 to 20,000 characters.")


if __name__ == "__main__":
    unittest.main()
