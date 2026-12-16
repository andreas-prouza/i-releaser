import json
import logging
import sqlite3

from modules.db import app_sqlite, compression, search_text



def add_search_text():
    """
    Search of deployments (docs/features/mcp-server.md#search-of-deployments): the values of the custom data as plain text,
    because the custom data is compressed. Filled for all deployments, so it can be repeated.
    """

    logging.info("Adding column search_text to meta_files if not exists...")

    with app_sqlite.get_db_connection() as conn:
        try:
            conn.execute("ALTER TABLE meta_files ADD COLUMN search_text TEXT")

        except sqlite3.OperationalError as e:
            if "duplicate column name" not in str(e).lower():
                raise e
            logging.warning(f"Could not add column search_text: {e}")

        c = conn.cursor()
        rows = c.execute("SELECT id, custom_data FROM meta_files WHERE custom_data IS NOT NULL").fetchall()
        changes = []

        for row in rows:
            try:
                custom_data = json.loads(compression.decompress_field(row['custom_data']))
            except ValueError as e:
                # The deployment stays as it is, only it isn't found by the search
                logging.warning(f"Custom data of deployment {row['id']} is no JSON, no search text: {e}")
                continue
            changes.append((search_text.get_search_text(custom_data), row['id']))

        c.executemany("UPDATE meta_files SET search_text = ? WHERE id = ?", changes)
        conn.commit()

    logging.info(f"Search text of {len(changes)} deployments written")
