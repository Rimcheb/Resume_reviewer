"""Initialize an empty Docker database, or leave a compatible database alone."""

from sqlalchemy import inspect
from backend.feedback_api import create_app
from backend import database, sqlite_storage


def main():
    """Initialize empty feedback storage and leave a ready database intact."""
    app = create_app()
    with app.app_context():
        if database.is_ready():
            print('Existing database is ready; nothing changed.')
        elif inspect(app.extensions['database_engine']).get_table_names():
            raise SystemExit('Database has an older or incomplete schema. Back it up and review the migration; nothing changed.')
        else:
            sqlite_storage.init_db()
            print('Empty database initialized.')


if __name__ == '__main__':
    main()
