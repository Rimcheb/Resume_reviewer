This is for CS162's final assignment.

# Resume Reviewer

Get honest, specific feedback on your résumé from peers who know your field, and give feedback in return.

[User-testing app](https://resume-reviewer-testing.vercel.app/)


[Write up and Analysis](https://docs.google.com/document/d/1GaK4-kPtZVnA47MxypeM9CTyszr_W4Uas1ApG-ajEgU/edit?tab=t.0#heading=h.qcmfzo2b1jwy)


[Survey](https://docs.google.com/forms/d/e/1FAIpQLSe4nhDJyu0zrM4oAXz20m8BwBwyqJhztEwccmk8yEmvaTgelQ/viewform?usp=publish-editor)

## What it does

Resume Reviewer is a free peer-review site. You post your résumé, say which field you're
targeting and what you want feedback on, and other members review it.

- **Submit** your résumé text with a target field and an optional feedback request.
- **Browse** other members' résumés, newest first, and filter by field.
- **Review** a résumé by leaving comments. Owners can reply with follow-ups.
- **Rate** feedback on your own résumé as helpful or not helpful.
- **Reputation:** each reviewer has a page showing how often their feedback was rated helpful.
- **Edit or delete** your own résumés and comments at any time.

## Docker services for the class demo

See [DOCKER.md](DOCKER.md) to run the web/login app, resume-and-feedback API,
and Postgres together with Docker Compose. It includes private setup, health
checks, a two-user verification script, and backup/recovery instructions.
The same blue UI is used locally; the Docker database is separate from the
public user-testing site.

## Flask foundation setup

See [the foundation setup and test guide](docs/FLASK_FOUNDATION.md) for local
commands and the scope of the first backend PR. The hosted demo may run a later
backend version than this foundation branch.

## Accounts branch setup

Install requirements.txt, then set a generated secret once in your shell:

```sh
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export COOKIE_SECURE=false  # local HTTP only
flask --app app init-db  # new database only
flask --app app run
```

See .env.example for configuration names; it is a reference, not an automatically
loaded configuration file. Production must supply a stable secret through the host
environment and use secure cookies over HTTPS. See the database guide for
[initial setup](docs/DATABASE_SETUP.md) and [backup and restore](docs/DATABASE_SETUP.md#backup-and-restore).
Account routes are /register, /login and /account.
