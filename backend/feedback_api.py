"""Internal Flask service for resumes, comments and owner feedback ratings."""

import hmac
import logging
import os
import time

from flask import Flask, abort, g, jsonify, request, url_for
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

from backend import database, sqlite_storage
from backend.models import FIELDS
from backend.permissions import require_owner, require_peer_feedback_owner, require_viewer
from backend.resumes import MAX_PAGE, PAGE_SIZE, redact, submission_error, submitted_content
from backend.review_rules import (
    comment_error, is_valid_structured_review, peer_review_parts, requires_review_template, resume_lines,
    review_seconds, review_wait_error,
)


def json_fields(*names):
    """Accept just the documented string fields, without caller-supplied ownership."""
    data = request.get_json()
    if not isinstance(data, dict) or set(data) != set(names):
        abort(400)
    if any(not isinstance(data[name], str) for name in names):
        abort(400)
    return [data[name] for name in names]


def resume_fields():
    """Validate the text fields and distinguish an omitted audience from a public one."""
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    fields = data.copy()
    privacy = {}
    if "share_token" in fields:
        token = fields.pop("share_token")
        if token is not None and (not isinstance(token, str) or not 1 <= len(token) <= 64 or "," in token):
            abort(400)
        privacy["share_token"] = token
    content_format = fields.pop("content_format", "plain")
    if set(fields) != {"content", "target_field", "feedback_request"} or not all(isinstance(v, str) for v in fields.values()):
        abort(400)
    content, field, feedback = fields["content"], fields["target_field"], fields["feedback_request"]
    try:
        content, content_format = submitted_content(content, content_format)
    except ValueError:
        abort(400)
    if submission_error(content, field, feedback, content_format):
        abort(400)
    return content, field, redact(feedback), content_format, privacy


def existing_resume(resume_id):
    """Load a résumé and enforce the caller's access before returning it."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    return resume


def existing_comment(comment_id):
    """Return a live comment or raise HTTP 404 for a missing or deleted one."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None or comment["is_deleted"]:
        abort(404)
    return comment


def rating_owner(comment_id):
    """Recheck permissions here even when the web view already checked them."""
    comment = existing_comment(comment_id)
    resume = existing_resume(comment["resume_id"])
    require_peer_feedback_owner(resume["user_id"], comment["author_id"])


def binary_field(name):
    """Read an exact JSON payload containing one integer flag, either 0 or 1."""
    data = request.get_json()
    if not isinstance(data, dict) or set(data) != {name}:
        abort(400)
    if type(data[name]) is not int or data[name] not in (0, 1):
        abort(400)
    return data[name]


