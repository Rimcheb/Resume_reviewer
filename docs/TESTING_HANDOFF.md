# Setup handoff and user-testing notes

This is where we record whether someone else can follow the setup instructions,
and what people find when they try the app. These are two different checks.
Track the remaining work in [#150](https://github.com/Rimcheb/Resume_reviewer/issues/150).

## Teammate setup and recovery check

Use a fresh local checkout and fictional accounts. These shell commands are for
macOS/Linux, with Git, Python 3 and Docker installed and Docker running. Allow
time for the image download and the five-minute review timer.

```sh
git clone https://github.com/Rimcheb/Resume_reviewer.git resume-handoff
cd resume-handoff
git rev-parse HEAD
docker version
docker compose version
```

Use a new folder name if that one already exists. Keep the printed commit SHA
for the result below; a tag or the live URL alone is not enough to identify code.

1. Follow **First run** in [DOCKER.md](../DOCKER.md) from this checkout. Expect
   `web`, `feedback` and `db` to be healthy in `docker compose ps`, then open
   `http://localhost:5001`. If the port is busy, set `APP_PORT` in `.env` to an
   unused port and record the change. Do not share the generated secrets.
2. Create two fictional accounts in separate browser sessions. As A, save a
   resume. As B, open it, wait for the five-minute timer, select a line and fill
   in the review sections. As A, mark the review helpful. Keep the logins locally.
3. Run `docker compose up -d --force-recreate --wait`. Sign in again and confirm
   the same resume, review and rating remain. Record any failure, not just startup.
4. Follow **Back up and restore into another project** in DOCKER.md. Use a new
   backup filename and recovery project name. Before restoring, add an owner
   follow-up to the original discussion such as `Added after this backup`.
5. Open the recovered copy on a different port. The two accounts and original
   discussion/rating should be there; the later follow-up should be absent.
   Reopen the original: its later follow-up should still be present. Sign in
   again when switching ports because localhost cookies are shared.
6. Stop each project with `docker compose down` and, for the recovery project,
   `docker compose -p <recovery-project-name> down`. Keep the volumes and backup.
   Do not use `down -v` for a normal shutdown.

If startup fails, include `docker compose ps` and the relevant lines from
`docker compose logs --tail=30 web feedback db`. Remove passwords, connection
URLs and personal data. Do not use `init-db` to reset an existing database.

Post this on #150 or add a completed record below:

```text
Checked by / date:
Commit SHA / OS / Docker and Compose versions:
Fresh checkout and database, or reused setup:
Setup result and any step that needed help:
Two-account flow result:
Container replacement result:
Backup and separate restore result:
Original kept its later record / restored copy excluded it:
Instructions that need changing / linked PR:
```

**Independent teammate rerun: awaiting a result.** Noah's earlier technical
checks are recorded in [#124](https://github.com/Rimcheb/Resume_reviewer/pull/124).
They are not a substitute for another teammate following these instructions.

## Version reference

Record the exact commit used in each session. A local tag and the public site
may contain different code.

| Version | Commit | Change summary |
| --- | --- | --- |
| [mvp-1](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-1) | `82590cf6b753bdf082c3301f3150c82c3540f3b0` | Core accounts, resumes and peer feedback |
| [mvp-2](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-2) | `9a95784bbaf51d92b6846f634f23f4f9a8049caa` | Upload and usability improvements |
| [mvp-3](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-3) | `adb03b73edf19218b996f15a6a75debc501847c9` | Review template, timer, credits, comparison and CI |

Deployment check on December 9: the public testing branch was still at
`77a34285414f243675e7bb3be7a61bea38afc98d`, with health and readiness responding.
Its [sync run failed](https://github.com/Nomoo0603/Resume_reviewer/actions/runs/48215722483).
Do not describe that site as current main or MVP 3. Confirm the deployed commit
in the host before a new session; a healthy response does not identify its version.

## Sessions with people trying the app

Use anonymous participant labels, such as P1. Say whether each person is a team
member or an external tester. Record the actual date and commit; if an old
session's version is unknown, leave it unknown. Do not reconstruct it from a tag date.

Suggested tasks: create an account, submit a fictional resume, find another
resume, leave a review, and rate feedback as the owner. Let the person try first;
record where they needed help and any task they did not finish. If the session
ends before the review timer allows posting, record that rather than a completed review.

Copy this for each real session:

```text
Date / participant label / team member or external tester:
Observer:
URL or local setup / exact deployed commit or unknown:
Device and browser:
Tasks attempted / completed / needed help / not attempted:
What the person said or what we observed:
Issue and change made afterward (link to PR):
Retest date / commit / result, or not retested yet:
```

**No completed participant sessions have been entered in this log yet.** Add
confirmed notes from the team; do not count scripted checks or survey responses
as sessions with the finished app.

Historical lead: [#106](https://github.com/Rimcheb/Resume_reviewer/issues/106)
reports a user's request for formatting controls. The issue does not identify
the session date, tested commit or a retest result, so those details remain unknown.

## Technical evidence, kept separate

- November 30: two fictional accounts retained a resume, comment and rating
  across a Vercel redeploy. [Recorded result](https://github.com/Rimcheb/Resume_reviewer/issues/93#issuecomment-7282047557).
- December 1: local three-service setup, container recreation, API outage and
  separate database recovery were checked in [#124](https://github.com/Rimcheb/Resume_reviewer/pull/124).
- December 8: [CI for main at ca13d72](https://github.com/Rimcheb/Resume_reviewer/actions/runs/48109304748)
  passed Python tests and the Docker build. The manual-only Compose recovery
  step was skipped in this push run; it is not recovery evidence.

Keep #150 open until another teammate has recorded the handoff result and the
team has added confirmed user-session notes. The template alone does not finish
those tasks.
