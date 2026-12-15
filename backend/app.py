"""Create the web app and connect its small components."""

import os
import re
from datetime import datetime
from flask import Flask, abort, current_app, jsonify, render_template, request
from flask.sessions import SecureCookieSessionInterface
from flask_wtf.csrf import CSRFError, CSRFProtect

from backend.feedback_client import FeedbackUnavailable
from backend.demo import seed_demo

from backend import auth, comments, database, resume_limits, resumes, ratings, sqlite_storage
from backend.rich_text import render_content
from backend.uploads import upload_size_error


def csrf_error(error):
    """Ask the user to reload an expired or invalid form."""
    return render_template("error.html", message="Please reload the form and try again."), 400


UPLOAD_ENDPOINTS = ("resumes.create", "resumes.edit", "resumes.import_file", "resumes.preview")


def allow_uploads():
    """Give only the resume form the larger body limit; every other route keeps 256 KB.

    Registered before CSRFProtect, whose own hook reads the form before any view runs.
    """
    if request.endpoint in UPLOAD_ENDPOINTS:
        request.max_content_length = resume_limits.MAX_UPLOAD_BYTES + 256 * 1024  # Allow for the rest of the form.
        if request.content_length is not None and request.content_length > request.max_content_length:
            abort(413)


def bad_request(error):
    """Give malformed form submissions a way to recover."""
    return render_template("error.html", message="Check your entries and reload the form before trying again."), 400


def too_large(error):
    """Explain a request over the body limit instead of showing a bare 413."""
    if request.endpoint in UPLOAD_ENDPOINTS:
        message = upload_size_error()
    else:
        message = "That request is too large."
    return render_template("error.html", message=message), 413


def readable_date(value):
    """Format SQLite/ISO dates for readers while leaving unknown values intact."""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return value
    return f"{parsed.strftime('%b')} {parsed.day}, {parsed.year}"


def health():
    """Confirm the web server is responding; does not check a database."""
    return {"status": "ok"}


def version():
    """Identify the deployed code without needing a working database."""
    commit = current_app.config.get("APP_COMMIT_SHA") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        commit = "unknown"
    response = jsonify(commit=commit)
    response.headers["Cache-Control"] = "no-store"
    return response


def ready():
    """Tell the host whether storage is ready without revealing connection details."""
    if database.is_ready():
        return {"status": "ready"}
    return {"status": "unavailable"}, 503


def feedback_unavailable(error):
    """Show a retryable failure without leaking internal hosts or credentials."""
    return render_template("error.html", message="Resume feedback is temporarily unavailable. Please try again shortly."), 503


def create_app(config=None):
    """Make an app with optional settings, including the storage choice."""
    project_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    application = Flask(
        __name__,
        template_folder=os.path.join(project_path, "templates"),
        static_folder=os.path.join(project_path, "static"),
        instance_path=os.path.join(project_path, "instance"),
    )
    # Invalidate cookies issued before logins were bound to password changes.
    application.session_interface = SecureCookieSessionInterface()
    application.session_interface.salt = "resume-reviewer-login-v2"
    application.config["DATABASE"] = os.getenv(
        "DATABASE_PATH", os.path.join(application.instance_path, "resume_reviewer.sqlite")
    )
    application.config.update(
        DATABASE_URL=os.getenv("DATABASE_URL"),
        RECOVERY_CONTACT_EMAIL=os.getenv("RECOVERY_CONTACT_EMAIL", "").strip(),
        APP_COMMIT_SHA=os.getenv("VERCEL_GIT_COMMIT_SHA") or os.getenv("APP_COMMIT_SHA"),
        FEEDBACK_API_URL=os.getenv("FEEDBACK_API_URL"),
        FEEDBACK_API_KEY=os.getenv("FEEDBACK_API_KEY"),
        SECRET_KEY=os.getenv("SECRET_KEY"),
        STORAGE_BACKEND=sqlite_storage,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "true") != "false",
        MAX_CONTENT_LENGTH=256 * 1024,
        RICH_TEXT_ENABLED=False,
    )
    if config is not None:
        application.config.update(config)

    if not application.config["SECRET_KEY"]:
        raise RuntimeError("Set SECRET_KEY before starting the app.")

    application.add_template_filter(readable_date, "readable_date")
    application.add_template_filter(render_content, "resume_content")
    if os.getenv("VERCEL") and not application.config["DATABASE_URL"]:
        raise RuntimeError("Set DATABASE_URL to a persistent Postgres database on Vercel.")

    database.init_app(application)
    application.cli.add_command(seed_demo)
    application.before_request(allow_uploads)
    CSRFProtect(application)
    application.register_error_handler(CSRFError, csrf_error)
    application.register_error_handler(400, bad_request)
    application.register_error_handler(413, too_large)
    application.register_error_handler(FeedbackUnavailable, feedback_unavailable)
    application.cli.add_command(auth.issue_reset)
    application.register_blueprint(auth.bp)
    application.register_blueprint(resumes.bp)
    application.register_blueprint(comments.bp)
    application.register_blueprint(ratings.bp)
    application.add_url_rule("/health", view_func=health)
    application.add_url_rule("/ready", view_func=ready)
    application.add_url_rule("/version", view_func=version)
    return application
