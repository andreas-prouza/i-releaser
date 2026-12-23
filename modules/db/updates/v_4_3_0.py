import logging
import sqlite3

from modules.db import app_sqlite



def add_rollback_of():
    """The deployment which a rollback rolls back (docs/features/object-events.md, requirement 5). Existing deployments: NULL."""

    logging.info("Adding column rollback_of to meta_files if not exists...")

    with app_sqlite.get_db_connection() as conn:
        try:
            conn.execute("ALTER TABLE meta_files ADD COLUMN rollback_of INTEGER")
            conn.commit()

        except sqlite3.OperationalError as e:
            if "duplicate column name" not in str(e).lower():
                raise e
            logging.warning(f"Could not add column rollback_of: {e}")
