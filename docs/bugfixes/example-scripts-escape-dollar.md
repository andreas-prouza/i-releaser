# Save and backup examples escape `$` in object names

- **Status:** finished (2026-12-23; tested with `tests/test_db_deployment.py::TestExampleScripts::test_save_and_backup_dont_escape_names`; checked on IBM i 7.5 on 2026-12-23)
- **Type:** bug
- **Priority:** P2
- **Found:** 2026-12-23, while writing the [rollback template](rollback-example-changes-original.md)


## Current situation (before)

* [save_objects.py](../../scripts/examples/save_objects.py) (`save_objects_to_savf`, `save_sources_to_savf`) and [backup_old_objects.py](../../scripts/examples/backup_old_objects.py) wrote `obj.name.replace('$', '\\$')` into `SAVLIB ... SELECT((*INCLUDE ...))` and `CLRPFM`.
* `QSYS` commands reach `cl` unchanged: `generate_qsys_cmd` quotes the whole command with `shlex.quote` ([scripts](../scripts.md#run-commands-from-a-script)). So `cl` got `\$PROG`, which isn't a valid name: on IBM i 7.5 `SAVLIB ... SELECT((*INCLUDE \$ORD002 *DTAARA))` fails with `CPD0018: String '\$ORD002 *' contains a character that is not valid` (checked 2026-12-23). The save (or backup) of the whole library failed as soon as one of its objects had `$` in its name; with `$ORD002` it saves the object.
* `target_deployment.py` didn't escape (test `test_object_names_are_not_escaped`): the save and the restore didn't match.
* The escaping came back with the commit "Add support for sql functions" ([DB deployment table restored](db-deployment-table-restored-over-new-table.md)).


## Fix

The names are used as they are.


## Acceptance criteria

- [x] Test: `SAVLIB` of the save and of the backup, and `CLRPFM`, contain `$PROG` without `\`; fails before the fix.
