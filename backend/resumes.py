"""Validate resume submissions and serve pages for authenticated members."""

from io import BytesIO
import re
import secrets
import time
from urllib.parse import urlsplit, parse_qs
import zipfile

from docx import Document
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from pypdf import PdfReader

from backend import database
from backend.auth import login_required
from backend.comments import (COMMENT_LIMIT, DEEP_REVIEW_SECONDS, SECTION_LIMIT, SECTIONS,
                              line_count, resume_version, review_sections, review_started,
                              timer_context)
from backend.models import FIELDS
from backend.fields import normalize_field
from backend.permissions import grant_shared_view, require_owner, require_viewer

bp = Blueprint("resumes", __name__)

RESUME_LIMIT = 20000
FEEDBACK_LIMIT = 1000
PAGE_SIZE = 10
MAX_PAGE = 1000000
# Survey: 53% expect a review within 24 hours and 96% within 3 days.
CLAIM_HOURS = 48

# Bounded repeats (RFC length limits) keep matching linear on 20,000-character input.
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


def submission_error(content, target_field, feedback_request):
    """Return the first input problem, or None when the submission is valid."""
    if not content.strip() or len(content) > RESUME_LIMIT:
        return f"Enter resume text with 1 to {RESUME_LIMIT:,} characters."
    if target_field not in FIELDS:
        return "Choose a target field from the list."
    if len(feedback_request) > FEEDBACK_LIMIT:
        return f"Keep your feedback request within {FEEDBACK_LIMIT:,} characters."
    return None


MAX_PDF_PAGES = 10
MAX_DOCX_UNZIPPED = 10 * 1024 * 1024
MAX_PAGE_CONTENT = 1024 * 1024  # a text-heavy resume page is well under 100 KB


def file_text(upload):
    """Extract plain text, checking page and unpacked-size limits before parsing."""
    data = BytesIO(upload.read())
    name = upload.filename.lower()
    if name.endswith(".pdf"):
        reader = PdfReader(data)
        if len(reader.pages) > MAX_PDF_PAGES:
            return None
        text = ""
        for page in reader.pages:
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > MAX_PAGE_CONTENT:
                return None
            text += (page.extract_text() or "") + "\n"
            if len(text.strip()) > RESUME_LIMIT:
                break  # already too long; submission_error reports it
        return text.strip()
    if name.endswith(".docx"):
        with zipfile.ZipFile(data) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_DOCX_UNZIPPED:
                return None
        return "\n".join(paragraph.text for paragraph in Document(data).paragraphs).strip()
    return None


def submitted_content():
    """Use an uploaded file when one was chosen, else the pasted text; None if unreadable.

    The file is only read in memory. Only the extracted text is saved, never the file.
    """
    upload = request.files.get("resume_file")
    if upload is None or not upload.filename:
        return request.form.get("resume", "")
    try:
        return file_text(upload)
    except Exception:  # pypdf and python-docx raise many error types for corrupt or encrypted files
        return None


UNREADABLE_FILE = "Upload a readable .pdf or .docx file, or paste your resume as text."


def chosen_share_token(current=None):
    """Keep (or create) a share token when Private is ticked; None makes the resume public."""
    choice = request.form.get("private", "0")
    if choice not in ("0", "1"):
        abort(400)
    if choice == "0":
        return None
    return current or secrets.token_urlsafe(16)


def resumes_allowed(user_id):
    """How many more resumes this member may post: 1 free, then 1 per review given.

    Survey: most people would give one review per review received, and about 50
    reviews were offered for 30 needed, so a 1:1 exchange has a buffer.
    ponytail: extra reviews only bank more posts; priority matching for them can come later.
    """
    balance = database.review_balance(user_id)
    return max(0, balance["given"] + 1 - balance["posted"])


NEED_REVIEW = ("Review someone else's resume first. Each resume you review lets you post one "
               "more of your own. Use Browse resumes above to find one.")


