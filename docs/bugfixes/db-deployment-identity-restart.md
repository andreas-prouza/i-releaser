# DB deployment: the restart of identity columns can assign wrong IDs

- **Status:** finished (2026-12-20; tested with `tests/test_db_deployment.py` and on IBM i 7.5)
- **Type:** bug
- **Priority:** P2
- **Found:** 2026-12-20, code review
- **Fixed in:** 4.2.1


## Current situation

The new table gets the rows with their existing IDs. Its identity counter doesn't notice that, so the cut-over restarts it
([cutover.py](../../modules/db_deployment/cutover.py), `finish_new_table`):

```sql
ALTER TABLE <new table> ALTER COLUMN ID RESTART WITH <MAX(ID) + 1>
```

`MAX(ID)` only knows the rows which still exist, and `+ 1` is only right for ascending columns with an increment of 1:

| Case | Example | Result after the cut-over |
|---|---|---|
| The rows with the highest IDs were deleted | Counter at 5000, highest existing ID 4711 | 4712 to 4999 are assigned a second time |
| All rows were deleted | Counter at 5000, table empty | No restart: the IDs start again at the start value of the new table |
| Negative increment | `START WITH -1 INCREMENT BY -1`, IDs -1 to -100 | Restart with 0. The next IDs are 0, -1, -2, …: duplicate key, or duplicate IDs without a unique key |
| Increment other than 1 | `INCREMENT BY 10`, highest ID 4710 | Continues with 4711, 4721, … instead of 4720, 4730, … |

A reused ID gives no error. Other tables, logs or external systems which still contain the ID of a deleted row then point to the wrong row.


## Requirements

1. If the column is an identity column in the old table too and its values are copied unchanged, the new table continues with the next value of the **old table's counter** (`NEXT_IDENTITY_VALUE` in `QSYS2.SYSPARTITIONSTAT`), also if the table is empty. Skipped IDs are accepted, reused ones aren't.
2. The value is read while the old table is locked, after the last changes have been applied.
3. The restart value never collides with existing rows: if the counter is behind them (e.g. IDs inserted with `OVERRIDING SYSTEM VALUE`), continue after the last existing ID.
4. If there is no usable counter (the column wasn't an identity column before, or it gets its values from an expression), continue after the last existing ID.
5. "After the last existing ID" takes the increment of the new table into account: `MAX + increment` if it's positive, `MIN + increment` if it's negative.
6. The log shows the restart value and where it comes from (counter or existing IDs).
7. `db-prepare` fails, before any data is copied, if an identity column of the new table
   * has an increment with a different sign than in the old table (only if the counter of the old table is used, see 1), or
   * is defined with `CYCLE`, or
   * doesn't allow the current counter of the old table (`MINVALUE`/`MAXVALUE`; only if this counter is used, see 1).
8. The cut-over fails before the swap if the restart value is outside `MINVALUE`/`MAXVALUE` of the new table.
9. `docs/db-deployment.md` describes the new behavior.


## Acceptance criteria

- [x] Test: highest rows deleted, the restart value is the one of the old counter.
- [x] Test: empty old table, the restart value is the one of the old counter.
- [x] Test: counter behind the existing IDs, the restart value is after the last existing ID.
- [x] Test: negative increment and increment other than 1.
- [x] Test: the column is new as identity column, or has an expression: the existing IDs are used.
- [x] Test: `db-prepare` fails for an increment with a different sign and for `CYCLE`.
- [x] Test: `db-prepare` fails if the counter of the old table is outside the range of the new one.
- [x] Test: a restart value outside the range fails the cut-over, nothing is swapped.
- [x] `docs/db-deployment-spike.py` checks `NEXT_IDENTITY_VALUE` (never lower than the next assigned ID; after deleting the newest rows; while the table is locked; for a table which was never used), and it has been run on an IBM i.


## Decisions

Decided on 2026-12-20:

* The new table defines a different increment or start value: **the counter of the old table is used if the sign of the increment is the same, otherwise `db-prepare` fails.**
* The next value is outside the range of the new table: **the cut-over fails before the swap.** `db-prepare` checks the counter of the old table already and fails too, so the problem isn't found only after the copy, while the table is locked. Columns which don't use this counter are only checked in the cut-over: it would need the highest value of the whole old table.
* `CYCLE`: **not supported, `db-prepare` fails.**


## Source of the counter

Checked on an IBM i on 2026-12-20 with a new table (`GENERATED ALWAYS AS IDENTITY`, no other options): 3 rows inserted, the 2 newest deleted.

| | Value |
|---|---|
| `NEXT_IDENTITY_VALUE` in `QSYS2.SYSPARTITIONSTAT` | 21 |
| ID of the next insert | 4 |

So the value isn't the next ID. It fits the default `CACHE 20`: Db2 reserves 20 IDs at once (1 to 20), and the catalog shows the first one which isn't reserved yet (conclusion from the values).

* It's safe for the restart: it's beyond all IDs assigned so far, also those of deleted rows.
* Each deployment can skip IDs, up to the `CACHE` size of the old table.

Checked with the spike script on IBM i 7.5 on 2026-12-20 (check 8), read while the table was locked:

| Table | Never used | Counter after 3 inserts, 2 newest deleted | Next ID |
|---|---|---|---|
| Ascending | 1 | 21 | 4 |
| Descending (`START WITH -1 INCREMENT BY -1`) | -1 | -21 | -4 |
| `CYCLE` | 1 | 21 | 4 |

The check of `db-prepare` and the restart of the cut-over were run on test tables there too: newest or all rows deleted, `NO CACHE` (continues with 4, no ID skipped), descending, never used, outside the range (also corrected with `ALTER TABLE`). A complete DB deployment was run afterwards, see [wrong IDs](db-deployment-wrong-ids.md#test-on-an-ibm-i).


## Implementation

* `cutover.get_identity_restart`: the counter or the existing IDs, whichever is further in the direction of the increment. Tests: `TestIdentityRestart` in `tests/test_db_deployment.py`.
* `Column_Mapping.check_identity_columns` and `prepare.check_identity_range`: the checks of `db-prepare`.
* `catalog.get_columns` also reads `IDENTITY_INCREMENT`, `IDENTITY_MINIMUM`, `IDENTITY_MAXIMUM` and `IDENTITY_CYCLE` of `QSYS2.SYSCOLUMNS`. Every DB deployment needs this query, checks 1 and 8 of the spike script cover it.


## Non-goals

* Repairing tables which have already been deployed. Whether IDs were assigned twice can only be found out with the data which refers to them.
