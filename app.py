"""Expose one Flask app per host, with the web app as the default."""

import os
from urllib.parse import urlsplit

from backend.app import create_app
from backend.feedback_api import create_app as create_feedback_app


def hosted_app():
    """Use the same checkout in two projects with separate server settings."""
    service = os.getenv("RESUME_SERVICE", "web")
    endpoint = os.getenv("FEEDBACK_API_URL")
    if service == "feedback":
        if endpoint:
            raise RuntimeError("Only the web project should set FEEDBACK_API_URL.")
        if not os.getenv("DATABASE_URL"):
            raise RuntimeError("Set DATABASE_URL on the feedback project.")
        return create_feedback_app()
    if service != "web":
        raise RuntimeError("RESUME_SERVICE must be web or feedback.")
    if os.getenv("VERCEL") and endpoint:
        origin = urlsplit(endpoint)
        if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                or origin.path not in ("", "/") or origin.query or origin.fragment):
            raise RuntimeError("Use the HTTPS origin of the feedback project.")
    return create_app()


app = hosted_app()