def submission_form(content="", target_field="", feedback_request="", error=None, resume=None):
    """Keep form values and limits together for initial display and errors."""
    return render_template(
        "submit_resume.html", content=content, target_field=normalize_field(target_field) or target_field,
        feedback_request=feedback_request, error=error, resume=resume,
        resume_limit=RESUME_LIMIT, fields=FIELDS, feedback_limit=FEEDBACK_LIMIT,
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
    content = submitted_content()
    target_field = normalize_field(request.form.get("target_field", "")) or ""
    feedback_request = request.form.get("feedback_request", "")
    if content is None:
        return submission_form(request.form.get("resume", ""), target_field, feedback_request, UNREADABLE_FILE), 400
    error = submission_error(content, target_field, feedback_request)
    if error is not None:
        return submission_form(content, target_field, feedback_request, error), 400
    resume = database.create_resume(
        g.user["id"], redact(content), redact(target_field.strip()), redact(feedback_request),
        share_token=chosen_share_token(),
    )
    return redirect(url_for("resumes.detail", resume_id=resume["id"]), code=303)


@bp.get("/resumes/<int:resume_id>")
@login_required
def detail(resume_id):
    """Allow authenticated members to read a resume without account details."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    comments = database.list_comments(resume_id)
    database.expire_claims()
    elapsed = None
    if g.user["id"] != resume["user_id"]:
        elapsed = int(time.time()) - review_started(resume_id)
    # Peer reviews still in template shape, for the side-by-side comparison.
    reviews = []
    for comment in comments:
        parts = review_sections(comment["content"])
        if parts is not None and comment["author_id"] != resume["user_id"]:
            reviews.append({"comment": comment, "parts": parts})
    return render_template("view_resume.html", resume=resume, comments=comments, reviews=reviews,
                           claim=database.get_open_claim(resume_id), claim_hours=CLAIM_HOURS,
                           ratings=database.list_ratings(resume_id),
                           comment_limit=COMMENT_LIMIT, sections=SECTIONS, section_limit=SECTION_LIMIT,
                           line_count=line_count(resume), version=resume_version(resume),
                           deep_review=DEEP_REVIEW_SECONDS, **timer_context(elapsed), **list_return_context())


@bp.route("/resumes/<int:resume_id>/edit", methods=["GET", "POST"])
@login_required
def edit(resume_id):
    """Let the owner change resume text and context while keeping comments."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_owner(resume["user_id"])
    if request.method == "POST":
        content = submitted_content()
        target_field = normalize_field(request.form.get("target_field", "")) or ""
        feedback_request = request.form.get("feedback_request", "")
        if content is None:
            return submission_form(request.form.get("resume", ""), target_field, feedback_request, UNREADABLE_FILE, resume), 400
        error = submission_error(content, target_field, feedback_request)
        if error is not None:
            return submission_form(content, target_field, feedback_request, error, resume), 400
        privacy = {}
        if "private" in request.form:
            privacy["share_token"] = chosen_share_token(resume["share_token"])
        changed = database.update_resume(resume_id, redact(content), redact(target_field.strip()),
                                         redact(feedback_request), **privacy)
        if not changed:
            abort(404)
        flash("Resume updated. Existing comments were kept.")
        return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)
    return submission_form(resume["content"], resume["target_field"],
                           resume["feedback_request"], resume=resume)


@bp.post("/resumes/<int:resume_id>/claim")
@login_required
def claim(resume_id):
    """Reserve a resume for review for 48 hours; it leaves other members' feeds meanwhile."""
    resume = database.get_resume_by_id(resume_id)
    if resume is None:
        abort(404)
    require_viewer(resume)
    if resume["user_id"] == g.user["id"]:
        abort(403)
    try:
        result = database.claim_review(resume_id, g.user["id"], CLAIM_HOURS)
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
    if resume["share_token"] is None:
        abort(400)
    database.update_resume(resume_id, resume["content"], resume["target_field"],
                           resume["feedback_request"], share_token=secrets.token_urlsafe(16))
    flash("New share link created. The old link no longer works.")
    return redirect(url_for("resumes.detail", resume_id=resume_id), code=303)


@bp.get("/r/<token>")
@login_required
def shared(token):
    """Open a private resume from its share link and remember access in this browser."""
    resume = database.get_resume_by_token(token) if len(token) <= 64 else None
    if resume is None:
        abort(404)
    grant_shared_view(token)
    return redirect(url_for("resumes.detail", resume_id=resume["id"]))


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
    # Storage normalizes known legacy labels before filtering and pagination.
    # One extra row tells us whether a next page exists without counting all rows.
    database.expire_claims()
    # Soft match: on the community feed, resumes in the member's review fields come first.
    preferred = g.user["review_fields"] if user_id is None and not target_field else []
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
