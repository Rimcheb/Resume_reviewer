# Run and test the Flask foundation

Use the [README quick start](../README.md#quick-start) for local setup and tests.
`GET /health` confirms that Flask is responding. `GET /ready` also checks that
the database is reachable and has the expected schema. In split-service mode,
web readiness also checks the feedback service.

## Render startup

Use the Python runtime with Python 3.12 and build command
`pip install -r requirements.txt`. Set a stable random `SECRET_KEY` and a
`DATABASE_URL` for persistent Postgres in the service environment. Keep secure
cookies enabled on the HTTPS deployment. Local SQLite files on an ephemeral
filesystem are lost on restart or redeploy.

With the same environment in an operator shell, run
`python -m flask --app app init-db` once for a new, empty database. For an
existing installation, take and verify a backup before running
`python -m flask --app app upgrade-postgres` when the schema changes. Existing
SQLite data requires a separately tested transfer.

Set the Start Command to `sh scripts/start_render.sh` and the Health Check Path
to `/ready`. The script starts Gunicorn on Render's assigned `PORT`, and the
readiness check prevents an instance with missing tables from receiving traffic.
