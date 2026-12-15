# Review claims

This integrates the 48-hour review work from [Rim's PR #104](https://github.com/Rimcheb/Resume_reviewer/pull/104)
with reviewed revisions, replies, privacy controls and the shared database.
The original work targeted a feature branch. The separate timer change in
[#193](https://github.com/Rimcheb/Resume_reviewer/pull/193) owns duplicate-submission handling.

| Service | Methods | Path | Purpose | Allowed | Denied or missing |
|---|---|---|---|---|---|
| Web | POST | `/resumes/<int:resume_id>/claim` | Reserve review for 48 hours | Signed-in non-owner with current access, CSRF and no active claim | 302 signed out, 303 with a message if either claim limit is reached, 400 form, 403 owner, 404 unavailable, 413 too large, 503 retry |

A claim hides a résumé from other reviewers in Browse. It remains visible
to its owner and claimant. Existing authorized viewers can still open the
page and comment. A private résumé never enters Browse. Claiming alone
grants no private access. The API uses the authenticated member for filtering.

An expired claim stops hiding the résumé immediately. The feed, detail and
reviewer pages evaluate the UTC deadline without changing claims on reads.
Each résumé and each reviewer can have one active claim at a time. When a
reviewer claims a résumé, the write retires any expired claim for the reviewer
or résumé before saving the new one. Partial unique indexes enforce both
limits even when requests arrive together. Finishing a claim or letting
it expire frees the reviewer to claim another résumé.
Only the claimant's timed review can finish a claim. Replies cannot. A review
posted exactly at the deadline counts as on time. The percentage appears
after three finished or missed claims. Deleting a résumé removes its claims.

## Checks before considering release

- This change needs a new `review_claims` table and partial unique indexes.
  Keep it out of the frozen release unless the team approves the feature,
  schema, privacy behavior and rollback plan. Do not mix application versions
  on one database. Existing environments require an operator-managed backup,
  restore test and schema update before serving this code.
- Run `python -m unittest discover -s tests -v -k test_review_deadline -k test_claim_postgres`.
  PostgreSQL requires a disposable TEST_POSTGRES_URL. The test creates and
  drops its own schema. Never point it at a shared deployment.
- Try three fictional accounts. Claim an owner's résumé from the second
  account and confirm the third stops seeing it. Complete the timed review,
  check the profile and inspect the reviewed version. Verify a competing
  claim, an expired claim and a failed transaction in the tests.
