# DB deployment: rows can get the ID of a deleted row

- **Status:** finished (2026-12-20; tested with `tests/test_db_deployment.py` and a complete DB deployment on IBM i 7.5)
- **Type:** bug (data loss)
- **Priority:** P0
- **Found:** 2026-12-20, reproduced with a complete DB deployment on an IBM i
- **Fixed in:** 4.2.1


## Current situation

Affected: tables with an identity column `GENERATED ALWAYS` which reuse deleted records (`REUSEDLT(*YES)`, the default of SQL tables), if rows are deleted and inserted between `db-prepare` and `db-cutover`.

The changes of the old table are applied by relative record number (RRN, [sync.py](../../modules/db_deployment/sync.py), `apply_batch`). If Db2 puts a new row in the place of a deleted one, the RRN belongs to another row:

| | RRN 6331 of the old table | Row in the new table |
|---|---|---|
| Copied | ID 6331, `Row 6331` | ID 6331, `Row 6331` |
| Row deleted, new row inserted | ID 200090, `new 783564` | |
| Changes applied with an `UPDATE` | | **ID 6331**, `new 783564` |

An `UPDATE` can't change a column which is generated always, so it was left out: the new row got the ID of the deleted one, and its own ID was missing.
The number of rows was right, so the cut-over didn't notice it. In the test, 75 of 717 changed rows had a wrong ID.


## Found in the same test

1. **`db-copy` failed if rows were inserted into a table with an identity column:** `Journal entry F/IT ... has been changed in a way which can't be followed`.
   Db2 writes the entry `IT` (identity value) when it reserves the next IDs. Rows and structure don't change.
   With the default `CACHE 20`, about every 20th insert writes one. So the wrong IDs could only happen unnoticed if no such entry was written between `db-prepare` and the cut-over.
2. **The old table stayed locked after the cut-over if a view depends on it:** `ALCOBJ` of a view locks the table below it. The view is created again over the new table before the locks are released, so one lock of the old table was left until the server job ended.
   Jobs which had used the old table waited about 30 seconds for it.


## Requirements

1. A row whose columns which are generated always differ from the new table is deleted and inserted again instead of updated.
2. The journal entry `F/IT` is ignored.
3. Views aren't locked on their own: the lock of the table keeps their users out too.
4. A lock which can't be released is logged as a warning.


## Acceptance criteria

- [x] Test: simulation with an identity column, rows are deleted and inserted while the table is copied. The new table equals the old one (fails without the fix).
- [x] Test: `F/IT` is ignored.
- [x] Test: the cut-over locks the table and its indexes, not the view.
- [x] Complete DB deployment on an IBM i while other jobs change the tables, see below.


## Test on an IBM i

IBM i 7.5, 2026-12-20, four runs: `db-prepare`, `db-copy`, `db-cutover` and `db-cleanup` as steps of a workflow, with two tables:

* 200,000 rows, with an index, a new index, a view, new columns and an expression;
* 50,000 rows, with descending IDs and its own journal.

Two jobs inserted, updated and deleted rows all the time, also during the swap, and compared the tables with what they had written:

* no row was wrong or missing, no ID was assigned twice;
* the longest pause of a job was below one second;
* three times a statement failed with `SQL0901` during the swap and worked when it was repeated. Programs which run during the cut-over have to expect such an error.

Not tested: tables and logical files from DDS, other releases, a remote target system, the processing service.


## Non-goals

* Finding wrong IDs in tables which have been deployed already. Compare the old table in the backup library (`B...`) with the new one: rows with the same content but another ID, for rows changed between `db-prepare` and `db-cutover`.
