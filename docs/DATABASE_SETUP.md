# SQLite setup, backup, and restore

Follow the [README quick start](../README.md#quick-start) to set `SECRET_KEY`
and run `init-db` for a new SQLite database. Set `DATABASE_PATH` before running
the command if you want a different location from `instance/resume_reviewer.sqlite`.

`backend/models.py` defines the tables. Startup does not create them, and
`init-db` refuses a database that already has tables. To move an existing
database forward, use `upgrade-db` with a fresh backup filename.

## Backup and restore

Run this from the project directory with the app's environment. Choose a new filename for each backup.

```sh
python -m flask --app app backup-db --backup manual-backup.sqlite
```

Keep a copy off the host. The backup contains only data saved by the time it was taken.

1. Stop all app processes. Keep the current database and copy the backup to a new file.
2. Set `DATABASE_PATH` to the absolute path of the new file in both the shell and the app.
3. If the restored database needs an upgrade, run `python -m flask --app app upgrade-db --backup before-upgrade.sqlite`
   with a fresh backup filename. If rolling back the app code, use its matching pre-upgrade backup.
4. Restart the app. Check that `/ready` returns HTTP 200 and open a record you expect to find.
