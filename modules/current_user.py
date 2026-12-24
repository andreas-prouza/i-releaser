"""
User of the current request or job.

It's bound to the current context, so concurrent requests can't see each other's user.
A thread doesn't inherit the context: run it with `contextvars.copy_context().run`.
Without a user (None) nothing is permitted.
"""
import os, pwd
from contextvars import ContextVar


_current_user: ContextVar[str|None] = ContextVar('current_user', default=None)



def get_user() -> str|None:
    return _current_user.get()



def set_user(user: str|None) -> None:
    _current_user.set(user.upper() if user else None)



def get_os_user() -> str:
    """
    The user this process runs as. Not `getpass.getuser()`: that reads LOGNAME, which can be another user in QSH
    on IBM i (docs/features/first-admin-in-setup.md#decisions-of-the-implementation).
    """

    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())
