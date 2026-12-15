# Trying the two services on separate hosts

Proposal for [#134](https://github.com/Rimcheb/Resume_reviewer/issues/134).
The candidate needs two **new** Vercel projects, both using the Flask preset
at this repository's root, and a dedicated persistent Postgres test database.
The deployment owner must confirm plan eligibility, project capacity, database
cost and access before creating anything. Leave the
[existing test site](https://resume-reviewer-testing.vercel.app/login)
and its database in place throughout this trial.

## Build and cost checks

Vercel runs a [Flask app](https://vercel.com/docs/frameworks/backend/flask)
as one function. Each project can use the same reviewed commit and select
one app through its environment. [Container functions](https://vercel.com/kb/guide/does-vercel-support-docker-deployments)
are available in beta. The [Compose stack](../DOCKER.md) is for local use.
This proposal uses the existing Python entry point without container deployment.

As checked December 14, 2026, [Hobby](https://vercel.com/docs/plans/hobby)
has a five-minute function duration ceiling. The
[function limits](https://vercel.com/docs/functions/limitations) include
a 4.5 MB default request limit and a 4.5 MB limit on ordinary responses.
Keep the app's 2 MiB file limit. Check the Python parser and both PDF and
DOCX imports on the actual host. The review timer spans different requests.
The web client times out after five seconds waiting for feedback. Test cold
starts. Stop if the candidate would require payment or broader permissions.

## Operator checklist

1. Record the reviewed commit. The existing testing fork uses
   [deploy/user-testing](https://github.com/Nomoo0603/Resume_reviewer/blob/ae39821acd1f6801d5c32b5b397b16de2af56520/.github/workflows/sync-team-main.yml).
   That workflow supports manual and scheduled syncs and pushes checked
   changes to its connected branch. The two new projects need their own
   branch and access settings. For each, record the chosen branch, whether
   pushes trigger previews or production, and who promotes a build. Check
   [Vercel environments](https://vercel.com/docs/deployments/environments).
   Do not give unreviewed preview code database access or service secrets.
2. Follow the approved deployment plan and the
   [Postgres instructions](../VERCEL.md). Use a new empty database for
   testing. Before any shared-data change, verify a backup restores into a
   separate database, compare accounts, posts, reviews, ratings and credits,
   and agree on a rollback point. Keep initialization and upgrades outside
   the build. Never initialize the existing testing database again.
3. In each project's server settings set an encrypted, pooled Postgres
   `DATABASE_URL` for that same test database and a matching random
   `FEEDBACK_API_KEY`. Use independent secrets for different environments.
   The feedback project needs `RESUME_SERVICE=feedback`, with
   `FEEDBACK_API_URL` unset. Check that `/health` identifies feedback,
   `/ready` returns 200 and unauthenticated `/api/resumes` returns 401.
4. Set `RESUME_SERVICE=web`, an independent stable `SECRET_KEY`, secure
   cookies and `FEEDBACK_API_URL` to the feedback project's trusted HTTPS
   origin, without a path or redirects. Confirm the web service can reach
   the API without an interactive deployment login. Only the web service
   sends a bearer key and session identity. Never put keys in a browser.
   Without a URL, the web app stays combined, so check for actual API traffic.
5. Run the [version check](../VERCEL.md#check-the-deployed-version) on web
   with its deployed SHA. Check the API SHA in the host's deployment record.
   Run the [two-account exercise](TESTING_HANDOFF.md) against this candidate.
   Verify a private résumé stays hidden, an unrelated account cannot rate it,
   and the review and rating survive a redeploy. Test API downtime only in
   the isolated candidate. Expect a useful 503, then recovery. Check that
   host logs omit secrets, full private paths and user content.
6. Save the two URLs, branch, deployment IDs, SHAs, test date, results and
   outstanding limits. If any check fails, keep the existing link and
   return the candidate to the previous compatible app pair. Never restore
   over newer writes. The operator must reconcile them before any cutover.

## Local verification

Run `python -m unittest discover -s tests -v -k test_host_entry -k test_deployment_version -k test_feedback_client -k test_feedback_api`
from the root with requirements installed. These tests cover app selection,
rejected configuration, authenticated operations and the unavailable-service
message. A real hosted trial is still required before closing #134.
