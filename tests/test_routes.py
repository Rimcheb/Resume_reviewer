"""Keep the route reference aligned with the web and feedback apps."""

import tempfile
import unittest
from pathlib import Path

from backend import app, feedback_api


class RouteReferenceTests(unittest.TestCase):
    def test_documented_methods_match_registered_routes(self):
        """Compare the documented methods and paths with the registered web and feedback routes."""
        reference = Path(__file__).resolve().parents[1] / "docs" / "ROUTES.md"
        # Optional features can ship their own table with the route in the same PR.
        references = [reference, *sorted(reference.parent.glob("ROUTES_*.md"))]
        documented = []
        tables = "\n".join(path.read_text(encoding="utf-8") for path in references)
        for line in tables.splitlines():
            if line.startswith(("| Web |", "| API |")):
                service, methods, path, purpose, allowed, denied = [
                    cell.strip() for cell in line.strip("|").split("|")
                ]
                self.assertTrue(purpose and allowed and denied, line)
                for method in methods.split():
                    documented.append((service, method, path.strip("`")))

        registered = []
        with tempfile.TemporaryDirectory() as folder:
            config = {
                "TESTING": True, "SECRET_KEY": "local-test", "FEEDBACK_API_KEY": "local-test",
                "DATABASE": str(Path(folder) / "routes.sqlite"),
                "DATABASE_URL": None, "FEEDBACK_API_URL": None,
            }
            for service, module in [("Web", app), ("API", feedback_api)]:
                application = module.create_app(config)
                try:
                    for rule in application.url_map.iter_rules():
                        for method in rule.methods - {"HEAD", "OPTIONS"}:
                            registered.append((service, method, rule.rule))
                finally:
                    application.extensions["database_engine"].dispose()
        self.assertCountEqual(documented, registered)