def create_app(config=None):
    """Run only the JSON API; there are no login routes or browser sessions here."""
    app = Flask(__name__, static_folder=None)
    app.config.update(RICH_TEXT_ENABLED=False, DATABASE_URL=os.getenv("DATABASE_URL"), DATABASE="instance/feedback.sqlite",
                      STORAGE_BACKEND=sqlite_storage, FEEDBACK_API_URL=None,
                      FEEDBACK_API_KEY=os.getenv("FEEDBACK_API_KEY"), MAX_CONTENT_LENGTH=256 * 1024)
    if config:
        app.config.update(config)
    if not app.config["FEEDBACK_API_KEY"]:
        raise RuntimeError("Set FEEDBACK_API_KEY before starting the feedback service.")
    database.init_app(app)
    app.logger.setLevel(logging.WARNING if app.testing else logging.INFO)

    @app.after_request
    def request_summary(response):
        """Log the API method, path, and response status without request contents."""
        # Never log authentication headers, request bodies or user records.
        if request.path.startswith("/api/"):
            route = request.url_rule.rule if request.url_rule else "<unmatched>"
            app.logger.info("%s %s -> %s", request.method, route, response.status_code)
        return response

    @app.before_request
    def authenticate_web_service():
        """Check the service key and load user and share context for API requests."""
        readiness_probe = request.endpoint == "ready"
        # Container health checks need no credentials. The web probe sends its key.
        if request.endpoint == "health" or (readiness_probe and "Authorization" not in request.headers):
            return
        expected = "Bearer " + app.config["FEEDBACK_API_KEY"]
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected.encode()):
            abort(401)
        if readiness_probe:
            return
        try:
            user_id = int(request.headers.get("X-User-ID", ""))
        except ValueError:
            abort(401)
        g.share_tokens = request.headers.get("X-Share-Tokens", "").split(",")
        g.user = database.get_user_by_id(user_id)
        if g.user is None:
            abort(401)

    @app.errorhandler(HTTPException)
    def http_error(error):
        """Return a JSON error while keeping the HTTP status and response headers."""
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.name}))
        response.mimetype = "application/json"
        if error.code == 401:
            response.headers["WWW-Authenticate"] = 'Bearer realm="feedback"'
        return response

    @app.errorhandler(SQLAlchemyError)
    def storage_error(error):
        """Report unavailable storage as HTTP 503 with a generic JSON error."""
        return {"error": "Storage unavailable"}, 503

    @app.get("/health")
    def health():
        """Report that the feedback process can serve requests."""
        return {"status": "ok", "service": "feedback"}

    @app.get("/ready")
    def ready():
        """Return HTTP 503 until the feedback database is ready."""
        ready = database.is_ready()
        return {"status": "ready" if ready else "unavailable"}, 200 if ready else 503

    @app.route("/api/resumes", methods=["GET", "POST"])
    def resumes():
        """List résumés with filtering and paging, or create one when the user can post."""
        if request.method == "POST":
            content, field, feedback, content_format, privacy = resume_fields()
            created = database.create_resume(g.user["id"], content, field, feedback,
                                             content_format=content_format, **privacy)
            if created is None:
                abort(403)
            return jsonify(created), 201, {"Location": url_for("resume", resume_id=created["id"])}
        try:
            limit = int(request.args.get("limit", PAGE_SIZE))
            offset = int(request.args.get("offset", 0))
        except ValueError:
            abort(400)
        field = request.args.get("field", "")
        mine = request.args.get("mine", "0")
        if not 1 <= limit <= PAGE_SIZE + 1 or not 0 <= offset < MAX_PAGE * PAGE_SIZE:
            abort(400)
        preferred = request.args.get("preferred", "0")
        if (field and field not in FIELDS) or mine not in ("0", "1") or preferred not in ("0", "1"):
            abort(400)
        fields = g.user["review_fields"] if preferred == "1" else ()
        return jsonify(database.list_resumes(
            g.user["id"] if mine == "1" else None, field, limit, offset, fields, viewer_id=g.user["id"]
        ))

    @app.route("/api/resumes/<int:resume_id>", methods=["GET", "PATCH", "DELETE"])
    def resume(resume_id):
        """Read a visible résumé or allow its owner to update or delete it."""
        record = existing_resume(resume_id)
        if request.method in ("GET", "HEAD"):
            return jsonify(record)
        require_owner(record["user_id"])
        if request.method == "DELETE":
            return {"changed": database.delete_resume(resume_id)}
        content, field, feedback, content_format, privacy = resume_fields()
        return {"changed": database.update_resume(resume_id, content, field, feedback, content_format=content_format, **privacy)}

    @app.post("/api/resumes/<int:resume_id>/share-link")
    def replace_share_link(resume_id):
        """Rotate the share link for a résumé owned by the requesting user."""
        record = existing_resume(resume_id)
        require_owner(record["user_id"])
        return {"changed": database.replace_share_link(resume_id, g.user["id"])}

    @app.post("/api/shared-resume")
    def shared_resume():
        """Find a résumé by the private token supplied in the JSON request."""
        token, = json_fields("token")
        record = database.get_resume_by_token(token) if 0 < len(token) <= 64 else None
        if record is None:
            abort(404)
        return jsonify(record)

    @app.route("/api/resumes/<int:resume_id>/comments", methods=["GET", "POST"])
    def comments(resume_id):
        """List the discussion or post feedback after checking its target and review rules."""
        resume = existing_resume(resume_id)
        if request.method in ("GET", "HEAD"):
            return jsonify(database.list_comments(resume_id))
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        parent_id = data.pop("parent_id", None)
        revision_id = data.pop("revision_id", None)
        if parent_id is not None:
            if type(parent_id) is not int:
                abort(400)
            parent = database.get_comment_by_id(parent_id)
            if (parent is None or parent["resume_id"] != resume_id
                    or parent["is_deleted"] or parent["parent_id"] is not None):
                abort(400)
            revision_id = parent["revision_id"]
        reviewed = resume
        if revision_id is not None:
            if type(revision_id) is not int:
                abort(400)
            reviewed = database.get_revision(resume_id, revision_id)
            if reviewed is None:
                abort(400)
        number, quote = None, None
        if set(data) == {"content", "line_number", "line_text"}:
            content, number, quote = data["content"], data["line_number"], data["line_text"]
            lines = resume_lines(reviewed)
            if type(number) is not int or not 1 <= number <= len(lines) or quote != lines[number - 1]:
                abort(400)
        elif set(data) == {"content"}:
            content = data["content"]
        else:
            abort(400)
        if not isinstance(content, str) or comment_error(content):
            abort(400)
        started_at = spent = None
        if requires_review_template(resume, g.user["id"], parent_id):
            if number is None or not is_valid_structured_review(content):
                abort(400)
            started_at = database.get_review_start(resume_id, g.user["id"])
            spent = review_seconds(started_at, int(time.time()))
            if review_wait_error(spent):
                return {"error": "Bad Request", "code": database.REVIEW_TIMER_NOT_READY}, 400
        comment = database.create_comment(
            resume_id, g.user["id"], content, spent, number, quote,
            revision_id=revision_id, parent_id=parent_id, review_started_at=started_at,
        )
        if comment is None:
            existing_resume(resume_id)  # A concurrent deletion takes precedence over a timer conflict.
            abort(409)
        return jsonify(comment), 201, {"Location": url_for("comment", comment_id=comment["id"])}

    @app.route("/api/comments/<int:comment_id>", methods=["GET", "PATCH", "DELETE"])
    def comment(comment_id):
        """Read an accessible comment or let its author update or delete it."""
        record = existing_comment(comment_id)
        if request.method in ("GET", "HEAD"):
            if record["author_id"] != g.user["id"]:
                existing_resume(record["resume_id"])
            return jsonify(record)
        require_owner(record["author_id"])
        if request.method == "DELETE":
            return {"changed": database.delete_comment(comment_id)}
        resume = existing_resume(record["resume_id"])
        content, = json_fields("content")
        if comment_error(content):
            abort(400)
        if peer_review_parts(resume, record) is not None and not is_valid_structured_review(content):
            abort(400)
        return {"changed": database.update_comment(comment_id, content)}

    @app.route("/api/comments/<int:comment_id>/rating", methods=["PUT", "DELETE"])
    def rating(comment_id):
        """Let the résumé owner set or remove a helpfulness rating on peer feedback."""
        rating_owner(comment_id)
        if request.method == "DELETE":
            database.delete_rating(comment_id, g.user["id"])
        else:
            database.save_rating(comment_id, g.user["id"], binary_field("helpful"))
        return {"changed": True}

    @app.put("/api/comments/<int:comment_id>/specificity")
    def specificity(comment_id):
        """Let the résumé owner record whether peer feedback was specific."""
        rating_owner(comment_id)
        return {"changed": database.save_specificity(comment_id, g.user["id"], binary_field("specific"))}

    @app.put("/api/comments/<int:comment_id>/applied")
    def applied(comment_id):
        """Let the résumé owner mark whether they used a peer's suggestion."""
        rating_owner(comment_id)
        return {"changed": database.mark_applied(comment_id, binary_field("applied"))}

    @app.put("/api/comments/<int:comment_id>/exaggeration")
    def exaggeration(comment_id):
        """Let the résumé owner flag peer feedback as exaggerated."""
        rating_owner(comment_id)
        return {"changed": database.flag_exaggeration(comment_id, binary_field("flagged"))}

    @app.get("/api/resumes/<int:resume_id>/ratings")
    def ratings(resume_id):
        """Return the ratings for a résumé the caller can view."""
        existing_resume(resume_id)
        return jsonify(database.list_ratings(resume_id))

    @app.get("/api/reviewers/<int:user_id>")
    def reviewer(user_id):
        """Return the reviewer's reputation or HTTP 404 if the account is missing."""
        if database.get_user_by_id(user_id) is None:
            abort(404)
        return jsonify(database.get_reputation(user_id))

    return app
