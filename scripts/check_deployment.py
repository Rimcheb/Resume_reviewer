"""Check public demo availability without creating accounts or changing data."""

import argparse
import json
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen


def check_deployment(base_url, expected_commit=None):
    """Verify the public entry point, web server, and database readiness."""
    if expected_commit is not None and not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("Expected commit must be a full 40-character Git SHA")
    for path, expected in [("/", None), ("/health", "ok"), ("/ready", "ready")]:
        with urlopen(base_url.rstrip("/") + path, timeout=30) as response:
            body = response.read()
            if expected is None:
                if urlsplit(response.url).path != "/login" or b"Resume Reviewer" not in body:
                    raise ValueError("The public entry point did not open the app login page")
            elif json.loads(body).get("status") != expected:
                raise ValueError(f"{path} did not report {expected}")
        print(f"PASS {path}")
    if expected_commit is not None:
        with urlopen(base_url.rstrip("/") + "/version", timeout=30) as response:
            deployed = json.loads(response.read()).get("commit")
        if deployed != expected_commit:
            raise ValueError("Deployed version does not match the expected commit (or is unknown)")
        print(f"PASS /version {expected_commit}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Public HTTPS address of the deployed app")
    parser.add_argument("--expected-commit", help="Full Git SHA expected on the public site")
    args = parser.parse_args()
    if urlsplit(args.url).scheme != "https":
        parser.error("Provide an HTTPS address")
    try:
        check_deployment(args.url, args.expected_commit)
    except (URLError, OSError, ValueError) as error:
        parser.exit(1, f"Deployment check failed: {error}\n")
