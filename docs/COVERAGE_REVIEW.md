# Reviewing test coverage

Use a clean checkout with Python 3.12 and a fresh virtual environment.
Leave deployment variables unset, including DATABASE_URL, DATABASE_PATH,
FEEDBACK_API_URL, FEEDBACK_API_KEY, VERCEL and TEST_POSTGRES_URL. Avoid loading a
deployment environment file into the shell. Start in the repository root.

```sh
python -m pip install -r requirements.txt
python -m pip install coverage==7.18.0
python -m coverage erase
python -m coverage run --source backend -m unittest discover -s tests -v
python -m coverage report -m
```

Run this in a scratch copy. The first coverage command removes existing coverage
data there. The last column of the report lists unexecuted statements. For the
optional Postgres run, set TEST_POSTGRES_URL only to an empty disposable test
server with the psycopg driver. The timestamp test creates and drops a schema.
Never use the team's deployment database for these tests.

## What the results mean

On Windows with Python 3.12.10, starting at `e94af1b` and adding the three
rollback cases, the SQLite run passed 160 tests and skipped four. Three need
Postgres and one needs POSIX limits. Backend statement coverage was 85%
(1,754 out of 2,065). Rerun the commands for the exact release commit.
Counts will change as features and tests land.

| Area | Evidence | Follow-up |
|---|---|---|
| Auth, 94% | `test_auth.py` and `test_identity.py` exercise signed-in access, CSRF, invalid credentials and identity validation. | Check uncommon redirect and malformed input paths as login changes. |
| Permissions, 100% of helper statements | `test_private_share.py` and `test_revisions.py` exercise private access and ownership across versions. | Recheck every caller when a new route is added. A helper can be correct while a route forgets to use it. |
| Ratings, 93% and storage, 86% | `test_review_rollback.py` interrupts a timed post, a rating replacement and a withdrawal after writes, before commit. Each retry uses the same session. | Storage still has other failure paths such as deleting a résumé and rotating access. Exercise those when changing the related transactions. |
| Feedback client, 65% and API, 86% | In-process storage bypasses HTTP in many tests. | Exercise the separate service, including access denial, pagination, connection failure and malformed responses. |
| Upgrade, 72% | The suite creates legacy fixtures and checks row preservation. | Run the PostgreSQL cases on a disposable server. An isolated fixture cannot establish recovery on a host. |
| Upload parser, 0% in this process | `test_uploads.py` uses an isolated parser process. Its executed statements are outside this measurement. | Keep the import, size, timeout and platform-specific resource tests. Do not weaken isolation to raise a number. |

## How to challenge the rollback tests

Run `python -m unittest discover -s tests -p test_review_rollback.py -v`.
All three cases use a different temporary directory and database, explicitly
disable the remote feedback client, remove their one-session listener and
close connections before cleanup. Run twice to check repeatability. A failed
post must retain the original start time and award no credit. A failed change
must preserve the previous score. A failed withdrawal must keep the text,
rating and credit together. Each retry must persist exactly one intended change.
