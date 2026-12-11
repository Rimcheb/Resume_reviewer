# Feedback backend integration

This change connects reviewer profiles, versioned feedback and replies to the upload-review flow on main. Imported text opens as an editable
plain-text draft. Failed imports keep plain or HTML drafts in their original format. An unknown format falls back to plain text. Only confirmed saves
create résumé revision snapshots.

## Parser resource boundaries inherited from main

Document extraction runs in a fresh subprocess. Input arrives through stdin and
only a bounded JSON text result comes back. The process receives neither the app's
credential environment nor the user's original filename. It cannot access the app
through a passed database/session handle. This is resource containment, not an OS
security sandbox: the child still runs under the service account.

Each web process permits two active parser children and rejects extra imports
with a retryable busy response. A child has a ten-second wall-clock deadline and
a five-second CPU limit. Timed-out children are killed and reaped. Windows applies
the CPU limit and a 512 MiB per-process memory limit with a job object. Linux caps
address space at 512 MiB. Darwin rejects DATA/AS limit changes, so macOS development
uses CPU/time/input/page/decompression limits without a hard memory cap. Validate
actual Linux-host limits and aggregate worker counts before deployment.

The existing two-MiB file limit, ten-page PDF limit, per-page decoded stream bound,
ten-MiB DOCX expansion limit and 20,000-character text limit remain. Parser output
is bounded. The parent handles unavailable workers, malformed results and parser
crashes without publishing or losing the existing draft. The existing parser uses pypdf 7.1.0
and python-docx 1.2.0; the real-file tests run against those pinned versions.

## Validation

Run `python -m unittest discover -s tests -v` for the integrated feature tests,
worker timeout, cleanup, capacity and protocol checks,
platform-limit checks, a complete backed-up schema-v2-to-v7 upgrade preserving
ratings and unknown old comment history, and HTML-to-imported-plain replacement
with a snapshot created only on confirmed save. The integration uses schema version 7.

See [the preview guide](RESUME_PREVIEW.md) for editing and confirming a draft.
