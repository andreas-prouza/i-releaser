# The example deployment replaces the data of physical files

- **Status:** finished (2026-12-27, tested with `tests/test_example_deployment.py`, checked on IBM i 7.5)
- **Type:** bug (data loss)
- **Priority:** P0
- **Found:** 2026-12-27, reproduced on IBM i 7.5 in the [check of the example deployment](example-deployment-save-files.md#checked-on-ibm-i-2026-12-27-75)


## Current situation (before)

`target_deployment.py` restores physical files and SQL tables (attribute `pf`, `sqltable`) with `RSTLIB ... MBROPT(*ALL)`. This replaces the file in the production library together with its rows:

| Rows in the build library | Rows in production before | after |
|---|---|---|
| 2 | 3 | 2 (those of the build library) |
| 0 | 3 | 0 |

The deployment ends as `finished`, without a warning. The old rows are only in the save file of the backup.

Until the fix of [the save files](example-deployment-save-files.md), the template stopped with an error before the restore.


## Solution

```mermaid
flowchart TD
    A["perform-deployment"] --> B{"Physical files which exist<br/>in the target library?"}
    B -- "no" --> C["Restore all objects"]
    B -- "yes" --> D["Error with the names of the files,<br/>nothing is restored"]
    B -- "check failed" --> D
    D --> E["DB deployment<br/>keeps the data"]
```

* Before the first object is restored, `target_deployment.py` checks each physical file with `CHKOBJ`, on the system and in the library it would be restored into (`lib_mapping`).
* If one exists, the step fails and names all of them. Existing files are deployed with the [DB deployment](../db-deployment.md), which keeps their data. Files which it has already replaced are skipped as before.
* Only `CPF9801` (object not found) and `CPF9810` (library not found) mean that the file doesn't exist. Every other error (e.g. no connection) ends the step.
* `save_objects.py` empties the files in the build library if the stage has `clear_files`, so a new file comes without test data. It never does this in a library which is also a production library of the deployment, and writes a warning instead. This matters since [`clear_files` works again](stage-flags-stored-as-text.md).


## Acceptance criteria

- [x] Test: existing files are refused by name, nothing is restored, on the same and on another system (`test_existing_physical_file_is_not_replaced`).
- [x] Test: a new file is restored, and emptied in the build library before it's saved (`test_new_physical_file_is_restored_without_rows`).
- [x] Test: nothing is cleared in a library which is also a production library (`test_files_are_not_cleared_in_a_production_library`), or without `clear_files` (`test_files_are_only_cleared_with_clear_files`).
- [x] Test: with `lib_mapping`, the mapped library is checked (`test_library_mapping_is_checked`).
- [x] Test: a check which fails for another reason ends the step (`test_failed_check_is_not_a_missing_file`).
- [x] The messages of `CHKOBJ` on IBM i 7.5 (2026-12-27, by `ssh`): `CPF9801` for a missing object, `CPF9810` for a missing library, no error for an existing file.
- [x] Check on IBM i (2026-12-27, 7.5) of the workflow `deploy_2_test`: an existing file is refused, nothing is restored and its 3 rows stay; without this file the deployment continues. A new file is restored without the rows of the build library. If build and production library are the same, nothing is cleared.


## Decisions

* The file is refused, not skipped: a deployment without one of its files would be `finished` although the programs may need the new version.
* Physical files are recognized by their attribute (`C_PHYSICAL_FILE_ATTRIBUTES` in `etc/constants.py`). If your object list uses others than `pf` and `sqltable`, add them there. Otherwise they are neither checked nor cleared.
* If the step fails after a new file has been restored, `Continue` refuses this file, because it exists now. The script can't distinguish it from a file with production data. Delete the new file before you continue, if it has no data yet.


## Not part of this

* `obi.py`: it creates or changes physical files from their source by default, and keeps their data.
* The rollback: see [The rollback restores old table data](rollback-restores-old-table-data.md).
