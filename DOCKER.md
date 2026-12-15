# Local app with three services

The class demo uses the existing Flask/Python code in three cooperating services:

| Service | Responsibility | Connections |
| --- | --- | --- |
| `web` | Pages, signup/login, sessions and PDF/DOCX import review | Accounts in Postgres; resume/feedback operations through HTTP to `feedback` |
| `feedback` | JSON API for resumes, comments, helpfulness ratings and ownership checks | Postgres |
| `db` | Postgres 17 and a persistent named volume | Internal Docker network only |

The Compose stack uses PostgreSQL. For a local test with separate web and
feedback processes on the same machine, both must use the same SQLite file.
When `FEEDBACK_API_URL` is set, the web app enables write-ahead logging on
its first SQLite connection. This lets the service finish a write while the
web request still reads the account. Keep the database on a local disk and
use the app's backup command to include committed changes.

The browser only connects to `web`. `feedback` is a separate Flask process with
its own routes and no login pages. It checks a private service key and the user
identity supplied by the authenticated web service, then repeats validation and
ownership checks. The browser cannot choose the API's user ID. Both Python
services share the existing database schema to keep this class version small:
this is a service split, not a separate database per service. No new frontend
framework, message broker or Kubernetes is involved.

## First run

For a teammate checking the instructions from a fresh checkout, use the
[setup and recovery handoff](docs/TESTING_HANDOFF.md). Record the commit and
results there or on issue #150 so we know someone else could repeat the steps.

Start Docker Desktop. From the repository root:

```sh
python3 scripts/setup_docker_env.py
docker compose build
docker compose up -d --wait db
docker compose run --rm --no-deps feedback python -m scripts.initialize_services
docker compose up -d --wait
```

Open http://localhost:5001 and create an account. To use another port, put
`APP_PORT=5003` in `.env` before starting. The setup script generates missing
`SECRET_KEY`, `FEEDBACK_API_KEY` and `POSTGRES_PASSWORD` values privately and
preserves existing ones. Keep `.env` on your computer and keep the same values
when restarting. It is excluded from Git and Docker images. Empty settings are
rejected by Compose. Generated passwords are URL-safe; keep that format if you
choose a replacement before initializing the database.

Initialization creates tables only in an empty database. It leaves a compatible
existing database alone and refuses to modify an incompatible one. The Docker
Postgres database is separate from the public Vercel database and older SQLite
volumes; their accounts are not copied automatically.

For later starts and code updates:

```sh
docker compose up -d --build --wait
docker compose ps
```

