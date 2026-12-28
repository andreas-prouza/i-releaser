# The page of a deleted deployment answers with an internal error

- **Status:** finished (2026-12-27, tested with `tests/test_delete_deployment.py`, `tests/test_rollback_example.py`)
- **Type:** bug
- **Priority:** P3
- **Found:** 2026-12-27, code review, reproduced


## Current situation (before)

If a deployment is deleted (deployment list or [data retention](../features/data-retention.md)), its version number stays, so it isn't used again. `/show_details/{project}/{version}`, e.g. from a link in a ticket, then answers with status 500 instead of 404: `Deploy_Version.get_deployment` returns `None`. A rollback of such a deployment fails with `'NoneType' object has no attribute 'id'`.


## Solution

`Deploy_Version.get_deployment` raises `Not_Found_Error`: `Deployment version 1 of project erp has been deleted`. It never returns `None`.


## Acceptance criteria

- [x] Test: page of a deleted deployment by project and version: 404 with this message (`test_page_of_a_deleted_deployment`).
- [x] Test: rollback of a deleted deployment: the same message, no command is run (`test_deleted_original`).
