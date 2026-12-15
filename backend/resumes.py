"""Validate resume submissions and serve pages for authenticated members."""

import re
import secrets
import time
from urllib.parse import urlsplit, parse_qs

from flask import Blueprint, abort, current_app, flash, g, make_response, redirect, render_template, request, session, url_for

from backend import database, resume_limits
from backend.auth import login_required
from backend.comments import DEEP_REVIEW_SECONDS, resume_version, review_started, timer_context
from backend.review_rules import (
    COMMENT_LIMIT, SECTION_LIMIT, SECTIONS, peer_review_parts, resume_lines, review_seconds,
)
from backend.uploads import UploadError, extract_upload, upload_size_error, upload_size_label
from backend.models import FIELDS
from backend.fields import normalize_field
from backend.permissions import grant_shared_view, require_owner, require_viewer
from backend.review_credits import remaining_posts
from backend.rich_text import HTML_LIMIT, prepare_content, redact_formatted, text_length_error

bp = Blueprint("resumes", __name__)

FEEDBACK_LIMIT = 1000
PAGE_SIZE = 10
MAX_PAGE = 1000000
CLAIM_HOURS = 48

# Bounded repeats (RFC length limits) keep matching linear on long input.
EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}\.[\w.-]{1,190}")
# (555) 123-4567, 555.123.4567, +1 555 123 4567, + then 3-6 digit groups (+44 20 7946 0958),
# or compact +442079460958. Separators never include a line break, so a date range on the
# next line is kept; fixed group sizes keep "2019 - 2023" after a number on the same line.
PHONE = re.compile(
    r"(?:\+\d{1,3}[ \t.-]?)?\(?\b\d{3}\)?[ \t.-]?\d{3}[ \t.-]?\d{4}\b"
    r"|\+\d{1,3}(?:[ \t.-]\d{2,4}){2,5}\b"
    r"|\+\d{8,15}\b"
)


def redact(text):
    """Replace emails and phone numbers before anything is saved.

    ponytail: regex only. Names are not detected, and an international number
    written right before a year can absorb that year. Use a PII library if that matters.
    """
    return PHONE.sub("[phone]", EMAIL.sub("[email]", text))


def submission_error(content, target_field, feedback_request, content_format="plain"):
    """Return the first input problem, or None when the submission is valid."""
    if content_format == "plain" and (not content.strip() or len(content) > resume_limits.RESUME_LIMIT):
        return text_length_error()
    if target_field not in FIELDS:
        return "Choose a target field from the list."
    if len(feedback_request) > FEEDBACK_LIMIT:
        return f"Keep your feedback request within {FEEDBACK_LIMIT:,} characters."
    return None


UNREADABLE_FILE = "Upload a readable .pdf or .docx file, or paste your resume as text."


def wants_upload(upload):
    """Use the selected mode; older forms indicate an upload by supplying a file."""
    mode = request.form.get("input_mode")
    return mode == "upload" or (mode is None and upload is not None and bool(upload.filename))


def chosen_share_token(current=None):
    """Keep (or create) a share token when Private is ticked; None makes the resume public."""
    choice = request.form.get("private", "0")
    if choice not in ("0", "1"):
        abort(400)
    if choice == "0":
        return None
    return current or secrets.token_urlsafe(16)


def resumes_allowed(user_id):
    """How many more resumes this member may post: the first right away, then 1 per review given.

    Survey: most people would give one review per review received, and about 50
    reviews were offered for 30 needed, so a 1:1 exchange has a buffer.
    ponytail: extra reviews only bank more posts; priority matching for them can come later.
    """
    return remaining_posts(database.review_balance(user_id))


NEED_REVIEW = ("Review someone else's resume first. Each resume you review lets you post one "
               "more of your own. Use Browse resumes above to find one.")


def submission_form(content="", target_field="", feedback_request="", error=None, resume=None, content_format="plain", input_mode=None, preview_content=None):
    """Keep form values and limits together for initial display and errors."""
    return render_template(
        "submit_resume.html", content=content, target_field=normalize_field(target_field) or target_field,
        feedback_request=feedback_request, error=error, resume=resume, content_format=content_format,
        resume_limit=resume_limits.RESUME_LIMIT, fields=FIELDS, feedback_limit=FEEDBACK_LIMIT,
        html_limit=HTML_LIMIT, preview_content=preview_content,
        preview_feedback=redact(feedback_request) if preview_content is not None else None,
        max_upload_bytes=resume_limits.MAX_UPLOAD_BYTES, upload_size_label=upload_size_label(),
        too_big=upload_size_error(), input_mode=input_mode,
    )


