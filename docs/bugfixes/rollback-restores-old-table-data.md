# The rollback restores objects which weren't deployed, and old table data

- **Status:** finished (2026-12-27, tested with `tests/test_rollback_example.py`, checked on IBM i 7.5)
- **Type:** bug (data loss)
- **Priority:** P0
- **Found:** 2026-12-27, while fixing [the data of physical files](example-deployment-replaces-table-data.md), code review and commands of the scripts


## Current situation (before)

`backup_old_objects.py` saves all objects of a deployment, also the ones which aren't ready or are created from their source (`source_only`). `rollback.py` restored the whole save file, except the objects which the user had excluded in the rollback. So it also restored:

* Objects which the original deployment hasn't deployed (excluded or failed).
* Physical files of a VS Code build. The deployment changes them with `CHGPF` or SQL and keeps their data, but the rollback replaced them with the file of the backup: **rows written since the deployment were lost**.
* Physical files which an older version of `target_deployment.py` had deployed, with the same result.


## Solution

* `RSTLIB` gets a `SELECT` with the objects of the rollback which are ready. Everything else in the save file stays there.
* Before the restore, each physical file is checked with `CHKOBJ` in the library it would be restored into. If it exists, it's set to not ready and stays as it is, with a warning in the log of the step. If it doesn't exist anymore, it's restored with the data of the backup.
* If no object is left, the step fails instead of finishing without doing anything.
* The check is a function for all scripts: `IBM_i_commands.object_exists`. An error of the check (e.g. no connection) ends the step.


## Acceptance criteria

- [x] Test: only the deployed objects are restored (`test_only_deployed_objects_are_restored`, `test_restore_from_the_backup_of_the_original`).
- [x] Test: excluded objects are left out (`test_objects_which_arent_ready_are_left_out`).
- [x] Test: an existing physical file isn't restored and isn't shown as `restored` (`test_existing_physical_file_keeps_its_data`), also with `lib_mapping` (`test_library_mapping_is_checked_for_physical_files`).
- [x] Test: nothing left to restore (`test_nothing_left_to_restore`).
- [x] Check on IBM i, see below.


## Decisions

* **`SELECT` instead of the whole save file:** this replaces the decision of 2026-12-23 in [the rollback script](rollback-example-changes-original.md). It assumed that `SELECT` can fail for an object which isn't in the save file (new in the original). On IBM i 7.5 it doesn't: `RSTLIB` restores the others and ends normally.
* **An existing file is left out, not refused** (the deployment refuses it): a rollback is urgent, and the programs should be restored anyway. The definition of the file stays the new one: check if the old programs can work with it (level check).


## Checked on IBM i (2026-12-27, 7.5)

Deployment and rollback with the template workflows, `execute_remote: true` (`ssh` to the same machine):

| Case | Result of the rollback |
|---|---|
| Data areas, program, SQL function, in two production libraries | Old objects |
| New physical file, one row written after the deployment | Stays, with the row |
| Existing file with `source_only`, one row written after the deployment | Not touched, with the row |
| Existing file, excluded in the deployment after the backup | Not touched, with the row written later |
| Existing file which the original has as `restored` | Left out, not ready |

As in [the check of the deployment](example-deployment-save-files.md#checked-on-ibm-i-2026-12-27-75), with `ALWOBJDIF(*NONE)`, because the test user doesn't have `*ALLOBJ`. Two separate systems haven't been checked.
