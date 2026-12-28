# The rollback script changes the objects of the original deployment

- **Status:** finished (2026-12-23; tested with `tests/test_rollback_example.py`; checked on IBM i 7.5 on 2026-12-23)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-23, while writing [events of objects](../features/object-events.md)


## Current situation (before)

* The README and [scripts](../scripts.md#scripts-of-custom-templates) show a rollback button which starts the workflow `rollback_deployment`. The repository has no script and no workflow for it: `scripts/examples/rollback.py` was removed in July 2026 (commit `ab8ecf5`, together with `obi.py`). Installations still have copies of it in `scripts/rollback.py` (not in git).
* That copy passes the objects of the original deployment to `meta_file.set_deploy_objects`. They have an id, so `add_deploy_object` keeps them as they are and creates no rows. Each save of the rollback (`NEW`, `restoring`, `restored`) updates the **rows of the original deployment** (`_save_deploy_object` updates by id). The original then shows the status of the rollback, and the rollback has no objects of its own.
* `deploy_objects.remove(obj)` inside the loop over the same list skips the next object: an object which wasn't deployed could stay in the list.
* It restores with `CALL DEVOPS/RSTOBJ`, a program which only exists on one system, and reads `lib_mapping` with the source library although it checks the production library (`KeyError`).
* The history entries of the rollback in the original deployment carry a stage of the rollback, which the original doesn't have.


## Fix

New template [scripts/examples/rollback.py](../../scripts/examples/rollback.py) with the workflow [etc/examples/workflows/rollback_deployment.json](../../etc/examples/workflows/rollback_deployment.json) and the steps `rollback-get-objects`, `rollback-restore` in `etc/examples/default_step_action.json`:

```mermaid
sequenceDiagram
    actor U as User
    participant O as Original deployment
    participant R as Rollback deployment
    participant I as IBM i (target)
    U->>R: Roll back (button), custom data project + version
    U->>R: Run START: rollback-get-objects
    R->>O: read the deployed objects
    R->>R: new objects of its own (the original is not changed)
    R->>O: history: Rollback started
    U->>R: exclude objects (optional), run ROLLBACK
    R->>I: RSTLIB from the backup save file of the original, per library
    R->>O: history: Rollback finished
```

* `get_objects_from_origin` adds the objects of the original with status `restored` or `finished` as **new** objects (without id). Objects with `source_only` and tables of the DB deployment (warning) are left out. Run again, it adds nothing twice.
* `restore_objects` restores each production library from the save file of the original's backup library (`backup-old-objects`): `RSTLIB SAVLIB(prodlib) DEV(*SAVF) SAVF(b000000123/prodlib) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB(prodlib)`. Objects which aren't ready in the rollback are left out with `OMITOBJ`. `lib_mapping` is read with the production library, like `target_deployment.py`. Names aren't escaped (`QSYS` commands reach `cl` unchanged).
* Refused, before anything is restored: missing or invalid `project`/`version`, the deployment itself, a deployment of the rollback workflow (it has no backup), a deployment which is running, a deployment without deployed objects.
* History of the original: `Rollback started/finished by deployment {project} {version} (stage ...)`, without a stage of the original.


## Acceptance criteria

- [x] Test: after the rollback, the rows of the original are unchanged; the rollback has its own rows, status `restored` (`test_rollback_doesnt_change_the_original`; fails with the old script).
- [x] Test: the restore commands use the backup library of the original, one per production library (`test_restore_from_the_backup_of_the_original`).
- [x] Test: objects which aren't ready are left out with `OMITOBJ`, `$` in a name isn't escaped (`test_objects_which_arent_ready_are_left_out`).
- [x] Test: `lib_mapping` by production library (`test_library_mapping_by_production_library`).
- [x] Test: getting the objects again adds nothing; history entries of the original; invalid originals are refused (`test_getting_the_objects_again_adds_nothing`, `test_history_of_the_original`, `test_invalid_original`, `test_nothing_deployed`).
- [x] The template workflow and the steps pass the existing template tests (`tests/test_configuration.py::TestTemplates`).


## Decisions (2026-12-23)

* A generic example with standard commands (decided by the user), not the script of a customer installation.
* **Replaced on 2026-12-27** by a list of objects, see [the rollback restores old table data](rollback-restores-old-table-data.md): The whole save file of a library is restored, not a list of objects (`SELECT`): objects which were new in the original deployment aren't in the backup, and an `*INCLUDE` of an object which isn't in the save file can fail the restore. So new objects stay in production. Excluded objects are left out with `OMITOBJ`.
* `rollback-restore` runs in its own stage `ROLLBACK`, not right after `START`: the user sees the objects first and can exclude some. A [four-eyes check](../features/four-eyes-check.md) on it is recommended, but not in the template.
* Installations with an old `scripts/rollback.py` keep it: `setup3.13.sh` doesn't overwrite scripts. They replace it with the template by hand.


## Checked on IBM i (2026-12-23)

IBM i 7.5, both workflows with real commands on the local system (stages with `execute_remote: false`), steps `target-prepare` and the backup of `backup_old_objects.py`, then the template workflow: three data areas `ORD001`, `$ORD002`, `NOTREADY` were backed up, changed, and rolled back with `NOTREADY` excluded. `RSTLIB ... OMITOBJ((IRTPROD/notready *dtaara))` from the save file of `SAVLIB ... SELECT(...)` restored `ORD001` and `$ORD002` and left `NOTREADY` unchanged. Not checked: a remote target (`execute_remote: true`), the processing service.