The app connects to services by their Compose names (`feedback` and `db`).
Health checks make Compose wait for dependencies to be ready. See Docker's
[startup documentation](https://docs.docker.com/compose/how-tos/startup-order/)
and [networking documentation](https://docs.docker.com/compose/how-tos/networking/).

A manual run of the GitHub CI workflow also exercises the two-account flow, recreates the containers, and opens the same discussion from a backup restored into a separate Compose project.

## Demonstrate that the services work together

1. Register two fictional accounts. Submit a resume as one user, comment as the
   other, and rate the comment as the owner. Check PDF/DOCX import review too.
2. Run `docker compose logs --tail=30 web feedback`. The web calls the JSON API;
   it does not write resume/feedback records directly in this mode.
3. Run `docker compose up -d --force-recreate --wait`. Sign in again and reopen
   the same discussion. Accounts, resume, comment and rating should remain.
4. Run `docker compose stop feedback`. `/health` still responds on the web
   service, but `/ready` returns 503 and resume pages show a temporary-unavailable
   message. Login/account pages remain available. `docker compose up -d --wait`
   brings the feedback service back.

Only web port 5001 is exposed, bound to localhost. The API and database have no
host ports. CSRF protection remains enabled on web forms. API requests use the
private service key rather than browser cookies. Never expose this internal HTTP
API publicly or use this Compose file as a public production deployment.

You can also run the repeatable two-user check (the state file contains only
fictional test credentials; keep it private and outside Git):

```sh
python3 scripts/check_services.py create --state /tmp/resume-services-test.json
docker compose up -d --force-recreate --wait
python3 scripts/check_services.py verify --state /tmp/resume-services-test.json
```

Use a new state filename for a new test run. Add `--url http://localhost:5002`
to `verify` when checking the restored copy.

The two-account check waits five minutes for the review timer.

## Run two web instances

Start Docker Desktop and use a checkout with the `.env` from [First run](#first-run).
Use an unused project name and two free ports. Both web instances run the same
built image and share one feedback service and the project's own Postgres volume.

```sh
(
  set -e
  export COMPOSE_PROJECT_NAME=resume-two-web APP_PORT=5011
  docker compose build
  docker compose up -d --wait db
  docker compose run --rm --no-deps feedback python -m scripts.initialize_services
  docker compose up -d --wait
  echo "Primary web container: $(docker compose ps -q web)"
  docker compose run --detach --rm --no-deps --pull never --name resume-two-web-extra \
    --publish 127.0.0.1:5012:10000 web
  curl -fsS http://127.0.0.1:5011/ready
  curl -fsS --retry 20 --retry-all-errors --retry-delay 1 http://127.0.0.1:5012/ready
)
```

In one browser, sign in and submit a fictional résumé at http://127.0.0.1:5011.
Open the same résumé path on port 5012. You should still be signed in. Edit the
résumé on 5012 and reload it on 5011 to see the change. Use the primary container ID printed above
with `docker stop <primary-id>` and reload on 5012 again. The second
instance can still serve the account and saved résumé. Finish with
`docker stop resume-two-web-extra` and `docker compose -p resume-two-web down`.

A manual CI run also stops the first web instance and verifies the saved
discussion through the second one before testing a backup restore.

Both instances use the same `SECRET_KEY` to read the browser's signed session
cookie, which applies to the hostname on either port. Accounts, résumés, reviews
and timers live in the project's Postgres volume. Initialize the shared schema
once. For a schema change, back up the database and run
`python -m flask --app app upgrade-postgres` once before routing traffic to the
new release.

On a second host, run the same web image with the same stable `SECRET_KEY`.
Point `DATABASE_URL` and `FEEDBACK_API_URL` at private addresses reachable from
both hosts. The Compose names `db` and `feedback` resolve on this project's
network. Give each web instance the feedback service's `FEEDBACK_API_KEY`.
A load balancer can serve one HTTPS hostname and send requests only to instances
whose `/ready` returns 200. This probe checks the database schema and access to
the feedback API. Enable secure cookies with `COOKIE_SECURE=true`. The shared
Postgres and feedback services still determine how much load the system can handle.

## Back up and restore into another project

Create a backup outside the volume; use a fresh filename each time:

```sh
mkdir -p backups
(umask 077; set -C; docker compose exec -T db pg_dump -U resume -d resume_reviewer --format=custom > backups/before-recovery.dump)
```

If `pg_dump` fails, do not use the resulting incomplete file. Stop before restoring
and make a successful new backup. `backups/` is excluded from Git and the image.
For recovery, choose a new project name. This creates a separate named volume and
keeps the original database intact:

```sh
docker compose -p resume-services-recovery up -d --wait db
docker compose -p resume-services-recovery exec -T db pg_restore -U resume -d resume_reviewer --exit-on-error --single-transaction < backups/before-recovery.dump
docker compose -p resume-services-recovery run --build --rm --no-deps web python -m flask --app app upgrade-postgres
APP_PORT=5002 docker compose -p resume-services-recovery up -d --wait
```

The upgrade command runs against the restored copy before the app starts. Verify the saved discussion there before upgrading the original project.

Do not initialize the recovery schema first. Restore into the fresh empty database;
restoring over existing tables will fail and roll back. Open http://localhost:5002,
log in as each test user, and check the saved resume/comment/rating. A change made
on the original after the backup should remain only on the original. Cookies are
shared across localhost ports, so log in again when switching between the copies.

Stop a project with `docker compose down` (or add the recovery `-p` name). This
retains its data volume. **`down -v` deletes the database volume.** Do not use it
for normal restarts or recovery checks. This backup is Postgres-specific; keep
older SQLite backups and volumes separate.

## Existing Vercel deployment

When `FEEDBACK_API_URL` is absent, the app retains its existing single-process
behavior for Vercel and ordinary local runs. The public testing link is unchanged.
This PR adds the local class service demo; it does not move the live site into
Docker or change its database. The blue UI and import review are included here.
