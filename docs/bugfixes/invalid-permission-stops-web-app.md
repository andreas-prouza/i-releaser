# A misspelled permission stops the web app

- **Status:** finished (2026-12-27, tested with `tests/test_permissions_page.py`, `tests/test_first_admin.py`)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, code review, reproduced


## Current situation (before)

`etc/user_permissions.json` is edited by hand, and one permission has a typo (`strat workflow`):

* **Running web app:** each time the file is read again (every few seconds), one request fails with status 500.
* **Start:** the web app doesn't start (`Application startup failed`), because it looks for an administrator.

For a file with invalid JSON, the permissions loaded before stay valid. The conversion of the permissions was outside of this protection.


## Solution

* Every error in the file is handled the same way: the permissions loaded before stay valid, and the log says why: `user 'anna': 'strat workflow' is not a permission`.
* After a start with an invalid file nobody has permissions, so nobody can log in until the file is corrected. That's on purpose: i-Releaser doesn't guess. No restart is needed afterwards.
* A change in the web app (permissions page, Web API) and `modules.first_admin` are refused with status 409 / an error while the file is invalid. Otherwise they would overwrite the file with the permissions loaded before, and the edit by hand would be lost. This was possible with invalid JSON until now.


## Acceptance criteria

- [x] Test: typo in the file: requests go on, a change is refused and names the user and the value, the file isn't overwritten, the web app starts, the corrected file is used without a restart (`test_unknown_permission_in_the_file`).
- [x] Test: `modules.first_admin` doesn't overwrite the file (`test_invalid_file_is_not_overwritten`).


## Decisions

* Leave out only the invalid permission and use the rest? **No.** A half loaded file is harder to notice than one which isn't used, and a save would remove the misspelled permission.
