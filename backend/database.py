"""Forward storage operations through the selected backend."""
from flask import current_app


REVIEW_TIMER_NOT_READY = "review_timer_not_ready"


class CommentRejected(Exception):
    """The feedback service rejected the submitted comment fields."""


def init_app(app):
    """Initialize the chosen backend once and keep it on this app."""
    backend = app.config["STORAGE_BACKEND"]
    backend.init_app(app)
    app.extensions["storage"] = backend
    app.extensions["feedback"] = backend
    if app.config.get("FEEDBACK_API_URL"):
        from backend.feedback_client import FeedbackClient
        app.extensions["feedback"] = FeedbackClient(app.config["FEEDBACK_API_URL"], app.config.get("FEEDBACK_API_KEY"))


def get_user_by_email(email):
    """Find a user by their already-normalized email, or return None."""
    return current_app.extensions["storage"].get_user_by_email(email)


def valid_record_id(value):
    """Record IDs are positive integers that fit in a signed 64-bit column."""
    return type(value) is int and 1 <= value <= 2**63 - 1


def get_user_by_id(user_id):
    """Find a user by their integer ID, or return None."""
    if not valid_record_id(user_id):
        return None
    return current_app.extensions["storage"].get_user_by_id(user_id)


def create_user(email, password_hash, display_name="", *, review_fields=()):
    """Save a normalized email, password hash, display name and review fields, or None if duplicate."""
    return current_app.extensions["storage"].create_user(email, password_hash, display_name,
                                                         review_fields=review_fields)


def update_review_fields(user_id, review_fields):
    """Replace the fields this member can review (values already checked against FIELDS)."""
    return current_app.extensions["storage"].update_review_fields(user_id, review_fields)


def create_resume(user_id, content, target_field, feedback_request, share_token=None, *, content_format="plain"):
    """Save a resume, or return None when the requested posting allowance is used up."""
    return current_app.extensions["feedback"].create_resume(
        user_id, content, target_field, feedback_request, share_token, content_format=content_format
    )


def get_resume_by_token(share_token):
    """Return the private resume with this share token, or None."""
    return current_app.extensions["feedback"].get_resume_by_token(share_token)


def get_resume_by_id(resume_id):
    """Return a resume record, or None when it does not exist."""
    if not valid_record_id(resume_id):
        return None
    return current_app.extensions["feedback"].get_resume_by_id(resume_id)


def list_resumes(user_id=None, target_field="", limit=10, offset=0, preferred_fields=(), viewer_id=None):
    """Newest first, preferred fields first; the feed hides resumes others claimed from viewer_id."""
    return current_app.extensions["feedback"].list_resumes(
        user_id, target_field, limit, offset, preferred_fields, viewer_id
    )


def create_comment(resume_id, author_id, content, review_seconds=None, line_number=None, line_text=None, *,
                   revision_id=None, parent_id=None, review_started_at=None):
    """Save the comment, or return None if the checked review timer ended."""
    return current_app.extensions["feedback"].create_comment(
        resume_id, author_id, content, review_seconds, line_number, line_text,
        revision_id=revision_id, parent_id=parent_id, review_started_at=review_started_at,
    )


def list_comments(resume_id):
    """Return one resume's comments oldest first, breaking timestamp ties by ID."""
    return current_app.extensions["feedback"].list_comments(resume_id)


def get_comment_by_id(comment_id):
    """Return a plain comment record, or None if it does not exist."""
    if not valid_record_id(comment_id):
        return None
    return current_app.extensions["feedback"].get_comment_by_id(comment_id)


def replace_share_link(resume_id, owner_id):
    """Replace the link only while the owner's résumé is private."""
    return current_app.extensions["feedback"].replace_share_link(resume_id, owner_id)


def update_resume(resume_id, content, target_field, feedback_request, share_token=..., *, content_format="plain"):
    """Update validated fields after an ownership check.

    share_token is left as it is unless given: a token makes the resume private, None public.
    """
    return current_app.extensions["feedback"].update_resume(
        resume_id, content, target_field, feedback_request, share_token, content_format=content_format
    )


def start_review(resume_id, reviewer_id, now):
    """Record when this reviewer first opened the resume (Unix seconds) and return it."""
    return current_app.extensions["storage"].start_review(resume_id, reviewer_id, now)


