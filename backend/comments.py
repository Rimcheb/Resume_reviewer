"""Validate and save feedback from authenticated members."""

import hashlib
import math
import time

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from backend.rich_text import formatted_lines
from backend import database
from backend.auth import login_required
from backend.permissions import can_view, require_owner, require_viewer

bp = Blueprint("comments", __name__)
COMMENT_LIMIT = 5000
SECTION_LIMIT = 1200  # four sections plus labels stay under COMMENT_LIMIT
MISSING_REVIEW_TIMER = "Your review may already be posted. Check the résumé page."

# The review template from the survey: (form name, label, hint).
SECTIONS = (
    ("clarity", "Clarity & grammar", "Typos, unclear sentences, wording that could be tighter."),
    ("formatting", "Formatting", "Layout, length, consistency, how easy it is to skim."),
    ("role_fit", "Fit for the target role", "What a recruiter in this field would look for and miss."),
    ("top_changes", "Top 3 changes, and why", "Number them 1 to 3. Say where each change goes and why it matters."),
)

# Survey: most people expect about 15 minutes per review; 5 filters out drive-by reviews.
MIN_REVIEW_SECONDS = 5 * 60
TARGET_REVIEW_SECONDS = 15 * 60
DEEP_REVIEW_SECONDS = 30 * 60


def review_started(resume_id):
    """Record (once) when the signed-in reviewer opened this resume, and return it."""
    return database.start_review(resume_id, g.user["id"], int(time.time()))


def timer_context(elapsed):
    """Template values for the optional browser countdown."""
    return {"elapsed": elapsed, "min_review": MIN_REVIEW_SECONDS, "target_review": TARGET_REVIEW_SECONDS}


def review_timing(resume_id):
    """Read the current timer and its elapsed seconds for this reviewer."""
    started = database.get_review_start(resume_id, g.user["id"])
    return started, None if started is None else int(time.time()) - started


def comment_error(content):
    """Return an input problem, or None for valid feedback or a follow-up."""
    if not content.strip() or len(content) > COMMENT_LIMIT:
        return f"Enter a comment with 1 to {COMMENT_LIMIT:,} characters."
    return None


def resume_lines(resume):
    """The lines shown, matching the numbered list on the resume page."""
    if resume.get("content_format") == "html":
        return formatted_lines(resume["content"])
    return resume["content"].splitlines() or [""]


def line_count(resume):
    """Return the number of lines available for comments on the résumé."""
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


HEADINGS = tuple(f"{label}:" for _, label, _ in SECTIONS)


def review_content(form):
    """Join the template sections into one comment; return an error message if one is wrong.

    Saving the sections as labelled text keeps the database unchanged. An answer may not
    contain a line that is itself a heading, so review_sections() always finds the real ones.
    """
    parts = [(label, form.get(key, "").replace("\r\n", "\n").strip()) for key, label, _ in SECTIONS]
    if not all(text for _, text in parts):
        return None, "Fill in every section of the review."
    if any(len(text) > SECTION_LIMIT for _, text in parts):
        return None, f"Keep each section within {SECTION_LIMIT:,} characters."
    if any(line.strip() in HEADINGS for _, text in parts for line in text.split("\n")):
        return None, "Reword any line that is only a section heading, such as \"Formatting:\"."
    return "\n\n".join(f"{label}:\n{text}" for label, text in parts), None


def review_sections(content):
    """Split a saved template review into {form name: answer}, or None for free text.

    Line endings are normalized first: browsers send CRLF when a form is edited.
    """
    lines = content.replace("\r\n", "\n").split("\n")
    starts = [i for i, line in enumerate(lines) if line in HEADINGS]
    if [lines[i] for i in starts] != list(HEADINGS) or starts[0] != 0:
        return None
    ends = starts[1:] + [len(lines)]
    values = {key: "\n".join(lines[start + 1:end]).strip()
              for (key, _, _), start, end in zip(SECTIONS, starts, ends)}
    return values if all(values.values()) else None


