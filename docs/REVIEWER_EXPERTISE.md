# Reviewer expertise (#111)

Authenticated reviewer profiles show the member's display name, selected review
fields, optional expertise bio and existing reputation summary. Names never fall
back to email addresses. Fields and experience are explicitly self-reported.
Profiles without fields or a bio have useful empty states. Only the profile owner
sees the Edit your expertise link; all writes use the authenticated session ID.

Your account retains separate display-name and field-preference controls and adds
an optional 500-character bio. A blank bio clears it. Bios are plain text, reject
unsupported control characters, and are escaped by Jinja. The form explains who
can read the bio and asks users to avoid private contact information. Fields reuse
the fixed choices and storage from PR #102; unknown submitted choices are ignored.

## Integration dependencies

PR #119 builds on the résumé revisions branch (#116), which includes direct
replies from #117. Profiles reuse the review fields from #102 and the role aliases
from #114. A reviewer who selects Software engineering also matches SWE. Other
fields remain available in the feed. The profile change adds an optional bio
and displays it alongside the reviewer’s name and fields.

## Migration

Schema version 7 adds users.review_fields when absent and users.expertise_bio,
with empty defaults. Existing users, names, résumés, revisions, comments and ratings
are preserved. The existing upgrade-db command saves a new backup before changes
and is repeatable. Stop writes during deployment. Rollback requires restoring the
backup and matching prior application code; newer writes need separate recovery.
Column checks handle databases that already received PR #102's review_fields
column despite its different earlier version number. Other storage backends need
the same account fields and update_expertise_bio operation when integrated.

## Validation

Run `python -m unittest discover -s tests -v`. The profile tests cover public-name/field/bio display, private-data exclusion, escaped markup,
forged user IDs, validation and clearing, CSRF/login protection, alias preference
prioritization, and backed-up repeatable migration from version 6. Existing field,
identity, navigation, rich-text, revision and reply tests continue to pass.

Local browser verification edited the fictional account bio and confirmed the
saved text, selected fields, public name and self-reported notice on the profile.