def get_review_start(resume_id, reviewer_id):
    """Return when this reviewer opened the resume, or None."""
    return current_app.extensions["storage"].get_review_start(resume_id, reviewer_id)


def delete_resume(resume_id):
    """Delete the authorized resume and its comments atomically; False if missing."""
    return current_app.extensions["feedback"].delete_resume(resume_id)


def update_comment(comment_id, content):
    """Update validated text after an authorship check; return False if missing."""
    return current_app.extensions["feedback"].update_comment(comment_id, content)


def flag_exaggeration(comment_id, flagged):
    """Set (1) or clear (0) the owner's exaggeration flag after permission checks."""
    return current_app.extensions["feedback"].flag_exaggeration(comment_id, flagged)


def delete_comment(comment_id):
    """After an authorship check, delete a comment; return False if missing."""
    return current_app.extensions["feedback"].delete_comment(comment_id)


def save_rating(comment_id, rater_id, helpful):
    """Save 0 or 1 after permission checks; replace this owner's previous rating."""
    return current_app.extensions["feedback"].save_rating(comment_id, rater_id, helpful)


def save_specificity(comment_id, rater_id, specific):
    """Save 1 (specific) or 0 (vague) on this owner's existing rating; False if unrated."""
    return current_app.extensions["feedback"].save_specificity(comment_id, rater_id, specific)


def delete_rating(comment_id, rater_id):
    """Remove this owner's rating after permission checks; absence is harmless."""
    return current_app.extensions["feedback"].delete_rating(comment_id, rater_id)


def mark_applied(comment_id, applied):
    """Set (1) or clear (0) the owner's 'I used this' mark after permission checks."""
    return current_app.extensions["feedback"].mark_applied(comment_id, applied)


def list_ratings(resume_id):
    """Map comment ID to {"helpful": 0 or 1, "specific": 0, 1 or None} for eligible ratings."""
    return current_app.extensions["feedback"].list_ratings(resume_id)


def get_reputation(user_id):
    """Return helpful and specific counts and percentages (None if unrated) and applied count."""
    return current_app.extensions["feedback"].get_reputation(user_id)


def get_open_claim(resume_id):
    """Return the resume's open review claim, or None."""
    return current_app.extensions["storage"].get_open_claim(resume_id)


class ClaimUnavailable(Exception):
    """The reviewer can retry when storage is available."""


class ReviewerAlreadyHasClaim(Exception):
    """The reviewer must finish their active claim or wait for it to expire."""


def claim_review(resume_id, reviewer_id, hours):
    """Open a review claim due in `hours`; None if the resume is already claimed."""
    return current_app.extensions["storage"].claim_review(resume_id, reviewer_id, hours)


def get_reliability(user_id):
    """Return done, expired, total and on-time percentage (None if no finished claims)."""
    return current_app.extensions["storage"].get_reliability(user_id)


def review_balance(user_id):
    """Return {"given": resumes reviewed for others, "posted": resumes submitted}."""
    return current_app.extensions["storage"].review_balance(user_id)


def is_ready():
    """Return whether the selected storage is available and has the current schema."""
    storage = current_app.extensions["storage"]
    feedback = current_app.extensions["feedback"]
    return storage.is_ready() and (feedback is storage or feedback.is_ready())


def update_display_name(user_id, display_name):
    """Update the authenticated account’s public name."""
    return current_app.extensions["storage"].update_display_name(user_id, display_name)


def update_profile(user_id, display_name, bio, review_fields):
    """Save all validated reviewer profile settings in one transaction."""
    return current_app.extensions["storage"].update_profile(user_id, display_name, bio, review_fields)


def get_current_revision(resume_id):
    """Return the most recent snapshot after checking résumé access."""
    return current_app.extensions["storage"].get_current_revision(resume_id)


def get_revision(resume_id, revision_id):
    """Return a historical snapshot scoped to the specified résumé."""
    if not valid_record_id(resume_id) or not valid_record_id(revision_id):
        return None
    return current_app.extensions["storage"].get_revision(resume_id, revision_id)


def update_expertise_bio(user_id, bio):
    """Save a validated plain-text bio for the authenticated member."""
    return current_app.extensions["storage"].update_expertise_bio(user_id, bio)


def replace_password(user_id, expected_hash, new_hash):
    """Save a new hash only if the password has not changed since verification."""
    return current_app.extensions["storage"].replace_password(user_id, expected_hash, new_hash)