@bp.post("/resumes/<int:resume_id>/comments")
@login_required
def create(resume_id):
    """Save a structured review, an owner follow-up, or a direct reply."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    raw_parent = request.form.get("parent_id", "")
    try:
        parent_id = int(raw_parent) if raw_parent else None
    except ValueError:
        abort(400)
    parent = database.get_comment_by_id(parent_id) if parent_id is not None else None
    if parent_id is not None and (parent is None or parent["resume_id"] != resume_id or parent["is_deleted"] or parent["parent_id"] is not None):
        abort(400)
    is_owner = resume["user_id"] == g.user["id"]
    started = spent = None
    line = request.form.get("line", "")
    reopen_resume = False
    is_review = not is_owner and parent is None
    raw_revision = parent["revision_id"] if parent else request.form.get("revision_id", "")
    revision_id = None
    reviewed = resume
    if raw_revision:
        try:
            revision_id = int(raw_revision)
        except ValueError:
            abort(400)
        reviewed = database.get_revision(resume_id, revision_id)
        if reviewed is None:
            abort(400)
    line_number, line_problem = line_error(line, reviewed, required=is_review)
    if not is_review:  # follow-ups and direct replies use free text
        content = request.form.get("comment", "")
        error = comment_error(content)
    else:
        started, spent = review_timing(resume_id)
        content, error = review_content(request.form)
    error = error or line_problem
    if error is None and is_review:
        if spent is None:
            error = MISSING_REVIEW_TIMER
            reopen_resume = True
        elif spent < MIN_REVIEW_SECONDS:
            minutes = math.ceil((MIN_REVIEW_SECONDS - spent) / 60)
            error = (f"Reviews need at least {MIN_REVIEW_SECONDS // 60} minutes. "
                     f"Take about {minutes} more minute{'s' if minutes > 1 else ''}, then post again.")
    if error is None:
        line_text = resume_lines(reviewed)[line_number - 1] if line_number else None
        try:
            comment = database.create_comment(
                resume_id, g.user["id"], content, review_seconds=spent,
                line_number=line_number, line_text=line_text, revision_id=revision_id,
                parent_id=parent_id, review_started_at=started,
            )
        except database.CommentRejected:
            error = "Check your comment and try posting this draft again."
            if line_number is not None and revision_id is None:
                current_resume = database.get_resume_by_id(resume_id)
                if current_resume is None:
                    abort(404)
                require_viewer(current_resume)
                current_lines = resume_lines(current_resume)
                if line_number > len(current_lines) or current_lines[line_number - 1] != line_text:
                    line = ""
                    reopen_resume = True
                    error = "The resume changed while you were posting. Check it and choose the line again."
                resume = reviewed = current_resume
        else:
            if comment is not None:
                return redirect(url_for("resumes.detail", resume_id=resume_id,
                                        _anchor=f"comment-{comment['id']}"), code=303)
            if database.get_resume_by_id(resume_id) is None:
                abort(404)
            error = MISSING_REVIEW_TIMER if is_review else "The comment could not be saved. Try again."
            reopen_resume = is_review
            spent = None
    # Keep the draft, its context, and any still-active countdown.
    return render_template("comment_form.html", resume=resume, content=content or "",
                           error=error, comment_limit=COMMENT_LIMIT, comment=None,
                           sections=SECTIONS if is_review else None,
                           section_limit=SECTION_LIMIT, values=request.form,
                           revision_id=revision_id or "", parent_id=parent_id, parent=parent,
                           line=line, line_count=line_count(reviewed), reopen_resume=reopen_resume,
                           line_required=is_review, version=resume_version(reviewed),
                           **timer_context(spent)), 400


@bp.route("/comments/<int:comment_id>/edit", methods=["GET", "POST"])
@login_required
def edit(comment_id):
    """Let only the comment author edit the text, keeping its author and resume."""
    comment = database.get_comment_by_id(comment_id)
    if comment is None or comment["is_deleted"]:
        abort(404)
    require_owner(comment["author_id"])
    resume = database.get_resume_by_id(comment["resume_id"])
    if resume is None:
        abort(404)
    require_viewer(resume)  # lost access to a private resume: can still delete, not edit
    content = comment["content"]
    # A template review stays a template review; owner follow-ups and older comments stay free text.
    values = review_sections(content) if comment["author_id"] != resume["user_id"] and comment["parent_id"] is None else None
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
    if comment is None or comment["is_deleted"]:
        abort(404)
    require_owner(comment["author_id"])
    return_url = discussion_url(comment["resume_id"])
    if not database.delete_comment(comment_id):
        abort(404)
    flash("Comment deleted.")
    return redirect(return_url, code=303)


@bp.get("/comments/<int:comment_id>/reply")
@login_required
def reply(comment_id):
    """Open a direct reply while applying the résumé’s current access policy."""
    parent = database.get_comment_by_id(comment_id)
    if parent is None or parent["is_deleted"] or parent["parent_id"] is not None:
        abort(404)
    resume = database.get_resume_by_id(parent["resume_id"])
    if resume is None:
        abort(404)
    require_viewer(resume)
    return render_template("comment_form.html", resume=resume, comment=None,
        content="", error=None, comment_limit=COMMENT_LIMIT, parent=parent,
        parent_id=parent["id"], revision_id=parent["revision_id"])
