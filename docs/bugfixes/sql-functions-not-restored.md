# The example deployment can't restore SQL functions

- **Status:** finished (2026-12-27)
- **Type:** bug
- **Priority:** P2
- **Found:** 2026-12-27, code review, reproduced with the commands of the scripts


## Current situation (before)

SQL functions (`sqlfunc.obj`) are service programs. `save_objects.py`, `backup_old_objects.py`, `obi.py` and `rollback.py` use the type `*SRVPGM` for them, `target_deployment.py` doesn't:

```
RSTLIB ... SELECT( (*INCLUDE prog *pgm) (*INCLUDE ordfnc *sqlfunc)) ...
```

`*sqlfunc` is no object type, so the restore of the whole library fails.


## Solution

`target_deployment.py` has the same `object_type_map` as `save_objects.py`.


## Acceptance criteria

- [x] Test: an SQL function is saved and restored as `*SRVPGM`; every type in a `SELECT` is an object type (`test_new_objects_are_restored`).
- [x] Check on IBM i (2026-12-27, 7.5): the restored function returns the new value, see [the check of the example deployment](example-deployment-save-files.md#checked-on-ibm-i-2026-12-27-75).
