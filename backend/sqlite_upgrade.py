"""Back up and upgrade an existing SQLite database without replacing its rows."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import DateTime, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateColumn

from backend.models import Base

SCHEMA_VERSION = 6


def backup_database(connection, backup_path):
    """Save the database to a new file; never overwrite an earlier backup."""
    destination = Path(backup_path)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.close(descriptor)
        source = connection.connection.driver_connection
        with closing(sqlite3.connect(destination)) as backup:
            source.backup(backup)
    except (OSError, sqlite3.Error):
        destination.unlink(missing_ok=True)
        raise


def existing_tables(connection):
    """Pair each model table that already exists with the inspector that found it."""
    inspector = inspect(connection)
    names = inspector.get_table_names()
    return inspector, [table for table in Base.metadata.sorted_tables if table.name in names]


def missing_indexes(connection):
    """Find model indexes on existing tables that the database does not have yet."""
    inspector, tables = existing_tables(connection)
    missing = []
    for table in tables:
        existing_names = [index["name"] for index in inspector.get_indexes(table.name)]
        for index in table.indexes:
            if index.name not in existing_names:
                missing.append(index)
    return missing


def missing_columns(connection):
    """Find model columns that existing tables do not have yet."""
    inspector, tables = existing_tables(connection)
    missing = []
    for table in tables:
        existing_names = [column["name"] for column in inspector.get_columns(table.name)]
        for column in table.columns:
            if column.name not in existing_names:
                missing.append(column)
    return missing


def add_missing_schema(connection, tables, columns, indexes):
    """Apply additive model changes and preserve existing review credits."""
    # create_all cannot add columns to existing tables, so ALTER adds each one from
    # its model definition. A new NOT NULL column therefore needs a server_default.
    Base.metadata.create_all(connection)  # create referenced tables before adding foreign keys
    for column in columns:
        definition = str(CreateColumn(column).compile(dialect=connection.dialect))
        for foreign_key in column.foreign_keys:
            target = foreign_key.column
            definition += f" REFERENCES {target.table.name}({target.name})"
        connection.exec_driver_sql(f"ALTER TABLE {column.table.name} ADD COLUMN {definition}")
    if "review_credits" not in tables:  # existing peer reviews earn their credit
        connection.exec_driver_sql(
            "INSERT INTO review_credits (reviewer_id, resume_id) SELECT DISTINCT c.author_id, c.resume_id"
            " FROM comments c JOIN resumes r ON r.id = c.resume_id WHERE c.author_id != r.user_id"
            " AND c.is_deleted = 0 AND c.parent_id IS NULL"
        )
    if any(column.name == "resumes_posted" for column in columns):  # start from what exists now
        connection.exec_driver_sql(
            "UPDATE users SET resumes_posted = (SELECT count(*) FROM resumes WHERE user_id = users.id)"
        )
    for index in indexes:
        index.create(connection)
    # Only the current version is known for older résumés.
    connection.exec_driver_sql("""
        INSERT INTO resume_revisions (resume_id, content, content_format, target_field, feedback_request)
        SELECT r.id, r.content, r.content_format, r.target_field, r.feedback_request
        FROM resumes AS r
        WHERE NOT EXISTS (SELECT 1 FROM resume_revisions AS v WHERE v.resume_id = r.id)
    """)


def postgres_timestamp_upgrades(connection):
    """Identify legacy timestamp columns that need conversion."""
    inspector = inspect(connection)
    legacy_tables = []
    for table in ("resumes", "comments", "resume_revisions"):
        columns = {column["name"]: column["type"] for column in inspector.get_columns(table)}
        created_at = columns["created_at"]
        if not (isinstance(created_at, DateTime) and created_at.timezone):
            legacy_tables.append(table)
    return legacy_tables


def upgrade_postgres_timestamps(connection):
    """Keep historical instants while converting the old text columns."""
    tables = postgres_timestamp_upgrades(connection)
    if not tables:
        return
    # Text copied from SQLite has no offset and already represents UTC.
    connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    for table in tables:
        connection.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN created_at DROP DEFAULT")
        connection.exec_driver_sql(
            f"ALTER TABLE {table} ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE"
            " USING created_at::timestamp with time zone"
        )
        connection.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP")


@click.command("upgrade-postgres")
@with_appcontext
def upgrade_postgres_command():
    """Upgrade an existing Postgres database after the operator has backed it up."""
    engine = current_app.extensions["database_engine"]
    with engine.begin() as connection:
        tables = inspect(connection).get_table_names()
        if not all(name in tables for name in ("users", "resumes", "comments", "comment_ratings")):
            raise click.ClickException("Expected an existing Resume Reviewer database. Use init-db for a new database.")
        connection.exec_driver_sql("LOCK TABLE users, resumes, comments, comment_ratings IN SHARE ROW EXCLUSIVE MODE")
        tables = inspect(connection).get_table_names()
        add_missing_schema(connection, tables, missing_columns(connection), missing_indexes(connection))
        upgrade_postgres_timestamps(connection)
    click.echo("Postgres schema is up to date.")


def upgrade_db(backup_path):
    """Back up once, then add missing tables, columns and indexes atomically."""
    if not Path(current_app.config["DATABASE"]).is_file():
        raise click.ClickException("Database does not exist. Use init-db for first setup.")
    engine = current_app.extensions["database_engine"]
    with engine.begin() as connection:
        version = connection.exec_driver_sql("PRAGMA user_version").scalar()
        if version > SCHEMA_VERSION:
            raise click.ClickException("Database is newer than this app. Use the matching app version.")
        tables = inspect(connection).get_table_names()
        if not all(table in tables for table in ("users", "resumes", "comments")):
            raise click.ClickException("Expected the existing users, resumes, and comments tables.")
        columns = missing_columns(connection)
        indexes = missing_indexes(connection)
        new_tables = [table for table in Base.metadata.sorted_tables if table.name not in tables]
        if not columns and not indexes and not new_tables and version == SCHEMA_VERSION:
            return False

        backup_database(connection, backup_path)
        add_missing_schema(connection, tables, columns, indexes)
        connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return True


@click.command("upgrade-db")
@click.option("--backup", required=True, type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def upgrade_db_command(backup):
    """Upgrade an existing database after saving it to a new backup file."""
    try:
        changed = upgrade_db(backup)
    except (OSError, sqlite3.Error, SQLAlchemyError) as error:
        raise click.ClickException(
            "Upgrade failed; database changes were rolled back. Check the backup path and schema."
        ) from error
    if changed:
        click.echo(f"Database upgraded. Original data backed up to {backup}.")
    else:
        click.echo("Database is already up to date. Nothing was changed.")


@click.command("backup-db")
@click.option("--backup", required=True, type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def backup_db_command(backup):
    """Make a consistent SQLite snapshot in a new file without changing the source."""
    if not Path(current_app.config["DATABASE"]).is_file():
        raise click.ClickException("Database does not exist.")
    try:
        with current_app.extensions["database_engine"].connect() as connection:
            backup_database(connection, backup)
    except (OSError, sqlite3.Error, SQLAlchemyError) as error:
        raise click.ClickException("Backup failed. Use a new path in an existing writable folder.") from error
    click.echo(f"Database backed up to {backup}.")