@bp.get("/resumes/new")
@login_required
def new():
    """Show the existing submission form with a privacy explanation."""
    if resumes_allowed(g.user["id"]) == 0:
        return render_template("error.html", message=NEED_REVIEW), 403
    return submission_form()


@bp.post("/resumes")
@login_required
def create():
    """Save text under the signed-in user's ID and open its detail page."""
    if resumes_allowed(g.user["id"]) == 0:
        return render_template("error.html", message=NEED_REVIEW), 403
    upload = request.files.get("resume_file")
    if wants_upload(upload):
        return review_upload(upload)
    content = request.form.get("resume", "")
    target_field = normalize_field(request.form.get("target_field", "")) or ""
    feedback_request = request.form.get("feedback_request", "")
    content_format = request.form.get("content_format", "plain")
    try:
        content, content_format = submitted_content(content, content_format)
    except ValueError as problem:
        return submission_form(content, target_field, feedback_request, str(problem), content_format=content_format), 400
    error = submission_error(content, target_field, feedback_request, content_format)
    if error is not None:
        return submission_form(content, target_field, feedback_request, error, content_format=content_format), 400
    resume = database.create_resume(
        g.user["id"], content, redact(target_field.strip()), redact(feedback_request),
        share_token=chosen_share_token(), content_format=content_format,
    )
    if resume is None:
        return submission_form(content, target_field, feedback_request, NEED_REVIEW,
                               content_format=content_format, input_mode="paste"), 403
    session["submitted_resume_id"] = resume["id"]
    return redirect(url_for("resumes.detail", resume_id=resume["id"]), code=303)


@bp.get("/resumes/<int:resume_id>")
@login_required
def detail(resume_id):
    """Allow authenticated members to read a resume without account details."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    # Read the snapshot with the displayed text before the review timer commits.
    current_revision = database.get_current_revision(resume_id)
    comments = database.list_comments(resume_id)
    elapsed = None
    if g.user["id"] != resume["user_id"]:
        if request.method == "HEAD":
            started_at = database.get_review_start(resume_id, g.user["id"])
        else:
            started_at = review_started(resume_id)
            if started_at is None:
                abort(404)
        elapsed = review_seconds(started_at, int(time.time())) or 0
    # Peer reviews still in template shape, for the side-by-side comparison.
    reviews = []
    for comment in comments:
        parts = peer_review_parts(resume, comment)
        if parts is not None:
            reviews.append({"comment": comment, "parts": parts})
    just_submitted = g.user["id"] == resume["user_id"] and session.get("submitted_resume_id") == resume_id
    lines = resume_lines(resume)
    page = render_template(
        "view_resume.html", resume=resume, comments=comments, reviews=reviews,
        just_submitted=just_submitted, ratings=database.list_ratings(resume_id),
        current_revision=current_revision, claim=database.get_open_claim(resume_id), claim_hours=CLAIM_HOURS,
        comment_limit=COMMENT_LIMIT, sections=SECTIONS, section_limit=SECTION_LIMIT,
        resume_lines=lines, line_count=len(lines), version=resume_version(resume),
        deep_review=DEEP_REVIEW_SECONDS, **timer_context(elapsed), **list_return_context(),
    )
    if just_submitted:
        if request.method == "GET":
            session.pop("submitted_resume_id")
        response = make_response(page)
        response.cache_control.no_store = True
        return response
    return page


@bp.route("/resumes/<int:resume_id>/edit", methods=["GET", "POST"])
@login_required
def edit(resume_id):
    """Let the owner change resume text and context while keeping comments."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_owner(resume["user_id"])
    if request.method == "POST":
        upload = request.files.get("resume_file")
        if wants_upload(upload):
            return review_upload(upload, resume)
        content = request.form.get("resume", "")
        target_field = normalize_field(request.form.get("target_field", "")) or ""
        feedback_request = request.form.get("feedback_request", "")
        content_format = request.form.get("content_format", "plain")
        try:
            content, content_format = submitted_content(content, content_format)
        except ValueError as problem:
            return submission_form(content, target_field, feedback_request, str(problem), resume, content_format), 400
        error = submission_error(content, target_field, feedback_request, content_format)
        if error is not None:
            return submission_form(content, target_field, feedback_request, error, resume, content_format), 400
        privacy = {}
        if "private" in request.form:
            token = chosen_share_token(resume["share_token"])
            if token != resume["share_token"]:
                privacy["share_token"] = token
        changed = database.update_resume(resume_id, content, redact(target_field.strip()),
                                         redact(feedback_request), content_format=content_format, **privacy)
        if not changed:
            abort(404)
        flash("Resume updated. Existing comments were kept.")
        return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)
    return submission_form(resume["content"], resume["target_field"],
                           resume["feedback_request"], resume=resume, content_format=resume["content_format"])


