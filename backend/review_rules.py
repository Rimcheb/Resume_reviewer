"""Shared feedback rules for browser forms and the internal JSON service."""

import math
import time

from backend import database
from backend.rich_text import formatted_lines


COMMENT_LIMIT = 5000
SECTION_LIMIT = 1200  # four sections plus labels stay under COMMENT_LIMIT

# The review template from the survey: (form name, label, hint).
SECTIONS = (
    ("clarity", "Clarity & grammar", "Typos, unclear sentences, wording that could be tighter."),
    ("formatting", "Formatting", "Layout, length, consistency, how easy it is to skim."),
    ("role_fit", "Fit for the target role", "What a recruiter in this field would look for and miss."),
    ("top_changes", "Top 3 changes, and why", "Number them 1 to 3. Say where each change goes and why it matters."),
)

# Survey: most people expect about 15 minutes per review; 5 filters out drive-by reviews.
MIN_REVIEW_SECONDS = 5 * 60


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


def review_timing(resume_id, reviewer_id):
    """Return the stored start and elapsed seconds so posting can consume that exact timer."""
    started = database.get_review_start(resume_id, reviewer_id)
    return started, None if started is None else int(time.time()) - started


def review_wait_error(spent):
    """Return an explanation when a peer review cannot be posted yet."""
    if spent is None:
        return "Open the resume page and read it before posting a review."
    if spent < MIN_REVIEW_SECONDS:
        minutes = math.ceil((MIN_REVIEW_SECONDS - spent) / 60)
        return (f"Reviews need at least {MIN_REVIEW_SECONDS // 60} minutes. "
                 f"Take about {minutes} more minute{'s' if minutes > 1 else ''}, then post again.")
    return None


HEADINGS = tuple(f"{label}:" for _, label, _ in SECTIONS)


def _review_answers_error(answers):
    """Return the first error for normalized section answers."""
    if not all(answers):
        return "Fill in every section of the review."
    if any(len(text) > SECTION_LIMIT for text in answers):
        return f"Keep each section within {SECTION_LIMIT:,} characters."
    if any(line.strip() in HEADINGS for text in answers for line in text.split("\n")):
        return 'Reword any line that is only a section heading, such as "Formatting:".'
    return None


def review_content(form):
    """Join the template sections into one comment; return an error message if one is wrong.

    Saving the sections as labelled text keeps the database unchanged. An answer may not
    contain a line that is itself a heading, so review_sections() always finds the real ones.
    """
    parts = [(label, form.get(key, "").replace("\r\n", "\n").strip()) for key, label, _ in SECTIONS]
    error = _review_answers_error([text for _, text in parts])
    if error is not None:
        return None, error
    return "\n\n".join(f"{label}:\n{text}" for label, text in parts), None


def review_sections(content):
    """Split a saved template review into {form name: answer}, or None for free text.

    Line endings are normalized first: browsers send CRLF when a form is edited.
    """
    lines = content.replace("\r\n", "\n").split("\n")
    if lines[0] != HEADINGS[0]:
        return None

    heading_lines = [index for index, line in enumerate(lines) if line in HEADINGS]
    if len(heading_lines) != len(SECTIONS):
        return None
    section_ends = heading_lines[1:] + [len(lines)]

    answers = {}
    for (field, label, _), start, end in zip(SECTIONS, heading_lines, section_ends):
        if lines[start] != f"{label}:":
            return None
        answer = "\n".join(lines[start + 1:end]).strip()
        if not answer:
            return None
        answers[field] = answer
    return answers


def is_valid_structured_review(content):
    """Apply the form's section rules to an incoming structured review."""
    answers = review_sections(content)
    return answers is not None and _review_answers_error(answers.values()) is None


def requires_review_template(resume, author_id, parent_id):
    """Require the template for top-level feedback from another member."""
    return parent_id is None and author_id != resume["user_id"]


def peer_review_parts(resume, comment):
    """Recognize saved structured reviews and leave replies in free text."""
    if not requires_review_template(resume, comment["author_id"], comment.get("parent_id")):
        return None
    return review_sections(comment["content"])
