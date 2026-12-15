"""Use disposable app settings even when the shell is configured for deployment."""

import os
from unittest.mock import patch

from backend.app import create_app as create_web_app


def create_test_app(config):
    """Default to SQLite and in-process feedback while keeping explicit test overrides."""
    settings = {"DATABASE_URL": None, "FEEDBACK_API_URL": None, "FEEDBACK_API_KEY": None, **config}
    with patch.dict(os.environ, {"VERCEL": ""}):
        return create_web_app(settings)