@bp.post("/resumes/<int:resume_id>/claim")
@login_required
def claim(resume_id):
    """Reserve a resume for review for 48 hours; it leaves other members' feeds meanwhile."""
    if not 0 < resume_id <= 2**31 - 1:
        abort(404)
    if set(request.form) - {"csrf_token"}:
        return render_template("error.html", message="Use the claim button on this résumé."), 400
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    if resume["user_id"] == g.user["id"]:
        abort(403)
    try:
        result = database.claim_review(resume_id, g.user["id"], CLAIM_HOURS)
    except database.ReviewerAlreadyHasClaim:
        flash("You already have an active review claim. Finish that review or wait for it to expire.")
        return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)
    except database.ClaimUnavailable:
        return render_template("error.html", message="Could not save your claim. Please try again."), 503
    if result is None:
        flash("Another member is already reviewing this resume.")
    else:
        flash(f"Claimed. Post your review within {CLAIM_HOURS} hours.")
    return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)


@bp.post("/resumes/<int:resume_id>/share-link")
@login_required
def replace_share_link(resume_id):
    """Swap a private resume's link in one update: the old link stops working, it stays private."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_owner(resume["user_id"])
    if not database.replace_share_link(resume_id, g.user["id"]):
        abort(400)
    flash("New share link created. The old link no longer works.")
    return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)


@bp.get("/r/<token>")
@login_required
def shared(token):
    """Open a private resume from its share link and remember access in this browser."""
    resume = database.get_resume_by_token(token) if len(token) <= 64 else None
    if resume is None:
        abort(404)
    if request.method == "GET":
        grant_shared_view(token)
    return redirect(url_for("resumes.detail", resume_id=resume["id"]))


@bp.get("/resumes/<int:resume_id>/delete")
@login_required
def confirm_delete(resume_id):
    """Show the owner what will be removed when they delete their resume."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_owner(resume["user_id"])
    return render_template(
        "confirm_delete.html",
        label="Delete résumé",
        message="Deleting this résumé will also delete all its comments.",
        delete_url=url_for("resumes.delete", resume_id=resume_id),
        cancel_url=url_for("resumes.detail", resume_id=resume_id),
    )


