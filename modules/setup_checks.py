"""
Checks of the setup page which need more than a look at the configuration (docs/features/setup-page.md):
the directories of the workflows, their functions in scripts/ and the target systems.

`get_checks` only lists them. `run` starts commands (ssh) and loads the scripts: only when an administrator asks for it.
"""
import logging
import os
import shlex
import signal
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from modules import current_user, errors, scripts_loader
from modules.workflow import Workflow
from modules.workflow_template import LOCAL_HOSTS, is_host


NOT_CHECKED = 'not checked'
OK = 'ok'
OPEN = 'open'

SSH_CONNECT_SECONDS = 5
# For the connection, the login and the command
SSH_TIMEOUT_SECONDS = 12
MAX_PARALLEL_HOSTS = 8

_END = 'ir-check-end'
_DIRECTORY = 'ir-check-dir-'

# One run at a time in this process: each starts a connection to every target system
_running = threading.Lock()



def _get_stage_text(uses: dict[str, list[str]]) -> str:
    """'deploy: BUILD, SAVE; rollback: START'"""
    return '; '.join(f"{wf}: {', '.join(dict.fromkeys(stages))}" for wf, stages in uses.items())



def get_checks(workflows: list[dict]) -> list[dict]:
    """
    What there is to check, each directory, function and host once.

    Returns:
        list: {'kind': 'directory'|'script'|'host', 'name', 'used_by', 'status': 'not checked', 'text': ''}, a host also with 'remote_dirs'
    """

    checks: dict[tuple[str, str], dict] = {}

    def add(kind: str, name: str, wf: str, used_in: str) -> dict:
        check = checks.setdefault((kind, name), {'kind': kind, 'name': name, 'uses': {}, 'status': NOT_CHECKED, 'text': ''})
        check['uses'].setdefault(wf, []).append(used_in)
        return check

    for wf in workflows:
        steps = {step['processing_step']: step for step in Workflow.get_workflow_steps_mapping(wf)}

        for stage in wf.get('stages', []):

            if stage.get('build_dir'):
                add('directory', stage['build_dir'], wf['name'], stage['name'])

            for name in stage.get('processing_steps') or []:
                step = steps.get(name, {})
                if step.get('environment') == 'SCRIPT' and step.get('execute'):
                    add('script', step['execute'], wf['name'], stage['name'])

            host = stage.get('host')
            if host and host not in LOCAL_HOSTS:
                check = add('host', host, wf['name'], stage['name'])
                remote_dirs = check.setdefault('remote_dirs', [])
                if stage.get('remote_dir') and stage['remote_dir'] not in remote_dirs:
                    remote_dirs.append(stage['remote_dir'])

        for event, functions in (wf.get('hooks') or {}).items():
            for function in functions:
                add('script', function, wf['name'], f"hook {event}")

    order = ['directory', 'script', 'host']
    result = sorted(checks.values(), key=lambda check: (order.index(check['kind']), check['name']))
    for check in result:
        check['used_by'] = _get_stage_text(check.pop('uses'))
    return result



def run(workflows: list[dict]) -> list[dict]:
    """
    Runs all checks. The hosts are those of the workflows, never of a request.

    Raises:
        errors.Conflict_Error: The checks are already running
    """

    if not _running.acquire(blocking=False):
        raise errors.Conflict_Error("The checks are already running. Try again in a moment.")

    try:
        checks = get_checks(workflows)

        for check in checks:
            if check['kind'] == 'directory':
                check['status'], check['text'] = check_directory(check['name'])
            elif check['kind'] == 'script':
                check['status'], check['text'] = check_script(check['name'])

        hosts = [check for check in checks if check['kind'] == 'host']
        if hosts:
            with ThreadPoolExecutor(max_workers=MAX_PARALLEL_HOSTS, thread_name_prefix='setup-check') as executor:
                results = executor.map(lambda check: check_host(check['name'], check['remote_dirs']), hosts)
                for check, result in zip(hosts, results, strict=True):
                    check['status'], check['text'] = result

        return checks
    finally:
        _running.release()



def check_directory(path: str) -> tuple[str, str]:

    if not os.path.isdir(path):
        return OPEN, "The directory doesn't exist on this system" if not os.path.exists(path) else 'This is not a directory'

    if not os.access(path, os.R_OK | os.X_OK):
        return OPEN, f"The user {current_user.get_os_user()} may not read the directory"

    return OK, ''



def check_script(execute: str) -> tuple[str, str]:
    """Loads the function like a step does (or `hooks.resolve`). This runs the code of the file outside of its functions."""

    try:
        scripts_loader.resolve(execute)
    except scripts_loader.Script_Not_Found_Exception as e:
        return OPEN, str(e)
    # An own script may do anything, also end the process
    except (Exception, SystemExit) as e:
        logging.warning(f"Setup check: {execute} can't be loaded: {type(e).__name__}: {e}")
        return OPEN, f"The file can't be loaded: {type(e).__name__}: {e}"

    return OK, ''



def _get_remote_command(remote_dirs: list[str]) -> str:

    commands = []
    for i, path in enumerate(remote_dirs):
        # The login starts in the home directory. Quoted, the shell doesn't replace the `~`
        path = path[2:] or '.' if path.startswith('~/') or path == '~' else path
        commands.append(f"test -d {shlex.quote(path)} && echo {_DIRECTORY}{i}")

    return '; '.join([*commands, f"echo {_END}"])



def check_host(host: str, remote_dirs: list[str]) -> tuple[str, str]:
    """Logs in with ssh like the steps do (without a password) and looks for the directories"""

    # `user@host` is possible in a file. A name with `-` at the start would be an option of ssh
    name = host.split('@', 1)[1] if '@' in host else host
    if not is_host(name) or host.startswith('-'):
        return OPEN, 'This is not a valid host name. It has not been called.'

    command = ['ssh', '-o', 'BatchMode=yes', '-o', f"ConnectTimeout={SSH_CONNECT_SECONDS}", '--', host, _get_remote_command(remote_dirs)]
    hint = f"Try it on this system as the user {current_user.get_os_user()}: ssh {host}"

    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace',
                              start_new_session=True) as process:
            try:
                output, error = process.communicate(timeout=SSH_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                _end_process_group(process)
                return OPEN, f"No answer within {SSH_TIMEOUT_SECONDS} seconds. {hint}"
    except OSError as e:
        return OPEN, f"ssh can't be started: {e}"

    lines = output.split()

    if _END not in lines:
        reason = ' '.join(error.split())[-300:] or f"ssh ended with {process.returncode}"
        return OPEN, f"{reason}. {hint}"

    missing = [path for i, path in enumerate(remote_dirs) if f"{_DIRECTORY}{i}" not in lines]
    if missing:
        return OPEN, f"The login works, but there is no directory {', '.join(missing)}"

    return OK, f"The login works{', the directory exists' if remote_dirs else ''}"



def _end_process_group(process: subprocess.Popen) -> None:
    """ssh with its child processes (e.g. a ProxyCommand)"""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
