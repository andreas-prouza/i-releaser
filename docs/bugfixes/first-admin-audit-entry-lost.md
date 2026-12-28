# The audit entry of the first administrator gets lost in an update

- **Status:** finished (2026-12-28, tested with `tests/test_first_admin.py`)
- **Type:** bug
- **Priority:** P3
- **Found:** 2026-12-27, in a test of an update from 4.0.0 on IBM i 7.5, reproduced


## Current situation (before)

`setup3.13.sh --admin USER` in an installation without an administrator and with a database older than the audit log (before 4.1.0) printed `sqlite3.OperationalError: no such table: audit_log` with a traceback.
The administrator was added, but the [audit log](../features/audit-log.md) had no entry of it: the setup runs before the first start of the new web app, which updates the database.


## Solution

Before the entry is written, the table of the audit log is created if it's missing. Nothing else in the database changes: the web app still makes its backup and updates it at its next start.


## Acceptance criteria

- [x] Test: setup with an old database writes the entry, prints no error and leaves the version of the database (`test_database_of_an_old_version_gets_the_audit_entry`).