@bp.post("/resumes/<int:resume_id>/delete")
@login_required
def delete(resume_id):
    """Let the owner remove a resume and all its comments together."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_owner(resume["user_id"])
    if not database.delete_resume(resume_id):
        abort(404)
    flash("Resume and its comments deleted.")
    return redirect(url_for("resumes.mine"), code=303)


def resume_list(user_id=None):
    """Build either feed using a bounded page and an optional field filter from FIELDS."""
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400)
    if page < 1 or page > MAX_PAGE:
        abort(400)
    target_field = request.args.get("field", "").strip()
    if target_field:
        target_field = normalize_field(target_field)
        if target_field is None:
            abort(400)
    # Use preferences only when browsing the unfiltered community feed.
    preferred = g.user["review_fields"] if user_id is None and not target_field else []
    # One extra row tells us whether a next page exists without counting all rows.
    records = database.list_resumes(user_id, target_field, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE,
                                    preferred, viewer_id=g.user["id"])
    if page > 1 and not records:
        abort(404)
    for record in records:  # the card label uses the same category as the ordering
        record["in_your_fields"] = normalize_field(record["target_field"] or "") in preferred
    return render_template(
        "resume_list.html", resumes=records[:PAGE_SIZE], has_next=len(records) > PAGE_SIZE,
        page=page, target_field=target_field, is_mine=user_id is not None,
        endpoint=request.endpoint, fields=FIELDS, preferred=preferred,
    )


@bp.get("/resumes")
@login_required
def feed():
    """Show community submissions to signed-in members."""
    return resume_list()


@bp.get("/my-resumes")
@login_required
def mine():
    """Show only submissions owned by the signed-in user."""
    return resume_list(g.user["id"])


@bp.post("/resumes/import")
@bp.post("/resumes/<int:resume_id>/import")
@login_required
def import_file(resume_id=None):
    """Extract into an editable form without saving a résumé or retaining the file."""
    resume = None
    if resume_id is not None:
        resume = database.get_resume_by_id(resume_id)
        if resume is None:
            abort(404)
        require_owner(resume["user_id"])
    elif resumes_allowed(g.user["id"]) == 0:
        return render_template("error.html", message=NEED_REVIEW), 403
    return review_upload(request.files.get("resume_file"), resume)


def review_upload(upload, resume=None):
    """Fill the editable form with imported text, or keep the draft on error."""
    pasted = request.form.get("resume", "")
    original_format = request.form.get("content_format", "plain")
    if original_format not in ("plain", "html"):
        original_format = "plain"
    target = request.form.get("target_field", "")
    feedback = request.form.get("feedback_request", "")
    if upload is None or not upload.filename:
        return submission_form(pasted, target, feedback, "Choose a PDF or Word file to upload, or switch to Paste text.", resume, original_format), 400
    try:
        content = extract_upload(upload)
    except UploadError as error:
        return submission_form(pasted, target, feedback, str(error), resume, original_format), error.status
    if content is None:
        return submission_form(pasted, target, feedback, UNREADABLE_FILE, resume, original_format), 400
    if not content.strip():
        return submission_form(pasted, target, feedback,
            "No readable text was found. Scanned PDFs need text recognition; paste the text or use a text-based PDF/DOCX.", resume, original_format), 400
    if len(content) > resume_limits.RESUME_LIMIT:
        return submission_form(pasted, target, feedback,
            f"The extracted résumé exceeds {resume_limits.RESUME_LIMIT:,} characters. "
            "Use a shorter document or paste the relevant text.", resume, original_format), 400
    flash("File imported. Review the extracted text below, remove private details, and submit when ready. Nothing has been saved yet.")
    return submission_form(content, target, feedback, resume=resume, input_mode="paste")


def list_return_context():
    """Rebuild Back destinations from known list routes and bounded parameters."""
    fallback = {"back_url": url_for("resumes.feed"), "back_label": "Back to Browse"}
    value = request.args.get("return_to", "")
    try:
        parts = urlsplit(value)
        if parts.scheme or parts.netloc or parts.fragment or parts.path not in ("/resumes", "/my-resumes"):
            return fallback
        query = parse_qs(parts.query)
        page = int(query.get("page", ["1"])[0])
        field = query.get("field", [""])[0]
        if not 1 <= page <= MAX_PAGE:
            return fallback
        if field:
            field = normalize_field(field)
            if field is None:
                return fallback
    except ValueError:
        return fallback
    endpoint = "resumes.mine" if parts.path == "/my-resumes" else "resumes.feed"
    return {"back_url": url_for(endpoint, page=page, field=field),
            "back_label": "Back to My Résumés" if endpoint == "resumes.mine" else "Back to Browse"}


def submitted_content(content, content_format):
    """Validate and redact the submitted text before it is saved."""
    if content_format == "html" and not current_app.config["RICH_TEXT_ENABLED"]:
        raise ValueError("Formatted editing is not available yet.")
    original = prepare_content(content, content_format)
    if content_format == "html":
        content = redact_formatted(original, EMAIL, "[email]")
        content = redact_formatted(content, PHONE, "[phone]")
    else:
        content = redact(original)
    if content != original:
        # A marker can be longer than a short email, so check the stored length too.
        content = prepare_content(content, content_format)
    return content, content_format


@bp.get("/resumes/<int:resume_id>/revisions/<int:revision_id>")
@login_required
def revision(resume_id, revision_id):
    """Apply current résumé access rules before showing immutable history."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    record = database.get_revision(resume_id, revision_id)
    if record is None:
        abort(404)
    return render_template("resume_revision.html", resume=resume, revision=record)


@bp.post("/resumes/preview")
@bp.post("/resumes/<int:resume_id>/preview")
@login_required
def preview(resume_id=None):
    """Render the same safe content as detail, preserving form state without writes."""
    resume = None
    if resume_id is not None:
        resume = database.get_resume_by_id(resume_id)
        if resume is None:
            abort(404)
        require_owner(resume["user_id"])
    elif resumes_allowed(g.user["id"]) == 0:
        return render_template("error.html", message=NEED_REVIEW), 403
    upload = request.files.get("resume_file")
    if wants_upload(upload):
        return review_upload(upload, resume)
    content = request.form.get("resume", "")
    content_format = request.form.get("content_format", "plain")
    target = normalize_field(request.form.get("target_field", "")) or ""
    feedback = request.form.get("feedback_request", "")
    try:
        clean_content, content_format = submitted_content(content, content_format)
    except ValueError as error:
        return submission_form(content, target, feedback, str(error), resume, content_format), 400
    error = submission_error(clean_content, target, feedback, content_format)
    if error is not None:
        return submission_form(content, target, feedback, error, resume, content_format), 400
    return submission_form(content, target, feedback, resume=resume,
                           content_format=content_format, preview_content=clean_content)
