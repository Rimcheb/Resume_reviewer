# Continuous integration

The **CI** GitHub Actions workflow checks pull requests, pushes to `main`, and
manual runs from the Actions tab. After this workflow is merged, opening or
updating a PR triggers it automatically, including PRs targeting feature branches.

## Checks

- **Python tests** runs the timer and file-size controls with Node's test runner,
  installs `requirements.txt` on Python 3.12 and runs the unittest suite.
  Tests use temporary local databases. A disposable Postgres 17 service is
  also available through `TEST_POSTGRES_URL` for the Postgres-specific tests added
  by the deployment work. The app's `DATABASE_URL` stays empty so ordinary tests
  continue to use their isolated SQLite fixtures.
  The **Run browser script tests** step uses Node.js 24 to check the review
  countdown and upload controls with Node's built-in test runner.
- **Windows upload tests** runs the upload form, document parser, and worker
  resource-limit checks on Python 3.12 in a Windows virtual environment.
- **Docker build** runs after the tests pass, when the checked-out code includes
  a `Dockerfile`. It builds an image without publishing or deploying it. On
  branches with Compose, it also starts the stack, initializes a disposable
  Postgres database, and checks the web `/ready` endpoint through the published
  port. A manual run creates a two-account discussion and checks it after a
  restart, through a [second web instance](../DOCKER.md#run-two-web-instances)
  with the first stopped, and after restoring a backup into a separate project.
  Allow five minutes for the real review timer during this run.

The workflow uses a read-only GitHub token, keeps checkout credentials out of the
working copy, and does not read deployment secrets or access the live database.
The Postgres password in the workflow is only for its temporary test container.
New runs cancel older runs for the same PR or branch.

## Using the results

Open a PR's **Checks** tab, select **Python tests**, and inspect **Run browser
script tests** or **Run the test suite** for the failing check. Fix the code or
test on the same branch and push again.
The Docker job is skipped if tests fail. Green checks still require a teammate's
code review; they do not merge a PR automatically.

Repository owners can make **Python tests** a required status check in the `main`
branch rule after the first run appears. Adding this workflow alone does not
change branch protection or make checks mandatory.

## Reproduce the checks locally

Install the project requirements and use Node.js 20 or newer for the browser
scripts. To include the Postgres tests, set `TEST_POSTGRES_URL` to a disposable
Postgres database where the test account can create and drop temporary schemas.
Leave the application's `DATABASE_URL`, `FEEDBACK_API_URL` and `FEEDBACK_API_KEY`
unset. The remaining tests use temporary SQLite files.

```sh
node --test tests/browser_controls.test.cjs
python -W error::ResourceWarning -m unittest discover -s tests -v
```

To run the browser script tests locally, use Node.js 24.

```sh
node --test tests/browser_controls.test.cjs
```


When `TEST_POSTGRES_URL` is not set, the optional Postgres-specific tests skip.
On Windows the test for POSIX resource limits skips. Check the Linux run for it.

For an optional backend statement coverage report, run the Python suite under
coverage.py in the same environment. Save the data outside the checkout.

```sh
python -m pip install coverage
python -W error::ResourceWarning -m coverage run --data-file=../resume-review.coverage --source=backend -m unittest discover -s tests
python -m coverage report --data-file=../resume-review.coverage --show-missing
```

This measures the Python test process. The isolated document parser runs in a
child process, so its lines appear uncovered even when the upload tests pass.
Check `test_uploads.py` and `test_upload_isolation.py` for the parser results.
Use the Node test output for browser controls.

CI is separate from Vercel deployment and the user-testing fork's sync workflow.
