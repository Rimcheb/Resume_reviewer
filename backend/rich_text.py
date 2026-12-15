"""Sanitize supported résumé formatting and distinguish it from legacy text."""

import html
from html.parser import HTMLParser
import re
import unicodedata
import nh3
from markupsafe import Markup, escape

from backend import resume_limits

HTML_LIMIT = 100000
TAGS = {'p', 'br', 'strong', 'b', 'em', 'i', 'u', 'h1', 'h2', 'h3', 'ul', 'ol', 'li', 'span'}
SIZE_CLASSES = {'ql-size-small', 'ql-size-large', 'ql-size-huge'}


class TextContent(HTMLParser):
    """Collect text for empty-content and visible-length validation."""
    def __init__(self):
        """Initialize an HTML parser that collects decoded text fragments."""
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        """Save a text fragment in the order it appeared in the HTML."""
        self.parts.append(data)


def sanitize_html(value):
    """Keep structural formatting and preset Quill size classes only."""
    return nh3.clean(value, tags=TAGS, attributes={},
                     allowed_classes={'span': SIZE_CLASSES},
                     clean_content_tags={'script', 'style', 'iframe', 'object', 'svg', 'math', 'template'},
                     link_rel=None)


def formatted_lines(value):
    """Number visible paragraphs and line breaks without counting HTML tags."""
    cleaned = sanitize_html(value)
    separated = re.sub(r"<br\s*/?>|</(?:p|h[1-3]|li)>", "\n", cleaned)
    return html.unescape(re.sub(r"<[^>]+>", "", separated)).splitlines() or [""]


def text_length_error():
    """Describe the allowed visible length for plain and formatted résumés."""
    return f'Enter resume text with 1 to {resume_limits.RESUME_LIMIT:,} characters.'


def prepare_content(value, content_format):
    """Validate format/size and return a safe storage representation."""
    if content_format not in ('plain', 'html'):
        raise ValueError('Unsupported résumé format.')
    if content_format == 'plain':
        if not value.strip() or len(value) > resume_limits.RESUME_LIMIT:
            raise ValueError(text_length_error())
        return value
    if len(value) > HTML_LIMIT:
        raise ValueError('Formatted résumé is too large.')
    cleaned = sanitize_html(value)
    parser = TextContent()
    parser.feed(cleaned)
    text = ''.join(parser.parts)
    meaningful = ''.join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith('C'))
    if not meaningful or len(text) > resume_limits.RESUME_LIMIT or len(cleaned) > HTML_LIMIT:
        raise ValueError(text_length_error())
    return cleaned


def redact_formatted(cleaned, pattern, replacement):
    """Apply a contact pattern to visible text while keeping its sanitized tags in place."""
    # The sanitizer permits only known tags and preset classes. Literal angle
    # brackets in the user's text are escaped, so tags and text alternate here.
    parts = re.split(r'(<[^>]+>)', cleaned)
    visible = []
    text_ranges = []
    for index, part in enumerate(parts):
        if index % 2 == 0:
            start = len(visible)
            visible.extend(html.unescape(part))
            text_ranges.append((index, start, len(visible)))
        elif part.strip('</>') in ('p', 'br', 'h1', 'h2', 'h3', 'ul', 'ol', 'li'):
            visible.append('\n')

    # Keep every character's position until all matches have been replaced.
    # A contact split by inline formatting gets one marker, in its first text node.
    for match in pattern.finditer(''.join(visible)):
        start, end = match.span()
        visible[start] = replacement
        for position in range(start + 1, end):
            visible[position] = ''
    for index, start, end in text_ranges:
        parts[index] = html.escape(''.join(visible[start:end]), quote=False)
    return ''.join(parts)


def render_content(value, content_format):
    """Mark only sanitized HTML safe; plain text always remains escaped."""
    return Markup(sanitize_html(value)) if content_format == 'html' else escape(value)
