# First administrator in the setup script

- **Status:** finished (2026-12-24; tested with `tests/test_first_admin.py` and on IBM i)
- **Type:** feature
- **Priority:** P2 (proposal)
- **Source:** question of the maintainer, 2026-12-24: a setup wizard for the first login?
- **Related:** [Setup page](setup-page.md), for everything after the first login


## Situation before

* `setup3.13.sh` copies `etc/examples/user_permissions.json` to `etc/`. Its only user is the sample `myuser`, with the role `admin`.
* Until somebody edits the file, nobody else can log in. The login page says "Login failed ... ask an administrator to unblock it", but there is no administrator yet (checked 2026-12-24 with a new installation, without the password check of the IBM i).
* If the own user is added and `myuser` isn't removed, an IBM i profile `MYUSER` would be an administrator.


## Goal

After `setup3.13.sh`, the administrator can log in without editing a file.


## Requirements

1. `setup3.13.sh` asks for the IBM i user of the first administrator and suggests the user who runs the script. The user gets the role `admin`.
2. The user can also be given as a parameter: `./setup3.13.sh --admin USER`, e.g. for a shell without input. Without input and without the parameter, the script ends normally and prints the command of number 6.
3. It only asks if there is no administrator yet, or only the unchanged sample user. The script is also used for updates: an existing administrator is never changed.
4. The sample user is removed when the first administrator is added. The template `etc/examples/user_permissions.json` has no users anymore, only the role `admin`.
5. The name is checked like at the login (`_USER_PROFILE` in [app_login.py](../../webapp/web_modules/app_login.py)) and stored in lower case. After an invalid name the script asks again; with the parameter it ends with an error.
6. The work is done by a command, which can also be called later: `.venv/bin/python -m modules.first_admin [USER]`. It refuses if there is already an administrator.
7. As long as there is no administrator, the login page says so and names the command. The web app logs a warning at its start.
8. At its end, the script prints the next steps: start the web app, SSH tunnel, address.

```mermaid
flowchart TD
    A[setup3.13.sh] --> B{Administrator exists,<br/>other than the sample user?}
    B -- yes --> Z[Nothing is changed]
    B -- no --> C{--admin USER?}
    C -- yes --> E{Name valid?}
    C -- no --> D{Input possible?}
    D -- yes --> F[Ask, suggest the current user] --> E
    D -- no --> G[Print the command to add the administrator]
    E -- yes --> H[Write etc/user_permissions.json,<br/>remove the sample user]
    E -- "no, asked" --> F
    E -- "no, parameter" --> X[End with an error]
```


## Security

* No setup in the browser before the login: "the first one to log in is the administrator" would let every IBM i user take over a new installation. The command needs access to the files of i-Releaser, and whoever has it can edit `etc/user_permissions.json` anyway.
* The password isn't asked or stored. The login checks it on the IBM i, as today.
* The message on the login page tells everybody who can reach it that there is no administrator. Nobody can use that without access to the server.


## Acceptance criteria

- [x] Test: in a new installation, `--admin USER` creates the administrator; the user can log in and open `Administration`. (`test_setup_with_parameter_creates_the_administrator`, `test_login_page_names_the_command_until_there_is_an_administrator`)
- [x] Test: the question suggests the current user, and asks again after an invalid name. (`test_setup_asks_in_a_terminal_and_suggests_the_current_user`)
- [x] Test: with an existing administrator nothing is asked and the file stays unchanged (an update). (`test_update_asks_nothing_and_keeps_the_administrator`)
- [x] Test: the unchanged sample user is replaced; a real user `myuser` (another description) is kept. (`test_sample_user_is_replaced`, `test_real_user_with_the_name_of_the_sample_is_kept`)
- [x] Test: the command refuses if there is already an administrator. (`test_command_refuses_if_there_is_an_administrator`)
- [x] Test: without input and without `--admin`, the script doesn't wait. It ends normally and prints the command. (`test_setup_without_input_ends_and_names_the_command`)
- [x] Test: the login page shows the message only as long as there is no administrator. (`test_login_page_names_the_command_until_there_is_an_administrator`, `test_login_page_with_an_administrator_shows_nothing`)
- [x] Checked on IBM i (2026-12-24): the question in an SSH session, and `--admin` in QSH. The login itself wasn't checked there.
- [x] `README.md` (quick start), `docs/installation.md` and `docs/permissions.md` describe it.


## Non-goals

* A setup in the web app before the login
* More users or roles in the setup script: `Administration` → `Permissions`
* Checking on the IBM i whether the profile exists
* Workflows and other settings: [setup page](setup-page.md)


## Notes for the implementation

* The question belongs in the Python command, not in the shell script: `read -p` means something else in a Korn shell than in bash.
* Reuse `change_lock`, `check_name`, `has_admin` and `save_permissions` of [permission_config.py](../../modules/permission_config.py). The pattern of the user profile moves from the web app to `modules/`, so both use the same.
* The sample user is recognized by its name and the description of the template.
* Audit log: like `unblock` of [login_failure_data.py](../../modules/db/login_failure_data.py), with `source: command line`. In a new installation the database doesn't exist yet; then the entry is left out.


## Decisions (2026-12-24)

1. Without input and without `--admin` (e.g. an automated installation), the script ends normally and prints the command. Nobody can log in until it's called, and the login page says why.
2. The login page may say that there is no administrator, see [security](#security).


## Decisions of the implementation

* `setup3.13.sh` starts with `#!/bin/bash`. Its first line was empty, so the calling shell decided how it runs.
* QSH doesn't pass its `PATH` to PASE programs: the script didn't find `python3.13` there. It adds `/QOpenSys/pkgs/bin` if Python isn't found.
* The suggested user is the one the process runs as (`current_user.get_os_user`), not `LOGNAME`: in a QSH started from another job, `LOGNAME` was `QSECOFR` while the job ran as another user.
* If the user is already in the file without `admin`, only the role is added. If the installation has changed its role `admin` so that it doesn't include `admin` anymore, the role stays as it is and the user gets the permission directly.
* An invalid `etc/user_permissions.json` is never overwritten: the command ends with the error.
* Exit codes of the command: `0` ok, `1` not possible, `2` wrong parameters or an invalid name.
