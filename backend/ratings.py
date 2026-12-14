"""Handle owner helpfulness decisions and a member-only reviewer summary."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from backend import database
from backend.auth import login_required
from backend.permissions import require_peer_feedback_owner

bp = Blueprint("ratings", __name__)

# Survey: a score from one or two ratings felt unfair, so wait for a few.
MIN_REVIEWS = 3


def ratable_comment(comment_id):
    """Only a resume owner may rate a comment written by someone else."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None or comment["is_deleted"]:
        abort(404)
    resume = database.get_resume_by_id(comment["resume_id"])
    if resume is None:
        abort(404)
    require_peer_feedback_owner(resume["user_id"], comment["author_id"])
    return comment


@bp.post("/comments/<int:comment_id>/rating")
@login_required
def save(comment_id):
    """Validate the form and save a decision under the signed-in owner's ID."""
    comment = ratable_comment(comment_id)
    helpful = request.form.get("helpful")
    if helpful not in ("0", "1"):
        return render_template("error.html", message="Choose helpful or not helpful."), 400
    database.save_rating(comment_id, g.user["id"], int(helpful))
    flash("Feedback rating saved.")
    return redirect(url_for("resumes.detail", resume_id=comment["resume_id"],
                            _anchor=f"comment-{comment_id}"), code=303)


@bp.post("/comments/<int:comment_id>/applied")
@login_required
def applied(comment_id):
    """Let the resume owner mark advice they used, which the reviewer then sees."""
    comment = ratable_comment(comment_id)
    value = request.form.get("applied")
    if value not in ("0", "1"):
        return render_template("error.html", message="Choose applied or not applied."), 400
    database.mark_applied(comment_id, int(value))
    flash("Marked as applied." if value == "1" else "Applied mark removed.")
    return redirect(url_for("resumes.detail", resume_id=comment["resume_id"],
                            _anchor=f"comment-{comment_id}"), code=303)


@bp.post("/comments/<int:comment_id>/specificity")
@login_required
def specificity(comment_id):
    """Record whether rated feedback was specific or vague (survey: 71% value specific feedback)."""
    comment = ratable_comment(comment_id)
    specific = request.form.get("specific")
    if specific not in ("0", "1"):
        return render_template("error.html", message="Choose specific or vague."), 400
    if not database.save_specificity(comment_id, g.user["id"], int(specific)):
        return render_template("error.html", message="Rate whether it was helpful first."), 400
    flash("Feedback rating saved.")
    return redirect(url_for("resumes.detail", resume_id=comment["resume_id"],
                            _anchor=f"comment-{comment_id}"), code=303)


@bp.post("/comments/<int:comment_id>/rating/delete")
@login_required
def delete(comment_id):
    """Remove a decision without deleting the comment it refers to."""
    comment = ratable_comment(comment_id)
    database.delete_rating(comment_id, g.user["id"])
    flash("Feedback rating removed.")
    return redirect(url_for("resumes.detail", resume_id=comment["resume_id"],
                            _anchor=f"comment-{comment_id}"), code=303)


@bp.post("/comments/<int:comment_id>/exaggeration")
@login_required
def exaggeration(comment_id):
    """Let the resume owner flag advice that pushes them to exaggerate, or clear the flag."""
    comment = ratable_comment(comment_id)
    flagged = request.form.get("flagged")
    if flagged not in ("0", "1"):
        return render_template("error.html", message="Choose to flag or clear the flag."), 400
    database.flag_exaggeration(comment_id, int(flagged))
    flash("Flag saved." if flagged == "1" else "Flag removed.")
    return redirect(url_for("resumes.detail", resume_id=comment["resume_id"],
                            _anchor=f"comment-{comment_id}"), code=303)


@bp.get("/reviewers/<int:user_id>")
@login_required
def reviewer(user_id):
    """Show opted-in expertise, a public name and ratings without private account data."""
    reviewer_user = database.get_user_by_id(user_id)
    if reviewer_user is None:
        abort(404)
    return render_template("reviewer.html", user_id=user_id, display_name=reviewer_user["display_name"],
                           review_fields=reviewer_user["review_fields"], expertise_bio=reviewer_user["expertise_bio"],
                           min_reviews=MIN_REVIEWS, reliability=database.get_reliability(user_id),
                           reputation=database.get_reputation(user_id))
