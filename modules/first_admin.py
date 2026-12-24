"""
The first administrator of an installation (docs/features/first-admin-in-setup.md).

Command line, in the directory of i-Releaser:

    .venv/bin/python -m modules.first_admin          # asks for the IBM i user
    .venv/bin/python -m modules.first_admin USER
    .venv/bin/python -m modules.first_admin --setup [USER]    # called by setup3.13.sh: an existing administrator is no error

It's not possible in the web app: whoever may change the files of i-Releaser may also name the administrator, nobody else.
"""
import logging
import os
import shutil
import sys

from etc import constants
from modules import current_user, errors, files, permission_config, permissions


COMMAND = '.venv/bin/python -m modules.first_admin'

ROLE = 'admin'

# The user of the template before 4.3.0. The description tells it from a real user with this name.
SAMPLE_USER = 'myuser'
SAMPLE_DESCRIPTION = 'Replace this user by your IBM i user profile (lower case)'

TEMPLATE = os.path.join(constants.C_LOCAL_BASE_DIR, 'etc', 'examples', 'user_permissions.json')



def is_sample_user(name: str, user: permissions.User) -> bool:
    return name.lower() == SAMPLE_USER and user.detailed_infos.description == SAMPLE_DESCRIPTION



def _without_sample(users: dict) -> dict:
    return {name: user for name, user in users.items() if not is_sample_user(name, user)}



def is_sample_user_left() -> bool:
    konfig = permission_config.PermissionKonfig
    konfig.check_reload()
    return len(_without_sample(konfig.user_permissions)) < len(konfig.user_permissions)



def is_missing() -> bool:
    """
    No administrator yet, except the sample user. False if the file of the permissions is invalid: then the
    administrators aren't known (the error is in the log), and `add` wouldn't change the file.
    """

    konfig = permission_config.PermissionKonfig

    try:
        konfig.check_reload()
    except FileNotFoundError:
        return True

    if permission_config.has_admin(_without_sample(konfig.user_permissions), konfig.role_permissions):
        return False

    try:
        return isinstance(files.getJson(constants.C_USER_PERMISSIONS), dict)
    except Exception:
        return False



def check_possible() -> None:
    """
    Reads the current permissions.

    Raises:
        errors.Conflict_Error: There is already an administrator, or the file of the permissions is invalid
    """

    konfig = permission_config.PermissionKonfig

    # An invalid file keeps the values loaded before (none): it must not be overwritten with them
    try:
        valid = isinstance(files.getJson(constants.C_USER_PERMISSIONS), dict)
        konfig.check_reload(force=True)
    except Exception as e:
        raise errors.Conflict_Error(f"{constants.C_USER_PERMISSIONS} can't be read, nothing has been changed: {e}") from e
    if not valid:
        raise errors.Conflict_Error(f"{constants.C_USER_PERMISSIONS} is not a JSON object, nothing has been changed")

    if permission_config.has_admin(_without_sample(konfig.user_permissions), konfig.role_permissions):
        raise errors.Conflict_Error("There is already an administrator. Users are maintained in the web app: Administration → Permissions")



def add(name: str) -> str:
    """
    Makes the user the administrator and removes the sample user.

    Returns:
        str: The name as it's stored (lower case)

    Raises:
        errors.Invalid_Input_Error: Not a name of an IBM i user profile
        errors.Conflict_Error: There is already an administrator, or the file of the permissions is invalid
    """

    name = name.strip().lower()
    if not permission_config.is_user_profile(name):
        raise errors.Invalid_Input_Error(f"'{name}' is not a name of an IBM i user profile (1 to 10 letters, digits, $ # @ _, not starting with a digit)")

    konfig = permission_config.PermissionKonfig

    with permission_config.change_lock():

        if not os.path.exists(constants.C_USER_PERMISSIONS):
            shutil.copy(TEMPLATE, constants.C_USER_PERMISSIONS)

        check_possible()
        users = _without_sample(konfig.user_permissions)
        roles = dict(konfig.role_permissions)

        if ROLE not in [role.lower() for role in roles]:
            template_roles = files.getJson(TEMPLATE)['roles']
            konfig.convert_permissions('role', template_roles)
            roles[ROLE] = template_roles[ROLE]

        # The user may be there already, without `admin`. Names have no case.
        key = next((n for n in users if n.lower() == name), name)
        user = users.setdefault(key, permissions.User(detailed_infos=permissions.DetailedInfos(description='First administrator')))
        if ROLE not in [role.lower() for role in user.roles]:
            user.roles.append(ROLE)
        # The role of an installation may have been changed
        if not permission_config.has_admin(users, roles):
            user.permissions.general.append(permissions.PermissionAction.ADMIN)

        konfig.user_permissions = users
        konfig.role_permissions = roles
        konfig.save_permissions()

    _write_audit(name)
    return name



def _write_audit(name: str) -> None:
    """Only if there is a database: in a new installation the web app creates it at its first start"""

    if not os.path.exists(constants.C_APP_DB_FILE):
        return

    from modules.db import audit_data
    audit_data.add('permissions_changed', object=f"user {name}", details={'added': [f"role: {ROLE}"], 'source': 'command line', 'os_user': current_user.get_os_user()})



def ask(read=input) -> str|None:
    """Asks until the name is valid and adds the administrator. None if there is no input (anymore)."""

    suggestion = current_user.get_os_user().lower()
    if not permission_config.is_user_profile(suggestion):
        suggestion = ''

    print("\nWho is the first administrator of i-Releaser? The user logs in with the IBM i user and password,")
    print("and adds the other users in the web app.")

    while True:
        try:
            name = read(f"IBM i user{f' [{suggestion}]' if suggestion else ''}: ").strip() or suggestion
        except EOFError:
            print()
            return None

        try:
            return add(name)
        except errors.Invalid_Input_Error as e:
            print(e)



def main(args: list[str], interactive: bool|None=None) -> int:
    """
    Returns:
        int: 0 ok, 1 not possible, 2 wrong parameters or an invalid name
    """

    setup = args[:1] == ['--setup']
    names = [arg for arg in (args[1:] if setup else args) if arg]

    if len(names) > 1 or any(name.startswith('-') for name in names):
        print(f"Usage: {COMMAND} [USER]", file=sys.stderr)
        return 2

    # An update: nothing is asked, nothing is changed
    if setup and os.path.exists(constants.C_USER_PERMISSIONS) and not is_missing():
        if names:
            print(f"There is already an administrator (or {constants.C_USER_PERMISSIONS} is invalid): {names[0]} has not been added")
        return 0

    interactive = sys.stdin is not None and sys.stdin.isatty() if interactive is None else interactive

    try:
        if names:
            name = add(names[0])
        elif interactive:
            # Before the question, not after it
            if os.path.exists(constants.C_USER_PERMISSIONS):
                check_possible()
            name = ask()
        else:
            name = None
    except errors.Invalid_Input_Error as e:
        print(e, file=sys.stderr)
        return 2
    except (errors.Conflict_Error, OSError) as e:
        print(e, file=sys.stderr)
        return 1

    if name is None:
        print(f"\nThere is no administrator yet, so nobody can set up i-Releaser in the web app. Add one with:\n\n    {COMMAND} USER\n")
        return 0 if setup else 2

    print(f"{name} is the administrator of i-Releaser")
    return 0



if __name__ == '__main__':
    logging.basicConfig(level=logging.ERROR, format='%(levelname)s: %(message)s')
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print()
        sys.exit(130)
