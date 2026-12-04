"""Forward storage operations through the selected backend."""
from flask import current_app


def init_app(app):
    """Initialize the chosen backend once and keep it on this app."""
    backend = app.config["STORAGE_BACKEND"]
    backend.init_app(app)
    app.extensions["storage"] = backend


def get_user_by_email(email):
    """Find a user by their already-normalized email, or return None."""
    return current_app.extensions["storage"].get_user_by_email(email)


def get_user_by_id(user_id):
    """Find a user by their integer ID, or return None."""
    return current_app.extensions["storage"].get_user_by_id(user_id)


def create_user(email, password_hash, display_name=""):
    """Save a normalized email and password hash, or return None if duplicate."""
    return current_app.extensions["storage"].create_user(email, password_hash, display_name)


def create_resume(user_id, content, target_field, feedback_request):
    """Save validated submission fields and return a plain resume record."""
    return current_app.extensions["storage"].create_resume(
        user_id, content, target_field, feedback_request
    )


def get_resume_by_id(resume_id):
    """Return a resume record, or None when it does not exist."""
    return current_app.extensions["storage"].get_resume_by_id(resume_id)


def list_resumes(user_id=None, target_field="", limit=10, offset=0, viewer_id=None):
    """Return newest first; match field substrings; hide resumes others claimed from viewer_id."""
    return current_app.extensions["storage"].list_resumes(
        user_id, target_field, limit, offset, viewer_id
    )


def create_comment(resume_id, author_id, content):
    """Save validated comment text and return a plain comment record."""
    return current_app.extensions["storage"].create_comment(resume_id, author_id, content)


def list_comments(resume_id):
    """Return one resume's comments oldest first, breaking timestamp ties by ID."""
    return current_app.extensions["storage"].list_comments(resume_id)


def get_comment_by_id(comment_id):
    """Return a plain comment record, or None if it does not exist."""
    return current_app.extensions["storage"].get_comment_by_id(comment_id)


def update_resume(resume_id, content, target_field, feedback_request):
    """Update validated fields after an ownership check; return False if missing."""
    return current_app.extensions["storage"].update_resume(resume_id, content, target_field, feedback_request)


def delete_resume(resume_id):
    """Delete the authorized resume and its comments atomically; False if missing."""
    return current_app.extensions["storage"].delete_resume(resume_id)


def update_comment(comment_id, content):
    """Update validated text after an authorship check; return False if missing."""
    return current_app.extensions["storage"].update_comment(comment_id, content)


def flag_exaggeration(comment_id, flagged):
    """Set (1) or clear (0) the owner's exaggeration flag after permission checks."""
    return current_app.extensions["storage"].flag_exaggeration(comment_id, flagged)


def delete_comment(comment_id):
    """After an authorship check, delete a comment; return False if missing."""
    return current_app.extensions["storage"].delete_comment(comment_id)


def save_rating(comment_id, rater_id, helpful):
    """Save 0 or 1 after permission checks; replace this owner's previous rating."""
    return current_app.extensions["storage"].save_rating(comment_id, rater_id, helpful)


def save_specificity(comment_id, rater_id, specific):
    """Save 1 (specific) or 0 (vague) on this owner's existing rating; False if unrated."""
    return current_app.extensions["storage"].save_specificity(comment_id, rater_id, specific)


def delete_rating(comment_id, rater_id):
    """Remove this owner's rating after permission checks; absence is harmless."""
    return current_app.extensions["storage"].delete_rating(comment_id, rater_id)


def mark_applied(comment_id, applied):
    """Set (1) or clear (0) the owner's 'I used this' mark after permission checks."""
    return current_app.extensions["storage"].mark_applied(comment_id, applied)


def list_ratings(resume_id):
    """Map comment ID to {"helpful": 0 or 1, "specific": 0, 1 or None} for eligible ratings."""
    return current_app.extensions["storage"].list_ratings(resume_id)


def get_reputation(user_id):
    """Return helpful and specific counts and percentages (None if unrated) and applied count."""
    return current_app.extensions["storage"].get_reputation(user_id)


def expire_claims():
    """Expire open review claims past their 48-hour deadline."""
    return current_app.extensions["storage"].expire_claims()


def get_open_claim(resume_id):
    """Return the resume's open review claim, or None."""
    return current_app.extensions["storage"].get_open_claim(resume_id)


def claim_review(resume_id, reviewer_id, hours):
    """Open a review claim due in `hours`; None if the resume is already claimed."""
    return current_app.extensions["storage"].claim_review(resume_id, reviewer_id, hours)


def get_reliability(user_id):
    """Return done, expired, total and on-time percentage (None if no finished claims)."""
    return current_app.extensions["storage"].get_reliability(user_id)


def is_ready():
    """Return whether the selected storage is available and has the current schema."""
    return current_app.extensions["storage"].is_ready()


def update_display_name(user_id, display_name):
    """Update the authenticated account’s public name."""
    return current_app.extensions["storage"].update_display_name(user_id, display_name)
