# Vercel preview

Import the group repository into Vercel using the Flask preset and repository root.
Use Python 3.12. Select the preview branch for the first deployment.
Configure the Preview environment with a pooled Postgres DATABASE_URL and a stable
random SECRET_KEY. Use a dedicated preview database and keep both values private.

Before the first preview, install requirements.txt locally, export SECRET_KEY
and DATABASE_URL for the empty preview database, and run:

    python -m flask --app app init-db

Initialization refuses existing tables. Run it once, outside the build. Subsequent
deployments reuse the database. The existing PythonAnywhere SQLite records stay
on that host. For production, plan a tested data transfer before switching users.

For an existing Postgres preview, take a database snapshot or a `pg_dump` backup
and verify it can be restored to a separate database. With the preview's
`DATABASE_URL` configured, run the following once before serving the updated code.

    python -m flask --app app upgrade-postgres

The command adds missing tables and columns in one transaction. On the first
upgrade it counts existing résumé posts and gives credit for existing peer
reviews. Running it again preserves balances and ratings.

## Before promoting a schema change

1. Agree on the rollout, write pause and rollback with the database owner. Take
   a hosted Postgres snapshot or `pg_dump` backup. Restore it into a separate
   database and rehearse `python -m flask --app app upgrade-postgres` there
   using the release code.
2. Check the schema changes included in the release. Verify the partial indexes
   `ix_resumes_share_token` and `ix_review_credits_resume_id` when those changes
   ship. For the timestamp conversion, confirm `created_at` on `resumes`,
   `comments` and `resume_revisions` is `timestamp with time zone` and preserves
   existing dates. Confirm `/ready` returns HTTP 200 with the restored database.
3. At cutover, pause writes, take a final backup and verify its restore. With
   the release code and hosted `DATABASE_URL`, run
   `python -m flask --app app upgrade-postgres` once. Repeat the schema and
   `/ready` checks before routing traffic. If a check fails, keep traffic off
   the candidate and work with the database owner to return to the previous
   compatible app and database, restoring the verified backup if needed.

## Verify the preview

Open /ready, sign in with two test accounts, submit a sample resume, and comment
from the second account. Push a change to the linked preview branch. Confirm Vercel
deploys the new commit and both users can read the same discussion. To deploy
reviewed `main` to a separate Production environment, configure that environment
with its own stable `SECRET_KEY` and Postgres `DATABASE_URL`. Use the same values
across instances of that environment so sessions and saved records survive
requests routed to a different instance.

The same Postgres settings work with the [Render startup instructions](docs/FLASK_FOUNDATION.md#render-startup).

Before sharing a preview, check it in a signed-out browser. Vercel deployment
protection may require a team login even when the build succeeds. The project
owner needs to provide an authorized share link or configure public access.
A successful build alone does not verify login or persistence.

## Check the deployed version

`/health` and `/ready` check availability. `/version` reports the deployed Git
commit separately, so an older working site is not mistaken for the latest build.
Vercel supplies `VERCEL_GIT_COMMIT_SHA` when its system environment variables are
exposed. Other hosts or CLI deployments can supply the full commit as
`APP_COMMIT_SHA`. Missing or invalid metadata reports `unknown`; it is never
inferred from health checks. Do not set a permanent commit value in project
settings: it must match each deployed build.

After deployment, use the full SHA of the branch/commit Vercel actually built:

```bash
python scripts/check_deployment.py https://your-app.vercel.app --expected-commit FULL_COMMIT_SHA
```

The optional version check fails on an old or unknown commit. Without the option,
the script retains its existing availability checks. `/version` exposes only the
commit, works without a database, and disables caching.
