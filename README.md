# Resume Reviewer

Get honest, specific feedback on your résumé from peers who know your field, and give feedback in return.

**Live app:** https://resume-reviewer-testing.vercel.app/login

Built for the CS162 final project by
[@Rimcheb](https://github.com/Rimcheb),
[@aluashas](https://github.com/aluashas),
[@Khalifa535](https://github.com/Khalifa535),
[@Gentle-mann](https://github.com/Gentle-mann),
[@Nomoo0603](https://github.com/Nomoo0603) and
[@amireness](https://github.com/amireness).

[Write-up and analysis](https://docs.google.com/document/d/1GaK4-kPtZVnA47MxypeM9CTyszr_W4Uas1ApG-ajEgU/edit?tab=t.0#heading=h.qcmfzo2b1jwy) ·
[User survey](https://docs.google.com/forms/d/e/1FAIpQLSe4nhDJyu0zrM4oAXz20m8BwBwyqJhztEwccmk8yEmvaTgelQ/viewform?usp=publish-editor) ·
[Project plan](docs/PROJECT_PLAN.md)

## Quick start

You need **Python 3.12 or newer**. From the project folder:

**macOS / Linux**

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')" COOKIE_SECURE=false
flask --app app init-db && flask --app app run --port 5001
```

**Windows (PowerShell)**

```powershell
python -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements.txt
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"; $env:COOKIE_SECURE = "false"
.venv\Scripts\python.exe -m flask --app app init-db
.venv\Scripts\python.exe -m flask --app app run --port 5001
```

Then open **http://127.0.0.1:5001/register** and register an account.

- `init-db` is only needed the first time. It creates `instance/resume_reviewer.sqlite` and refuses to reinitialize a database that already has tables.
- In a new terminal, set `SECRET_KEY` and `COOKIE_SECURE=false` again. On macOS/Linux, activate `.venv`. On Windows, use `.venv\Scripts\python.exe -m flask` for Flask commands.
- `COOKIE_SECURE=false` is for local `http://` only. Keep the default (secure cookies) on a real HTTPS host.
- See [.env.example](.env.example) for all settings, including `DATABASE_PATH`.

### Optional fictional data for local rehearsal

Start from a **new, disposable local SQLite database** with no deployment
settings. Follow Quick start through `init-db`, then run the following before
starting the server. Use the same Python interpreter and environment throughout.

```sh
python -m flask --app app seed-demo
```

Sign in as `jordan@example.com`, `casey@example.com` or `sam@example.com`
with the public example password `fictional-demo-only`. Each account has a
résumé, a peer review, a follow-up and a rating. These fictional examples
are for local rehearsal only. Never expose this database on a public host.

Repeating the command skips existing demo accounts. It refuses non-demo
accounts, including matching addresses with a different password, Postgres and
split-service configurations. Use a separate fresh folder if you need a blank
signup flow. Keep existing databases intact.

### Or run it with Docker

With Docker Desktop running, the app, a feedback API and a Postgres database start as three
services. See [DOCKER.md](DOCKER.md) for first-run setup, backup and restore.

## What it does

Resume Reviewer is a free peer-review site. You post your résumé, say which field you're
targeting and what you want feedback on, and other members review it.

- **Submit** your résumé by pasting text or uploading a **PDF or Word** file, choose a target field from a list, and add an optional feedback request.
- **Privacy:** email addresses and phone numbers are hidden automatically.
- **Browse** other members' résumés, newest first, and filter by field. Your own submissions are marked **Your résumé**.
- **Review** with a template to fill in. A review takes at least 5 minutes, with a 15-minute target, and owners can reply with follow-ups.
- **Give a review to get a review:** your first résumé is free; each résumé you review for someone else lets you post one more.
- **Compare** all reviews of a résumé side by side, and mark which tips you actually used.
- **Rate** feedback on your own résumé. Each reviewer's page shows how helpful and specific their feedback was, once they have 3 rated reviews.
- **Edit or delete** your own résumés and comments at any time.

## Run the tests

```sh
python -m unittest discover -s tests -v
```

The same tests run automatically on every pull request (see [docs/CI.md](docs/CI.md)).

For teammate setup/recovery checks and notes from people trying the app, use the
[testing handoff and version log](docs/TESTING_HANDOFF.md).

## Versions

Each MVP is tagged in GitHub:

| Tag | Date | Highlights |
|---|---|---|
| [`mvp-1`](https://github.com/Rimcheb/Resume_reviewer/releases/tag/mvp-1) | Nov 26 | Accounts, submission, browsing, comments, edit/delete, ratings and reputation |
| [`mvp-2`](https://github.com/Rimcheb/Resume_reviewer/releases/tag/mvp-2) | Nov 29 | PDF/Word upload, accessibility and mobile improvements |
| [`mvp-3`](https://github.com/Rimcheb/Resume_reviewer/releases/tag/mvp-3) | Dec 5 | Review template, timer, credits, side-by-side comparison, navigation, CI |

## Operations

Run these from the project folder with the same environment as the app.

- **Back up** the database (choose a new filename each time):
  ```sh
  flask --app app backup-db --backup manual-backup.sqlite
  ```
- **Upgrade** an existing database after pulling new code (saves a backup to the file you name first):
  ```sh
  flask --app app upgrade-db --backup before-upgrade.sqlite
  ```
- Restore steps and more details: [docs/DATABASE_SETUP.md](docs/DATABASE_SETUP.md).
- For Vercel deployment, see [VERCEL.md](VERCEL.md).

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request: one branch and PR per
change, at least one approval before merging, and every review comment addressed.
