"""Call the internal feedback service while keeping the existing web views."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import abort, g, session
from werkzeug.exceptions import BadRequest, Forbidden

from backend.database import REVIEW_TIMER_NOT_READY, CommentRejected


class FeedbackUnavailable(Exception):
    """The web app could not complete a request to its feedback service."""


def _review_timer_rejected(error):
    """Recognize the feedback API's timer-specific validation error."""
    try:
        payload = json.load(error)
    except (OSError, ValueError):
        return False
    return isinstance(payload, dict) and payload.get("code") == REVIEW_TIMER_NOT_READY


class FeedbackClient:
    """Small JSON client; identity always comes from the authenticated web session."""

    def __init__(self, url, key):
        """Set the service URL and require its shared authentication key."""
        if not key:
            raise RuntimeError("Set FEEDBACK_API_KEY when FEEDBACK_API_URL is configured.")
        self.url = url.rstrip("/")
        self.key = key

    def request(self, method, path, data=None, missing_ok=False, health=False, *, timer_conflict_ok=False):
        """Send JSON with the service key and include user context for ordinary API calls."""
        headers = {"Accept": "application/json", "Authorization": "Bearer " + self.key}
        if not health:
            user = getattr(g, "user", None)
            if user is None:
                abort(401)
            headers["X-User-ID"] = str(user["id"])
            tokens = session.get("share_tokens", ())
            if tokens:
                headers["X-Share-Tokens"] = ",".join(tokens)
        body = None if data is None else json.dumps(data).encode("utf-8")
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(self.url + path, body, headers, method=method), timeout=5) as response:
                return json.load(response)
        except HTTPError as error:
            status = error.code
            with error:
                if timer_conflict_ok and (status == 409 or (status == 400 and _review_timer_rejected(error))):
                    return None
            if status == 404 and missing_ok:
                return None
            if not health and status in (400, 403, 404, 409):
                abort(status)
            raise FeedbackUnavailable() from None
        except (URLError, OSError, ValueError):
            raise FeedbackUnavailable() from None

    def is_ready(self):
        """Return True when the service readiness probe accepts its key and reports ready."""
        try:
            response = self.request("GET", "/ready", health=True)
        except FeedbackUnavailable:
            return False
        return isinstance(response, dict) and response.get("status") == "ready"

    def create_resume(self, user_id, content, target_field, feedback_request, share_token=None, *, content_format="plain"):
        """Return the saved résumé, or None if the service refuses the post."""
        # The service applies its own posting allowance.
        try:
            return self.request("POST", "/api/resumes", dict(
                content=content, target_field=target_field, feedback_request=feedback_request, share_token=share_token,
                content_format=content_format))
        except Forbidden:
            return None

    def get_resume_by_token(self, token):
        """Look up a shared résumé by token and return None if it is missing."""
        return self.request("POST", "/api/shared-resume", {"token": token}, missing_ok=True)

    def get_resume_by_id(self, resume_id):
        """Fetch a résumé by ID and return None when the service responds with HTTP 404."""
        return self.request("GET", f"/api/resumes/{resume_id}", missing_ok=True)

    def list_resumes(self, user_id=None, target_field="", limit=10, offset=0, preferred_fields=(), viewer_id=None):
        """Fetch a page as the session member authenticated by the feedback service."""
        query = urlencode(dict(mine="1" if user_id is not None else "0",
                               field=target_field, limit=limit, offset=offset, preferred=int(bool(preferred_fields))))
        return self.request("GET", "/api/resumes?" + query)

    def replace_share_link(self, resume_id, owner_id):
        """Rotate a résumé's share link as the current user and report whether it changed."""
        # The service obtains the owner ID from the authenticated request.
        return self.request("POST", f"/api/resumes/{resume_id}/share-link")["changed"]

    def update_resume(self, resume_id, content, target_field, feedback_request, share_token=..., *, content_format="plain"):
        """Send a résumé update and omit its share token when retaining current visibility."""
        fields = dict(content=content, target_field=target_field, feedback_request=feedback_request,
                      content_format=content_format)
        if share_token is not ...:
            fields["share_token"] = share_token
        return self.request("PATCH", f"/api/resumes/{resume_id}", fields)["changed"]

    def delete_resume(self, resume_id):
        """Ask the service to delete a résumé and report whether it changed."""
        return self.request("DELETE", f"/api/resumes/{resume_id}")["changed"]

    def create_comment(self, resume_id, author_id, content, review_seconds=None, line_number=None, line_text=None, *,
                       revision_id=None, parent_id=None, review_started_at=None):
        """Post feedback with its optional location and reply context."""
        # The service reads its own review timer when it saves the comment.
        fields = {"content": content}
        if parent_id is not None:
            fields["parent_id"] = parent_id
        if revision_id is not None:
            fields["revision_id"] = revision_id
        if line_number is not None:
            fields.update(line_number=line_number, line_text=line_text)
        try:
            return self.request("POST", f"/api/resumes/{resume_id}/comments", fields, timer_conflict_ok=True)
        except BadRequest:
            raise CommentRejected() from None

    def list_comments(self, resume_id):
        """Fetch the discussion attached to a résumé."""
        return self.request("GET", f"/api/resumes/{resume_id}/comments")

    def get_comment_by_id(self, comment_id):
        """Fetch a comment by ID and return None when it is missing."""
        return self.request("GET", f"/api/comments/{comment_id}", missing_ok=True)

    def update_comment(self, comment_id, content):
        """Save new text for a comment and report whether the service changed it."""
        return self.request("PATCH", f"/api/comments/{comment_id}", {"content": content})["changed"]

    def delete_comment(self, comment_id):
        """Ask the service to delete a comment and report whether it changed."""
        return self.request("DELETE", f"/api/comments/{comment_id}")["changed"]

    def flag_exaggeration(self, comment_id, flagged):
        """Set the exaggeration flag on a comment and return the service's change result."""
        return self.request("PUT", f"/api/comments/{comment_id}/exaggeration", {"flagged": flagged})["changed"]

    def save_rating(self, comment_id, rater_id, helpful):
        """Save a helpfulness choice for peer feedback as the signed-in user."""
        self.request("PUT", f"/api/comments/{comment_id}/rating", {"helpful": helpful})

    def save_specificity(self, comment_id, rater_id, specific):
        """Save a specificity choice and report whether the service changed it."""
        return self.request("PUT", f"/api/comments/{comment_id}/specificity", {"specific": specific})["changed"]

    def mark_applied(self, comment_id, applied):
        """Mark a suggestion as applied or unapplied and report whether it changed."""
        return self.request("PUT", f"/api/comments/{comment_id}/applied", {"applied": applied})["changed"]

    def delete_rating(self, comment_id, rater_id):
        """Remove the signed-in user's helpfulness rating for a comment."""
        self.request("DELETE", f"/api/comments/{comment_id}/rating")

    def list_ratings(self, resume_id):
        """Fetch a résumé's ratings and convert the JSON keys to integer comment IDs."""
        ratings = self.request("GET", f"/api/resumes/{resume_id}/ratings")
        return {int(comment_id): helpful for comment_id, helpful in ratings.items()}

    def get_reputation(self, user_id):
        """Fetch the aggregate reputation details for a reviewer."""
        return self.request("GET", f"/api/reviewers/{user_id}")
