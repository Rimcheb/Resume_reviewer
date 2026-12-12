"""Validate and save feedback from authenticated members."""

import hashlib
import time

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from backend import database
from backend.auth import login_required
from backend.permissions import can_view, require_owner, require_viewer
from backend.review_rules import (
    COMMENT_LIMIT, MIN_REVIEW_SECONDS, SECTION_LIMIT, SECTIONS, comment_error,
    peer_review_parts, resume_lines, review_content, review_timing, review_wait_error,
)

bp = Blueprint("comments", __name__)
TARGET_REVIEW_SECONDS = 15 * 60
DEEP_REVIEW_SECONDS = 30 * 60


def review_started(resume_id):
    """Record (once) when the signed-in reviewer opened this resume, and return it."""
    return database.start_review(resume_id, g.user["id"], int(time.time()))


def timer_context(elapsed):
    """Template values for the optional browser countdown."""
    return {"elapsed": elapsed, "min_review": MIN_REVIEW_SECONDS, "target_review": TARGET_REVIEW_SECONDS}


def line_count(resume):
    return len(resume_lines(resume))


def resume_version(resume):
    """Short fingerprint of the resume text, so a form opened before an edit is noticed."""
    return hashlib.sha256(resume["content"].encode()).hexdigest()[:16]


def line_error(value, resume, required):
    """Parse the line number; return (number or None, error message or None)."""
    if not value.strip():
        return None, ("Choose the resume line your review is about." if required else None)
    count = line_count(resume)
    try:
        number = int(value)
    except ValueError:  # isdigit() accepts characters such as "²" that int() rejects
        number = 0
    if not 1 <= number <= count:
        return None, f"Choose a line number from 1 to {count}."
    if request.form.get("version", resume_version(resume)) != resume_version(resume):
        return None, ("The resume changed while you were reviewing. Check that line "
                      f"{number} is still the one you mean, then post again.")
    return number, None


@bp.post("/resumes/<int:resume_id>/comments")
@login_required
def create(resume_id):
    """Save a review from the template, or a free-text follow-up from the resume owner."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    is_owner = resume["user_id"] == g.user["id"]
    started = spent = None
    line = request.form.get("line", "")
    reopen_resume = False
    line_number, line_problem = line_error(line, resume, required=not is_owner)
    if is_owner:  # owner follow-ups are not timed, and the line is optional
        content = request.form.get("comment", "")
        error = comment_error(content)
    else:
        started, spent = review_timing(resume_id, g.user["id"])
        content, error = review_content(request.form)
    error = error or line_problem
    if error is None and not is_owner:
        error = review_wait_error(spent)
    if error is None:
        line_text = resume_lines(resume)[line_number - 1] if line_number else None
        try:
            comment = database.create_comment(resume_id, g.user["id"], content, review_seconds=spent,
                                              line_number=line_number, line_text=line_text, review_started_at=started)
        except database.CommentRejected:
            error = "Check your comment and try posting this draft again."
            if line_number is not None:
                current_resume = database.get_resume_by_id(resume_id)
                if current_resume is None:
                    abort(404)
                require_viewer(current_resume)
                if resume_version(current_resume) != resume_version(resume):
                    line = ""
                    reopen_resume = True
                    error = "The resume changed while you were posting. Check it and choose the line again."
                resume = current_resume
        else:
            if comment is not None:
                return redirect(url_for("resumes.detail", resume_id=resume_id,
                                        _anchor=f"comment-{comment['id']}"), code=303)
            if database.get_resume_by_id(resume_id) is None:
                abort(404)
            spent = None
            error = "The review timer changed. Check the timer on the resume, then return to this draft."
    reopen_resume = reopen_resume or (not is_owner and spent is None)
    # Keep the draft and any still-active countdown.
    return render_template("comment_form.html", resume=resume, content=content or "",
                           error=error, comment_limit=COMMENT_LIMIT, comment=None,
                           sections=None if is_owner else SECTIONS,
                           section_limit=SECTION_LIMIT, values=request.form,
                           line=line, line_count=line_count(resume), reopen_resume=reopen_resume,
                           line_required=not is_owner, version=resume_version(resume),
                           **timer_context(spent)), 400


@bp.route("/comments/<int:comment_id>/edit", methods=["GET", "POST"])
@login_required
def edit(comment_id):
    """Let only the comment author edit the text, keeping its author and resume."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None:
        abort(404)
    require_owner(comment["author_id"])
    resume = database.get_resume_by_id(comment["resume_id"])
    if resume is None:
        abort(404)
    require_viewer(resume)  # lost access to a private resume: can still delete, not edit
    content = comment["content"]
    # A template review stays a template review; owner follow-ups and older comments stay free text.
    values = peer_review_parts(resume, comment)
    structured = values is not None
    error = None
    status = 200
    if request.method == "POST":
        if structured:
            content, error = review_content(request.form)
            values = request.form
        else:
            content = request.form.get("comment", "")
            error = comment_error(content)
        if error is None:
            if not database.update_comment(comment_id, content):
                abort(404)
            flash("Comment updated.")
            return redirect(url_for("resumes.detail", resume_id=resume["id"],
                                    _anchor=f"comment-{comment_id}"), code=303)
        status = 400
    return render_template("comment_form.html", resume=resume, comment=comment,
                           content=content or "", error=error, comment_limit=COMMENT_LIMIT,
                           sections=SECTIONS if structured else None,
                           section_limit=SECTION_LIMIT, values=values), status


def discussion_url(resume_id, *, anchor=None):
    """Return to Browse if this commenter has lost access to the discussion."""
    resume = database.get_resume_by_id(resume_id)
    if resume is not None and can_view(resume):
        return url_for("resumes.detail", resume_id=resume_id, _anchor=anchor)
    return url_for("resumes.feed")


@bp.get("/comments/<int:comment_id>/delete")
@login_required
def confirm_delete(comment_id):
    """Show the comment author a confirmation page for their comment."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None:
        abort(404)
    require_owner(comment["author_id"])
    return render_template(
        "confirm_delete.html",
        label="Delete comment",
        message="This will permanently delete your comment.",
        delete_url=url_for("comments.delete", comment_id=comment_id),
        cancel_url=discussion_url(comment["resume_id"], anchor=f"comment-{comment_id}"),
    )


@bp.post("/comments/<int:comment_id>/delete")
@login_required
def delete(comment_id):
    """Let only the comment author delete it; the resume itself remains."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None:
        abort(404)
    require_owner(comment["author_id"])
    return_url = discussion_url(comment["resume_id"])
    if not database.delete_comment(comment_id):
        abort(404)
    flash("Comment deleted.")
    return redirect(return_url, code=303)
