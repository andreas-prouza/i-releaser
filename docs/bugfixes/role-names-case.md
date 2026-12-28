# Role names with other capital letters block the permissions page

- **Status:** finished (2026-12-27, tested with `tests/test_permissions_page.py`)
- **Type:** bug
- **Priority:** P3
- **Found:** 2026-12-27, code review, partly reproduced


## Current situation (before)

The check of a permission compares the names of roles without case: a user with the role `admin` gets the permissions of the role `Admin`. Other places compare them exactly:

* `has_admin` doesn't find the administrator: the login page shows the command for the first administrator although there is one.
* The permissions page doesn't show the role and its permissions for the user, and refuses every change, also of other users: `Unknown roles: admin`.

This only happens if `etc/user_permissions.json` was edited by hand: the page stores new names in lower case.


## Solution

When the file is read, the roles of the users get the name as it's written in `roles` (`permission_config.use_role_names`), also for a change which is sent to the server. `has_admin` compares without case. The file gets the same names with the next change on the page.


## Acceptance criteria

- [x] Test: role `Admin`, user with `admin`: the page shows the role and its permissions, changes are saved, the role can't be deleted if no other administrator is left; a role which doesn't exist is still refused (`test_names_of_roles_without_case`).
