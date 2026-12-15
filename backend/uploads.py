"""Run untrusted document extraction outside the web process with bounded lifetime."""

import json
import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

from backend import resume_limits

MAX_RESULT_BYTES = 8 * resume_limits.RESUME_LIMIT  # Allow space for JSON escaping and the over-limit character.
PARSE_TIMEOUT_SECONDS = 10
# Per web process; do not queue unlimited document parsers behind a busy server.
_PARSER_SLOTS = BoundedSemaphore(2)


def upload_size_label():
    """Show whole megabytes when exact and the byte count otherwise."""
    megabytes, remainder = divmod(resume_limits.MAX_UPLOAD_BYTES, 1024 * 1024)
    if remainder:
        return f"{resume_limits.MAX_UPLOAD_BYTES:,} bytes"
    return f"{megabytes} MB"


def upload_size_error():
    """Share the file limit message across browser and server checks."""
    return f"File too big. Upload something under {upload_size_label()}, or paste the text instead."


class UploadError(ValueError):
    """A recoverable import error, safe to show without internal parser details."""
    def __init__(self, message, status=400):
        """Store the message and HTTP status for an upload error."""
        super().__init__(message)
        self.status = status


def extract_upload(upload):
    """Bound input/output, isolate parser imports, and kill/reap timed-out workers."""
    suffix = Path(upload.filename).suffix.lower()
    if suffix not in ('.pdf', '.docx'):
        return None
    raw = upload.read(resume_limits.MAX_UPLOAD_BYTES + 1)
    if len(raw) > resume_limits.MAX_UPLOAD_BYTES:
        raise UploadError(upload_size_error(), 413)
    if not raw:
        return None
    if not _PARSER_SLOTS.acquire(blocking=False):
        raise UploadError('File import is busy. Try again shortly or paste your résumé text.', 503)
    try:
        python = sys.executable
        env = {'PYTHONIOENCODING': 'utf-8', 'LANG': 'C.UTF-8',
               # Vercel installs dependencies outside the system Python directory.
               'PYTHONPATH': os.pathsep.join(path for path in sys.path if path)}
        if sys.platform == 'win32':
            # Windows needs these paths to locate its runtime and system caches.
            env['SystemRoot'] = os.environ['SystemRoot']
            env['SystemDrive'] = os.environ['SystemDrive']
        if sys.platform == 'win32' and sys.prefix != sys.base_prefix:
            # Target the worker itself on timeout. Windows venvs otherwise start a launcher process.
            python = sys._base_executable
            env['__PYVENV_LAUNCHER__'] = sys.executable
        try:
            process = subprocess.Popen(
                [python, '-m', 'backend.upload_parser', suffix],
                cwd=Path(__file__).resolve().parent.parent,
                env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            raise UploadError('File import is unavailable. Try again later or paste your résumé text.', 503) from error
        try:
            output, _ = process.communicate(input=raw, timeout=PARSE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()  # Reap the child and close its pipes.
            raise UploadError('This file took too long to read. Try a simpler PDF/DOCX or paste the text.') from error
        if process.returncode != 0 or len(output) > MAX_RESULT_BYTES:
            return None
        try:
            result = json.loads(output)
        except (ValueError, UnicodeDecodeError):
            return None
        return result if result is None or isinstance(result, str) else None
    finally:
        _PARSER_SLOTS.release()
