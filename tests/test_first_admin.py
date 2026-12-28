"""The first administrator (docs/features/first-admin-in-setup.md): the command, setup3.13.sh and the login page"""
import json, os, pty, pwd, re, select, shutil, sqlite3, subprocess, sys, time

import pytest

from web_server import ROOT_DIR, WORKFLOWS, Web_Server, copy_repository

from modules import first_admin


HTML = {'Accept': 'text/html'}
OS_USER = pwd.getpwuid(os.getuid()).pw_name.lower()

SAMPLE = {'myuser': {'roles': ['admin'], 'permissions': {'general': [], 'workflows': {}},
                     'detailed_infos': {'description': first_admin.SAMPLE_DESCRIPTION, 'mail': '', 'extra': {}}}}
ADMIN = {'boss': {'roles': ['admin'], 'permissions': {'general': [], 'workflows': {}}}}


@pytest.fixture
def installation(tmp_path):
    """A copy of the repository before the setup, with a virtual environment which installs nothing"""

    directory = str(tmp_path / 'ir')
    copy_repository(directory)
    shutil.copy(os.path.join(ROOT_DIR, 'setup3.13.sh'), directory)
    open(os.path.join(directory, 'requirements.txt'), 'w').close()

    # Made by copy_repository, here it's the work of the setup
    os.remove(os.path.join(directory, 'etc', 'user_permissions.json'))
    for file in ['db_config.py', 'gunicorn.conf.py']:
        os.remove(os.path.join(directory, 'webapp', 'etc', file))

    bin_dir = os.path.join(directory, '.venv', 'bin')
    os.makedirs(bin_dir)
    for name, content in {'activate': f'export PATH="{bin_dir}:$PATH"\n', 'pip': '#!/bin/sh\nexit 0\n',
                          'python': f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'}.items():
        with open(os.path.join(bin_dir, name), 'w') as f:
            f.write(content)
        os.chmod(os.path.join(bin_dir, name), 0o755)

    return directory


def permissions_file(directory: str) -> str:
    return os.path.join(directory, 'etc', 'user_permissions.json')


def read_permissions(directory: str) -> dict:
    with open(permissions_file(directory)) as f:
        return json.load(f)


def write_permissions(directory: str, users: dict, roles: dict|None=None) -> str:
    """Returns the content of the file"""
    with open(os.path.join(ROOT_DIR, 'etc', 'examples', 'user_permissions.json')) as f:
        template = json.load(f)
    text = json.dumps({'users': users, 'roles': template['roles'] if roles is None else roles})
    with open(permissions_file(directory), 'w') as f:
        f.write(text)
    return text


def run(directory: str, *command: str) -> subprocess.CompletedProcess:
    """Without a terminal"""
    return subprocess.run(command, cwd=directory, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)


def setup(directory: str, *args: str) -> subprocess.CompletedProcess:
    return run(directory, './setup3.13.sh', *args)


def command(directory: str, *args: str) -> subprocess.CompletedProcess:
    return run(directory, sys.executable, '-m', 'modules.first_admin', *args)


def run_in_terminal(directory: str, answers: list[str], *args: str) -> tuple[int, str]:
    """Runs the setup in a terminal. Each answer is sent when the question is shown (again)."""

    master, slave = pty.openpty()
    # QSH on IBM i may have another user in LOGNAME: the one who runs the script counts
    process = subprocess.Popen(['./setup3.13.sh', *args], cwd=directory, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                               env={**os.environ, 'LOGNAME': 'qsecofr', 'USER': 'qsecofr'})
    os.close(slave)
    output = ''
    answers = list(answers)
    asked = 0
    end = time.time() + 60

    try:
        while time.time() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    data = os.read(master, 4096).decode()
                except OSError:
                    break
                if not data:
                    break
                output += data
            if answers and len(re.findall(r'IBM i user[^\n]*: ', output)) > asked:
                asked += 1
                os.write(master, answers.pop(0).encode())
        return process.wait(timeout=10), output.replace('\r\n', '\n')
    finally:
        if process.poll() is None:
            process.kill()
        os.close(master)


#-------------------------------------------------------------------------
# setup3.13.sh
#-------------------------------------------------------------------------

def test_setup_with_parameter_creates_the_administrator(installation):

    result = setup(installation, '--admin', 'MyAdmin')

    assert result.returncode == 0, result.stderr
    assert 'myadmin is the administrator' in result.stdout
    data = read_permissions(installation)
    assert list(data['users']) == ['myadmin']
    assert data['users']['myadmin']['roles'] == ['admin']
    assert 'admin' in data['roles']['admin']['permissions']['general']
    # The next steps, with the address of the web app
    assert 'webapp/service start' in result.stdout
    assert 'ssh -L 8080:127.0.0.1:8080' in result.stdout
    assert 'http://localhost:8080' in result.stdout


def test_new_installation_has_only_the_workflow_which_runs_without_changes(installation):
    """docs/features/setup-page.md, requirement 8"""

    setup(installation, '--admin', 'boss')
    assert os.listdir(os.path.join(installation, 'etc', 'workflows')) == ['parallel_example.json']

    # An update doesn't change the directory
    os.rename(os.path.join(installation, 'etc', 'workflows', 'parallel_example.json'), os.path.join(installation, 'etc', 'workflows', 'own.json'))
    result = setup(installation)
    assert result.returncode == 0, result.stderr
    assert os.listdir(os.path.join(installation, 'etc', 'workflows')) == ['own.json']
    assert 'is updated' in result.stdout


def test_setup_does_not_copy_the_notifications(installation):
    """docs/bugfixes/sample-notifications-are-sent.md"""

    path = os.path.join(installation, 'etc', 'notifications.json')

    # The new installation and an update
    for _ in range(2):
        assert setup(installation, '--admin', 'boss').returncode == 0
        assert not os.path.exists(path)
    # The other templates are copied
    assert os.path.exists(os.path.join(installation, 'etc', 'jira.json'))

    with open(path, 'w') as f:
        f.write('{"channels": {}}')
    assert setup(installation).returncode == 0
    with open(path) as f:
        assert f.read() == '{"channels": {}}'


def test_setup_asks_in_a_terminal_and_suggests_the_current_user(installation):

    code, output = run_in_terminal(installation, ['not a user\n', '1234\n', '\n'])

    assert code == 0, output
    assert output.count(f"IBM i user [{OS_USER}]: ") == 3
    assert output.count('is not a name of an IBM i user profile') == 2
    assert list(read_permissions(installation)['users']) == [OS_USER]


def test_setup_without_input_ends_and_names_the_command(installation):

    result = setup(installation)

    assert result.returncode == 0, result.stderr
    assert f"{first_admin.COMMAND} USER" in result.stdout
    assert 'webapp/service start' in result.stdout
    assert read_permissions(installation)['users'] == {}

    # Ctrl+D at the question
    code, output = run_in_terminal(installation, ['\x04'])
    assert code == 0, output
    assert f"{first_admin.COMMAND} USER" in output


def test_update_asks_nothing_and_keeps_the_administrator(installation):

    before = write_permissions(installation, ADMIN)

    code, output = run_in_terminal(installation, [])
    assert code == 0 and 'IBM i user' not in output, output

    result = setup(installation, '--admin', 'other')
    assert result.returncode == 0 and 'other has not been added' in result.stdout

    with open(permissions_file(installation)) as f:
        assert f.read() == before


def test_setup_with_an_invalid_name_or_parameter_ends_with_an_error(installation):

    for args in [('--admin', 'much-too-long-name'), ('--admin', ''), ('--admin',), ('--what',)]:
        result = setup(installation, *args)
        assert result.returncode == 2, args
        assert result.stderr != ''

    assert read_permissions(installation)['users'] == {}


#-------------------------------------------------------------------------
# The command
#-------------------------------------------------------------------------

def test_sample_user_is_replaced(installation):

    write_permissions(installation, {**SAMPLE, 'anna': {'permissions': {'general': ['read'], 'workflows': {}}}})

    assert command(installation, 'boss').returncode == 0
    users = read_permissions(installation)['users']
    assert sorted(users) == ['anna', 'boss']
    assert users['anna']['permissions']['general'] == ['read']


def test_real_user_with_the_name_of_the_sample_is_kept(installation):

    real = {'myuser': {**SAMPLE['myuser'], 'detailed_infos': {'description': 'My User, IT', 'mail': '', 'extra': {}}}}
    before = write_permissions(installation, real)

    result = command(installation, 'boss')
    assert result.returncode == 1 and 'already an administrator' in result.stderr
    with open(permissions_file(installation)) as f:
        assert f.read() == before


def test_command_refuses_if_there_is_an_administrator(installation):

    # Own permission instead of the role
    for users in [ADMIN, {'boss': {'permissions': {'general': ['admin'], 'workflows': {}}}}]:
        before = write_permissions(installation, users)
        result = command(installation, 'other')
        assert result.returncode == 1 and 'already an administrator' in result.stderr
        with open(permissions_file(installation)) as f:
            assert f.read() == before


def test_existing_user_becomes_the_administrator(installation):

    write_permissions(installation, {'Anna': {'permissions': {'general': ['read'], 'workflows': {}}, 'detailed_infos': {'mail': 'anna@example.com'}}}, roles={})

    assert command(installation, 'ANNA').returncode == 0
    data = read_permissions(installation)
    assert list(data['users']) == ['Anna']
    assert data['users']['Anna']['roles'] == ['admin']
    assert data['users']['Anna']['detailed_infos']['mail'] == 'anna@example.com'
    # The role was missing too
    assert 'admin' in data['roles']['admin']['permissions']['general']


def test_changed_role_admin_is_not_changed(installation):

    write_permissions(installation, {}, roles={'admin': {'permissions': {'general': ['read'], 'workflows': {}}}})

    assert command(installation, 'boss').returncode == 0
    data = read_permissions(installation)
    assert data['roles']['admin']['permissions']['general'] == ['read']
    assert data['users']['boss']['permissions']['general'] == ['admin']


@pytest.mark.parametrize('content', ['{"users": ', '[]', '{"users": {"anna": {"permissions": {"general": ["raed"], "workflows": {}}}}, "roles": {}}'])
def test_invalid_file_is_not_overwritten(installation, content):

    with open(permissions_file(installation), 'w') as f:
        f.write(content)

    assert command(installation, 'boss').returncode == 1
    result = setup(installation, '--admin', 'boss')
    assert result.returncode == 0 and 'has not been added' in result.stdout

    with open(permissions_file(installation)) as f:
        assert f.read() == content


def test_missing_file_is_created_from_the_template(installation):
    assert command(installation, 'boss').returncode == 0
    assert list(read_permissions(installation)['users']) == ['boss']


def test_database_of_an_old_version_gets_the_audit_entry(installation):
    """The setup of an update runs before the web app updates the database (docs/bugfixes/first-admin-audit-entry-lost.md)"""

    os.makedirs(os.path.join(installation, 'var'), exist_ok=True)
    database = os.path.join(installation, 'var', 'app.sqlite')
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE meta_files (id INTEGER PRIMARY KEY)")
        conn.execute("PRAGMA user_version = 7")

    result = setup(installation, '--admin', 'boss')

    assert result.returncode == 0 and 'Traceback' not in result.stdout + result.stderr, result.stderr
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT event, object FROM audit_log").fetchall() == [('permissions_changed', 'user boss')]
        assert conn.execute("PRAGMA user_version").fetchone() == (7,), 'the web app still has to update it'


def test_wrong_parameters(installation):
    for args in [('a', 'b'), ('--help',), ()]:
        assert command(installation, *args).returncode == 2, args


#-------------------------------------------------------------------------
# The web app
#-------------------------------------------------------------------------

def test_login_page_names_the_command_until_there_is_an_administrator():

    server = Web_Server(workflows=WORKFLOWS, users=SAMPLE)
    try:
        server.start()
        client = server.client()

        _, _, page = client.get('/login', headers=HTML)
        assert 'data-no-administrator' in page and first_admin.COMMAND in page
        assert 'There is no administrator yet' in server.read_logs()

        assert command(server.directory, 'myadmin').returncode == 0
        # The web app reads the file again every 2 seconds
        end = time.time() + 15
        while 'data-no-administrator' in client.get('/login', headers=HTML)[2]:
            assert time.time() < end
            time.sleep(0.2)

        client.login('myuser')
        assert client.get('/settings')[0] == 401
        client.login('myadmin')
        assert client.get('/settings')[0] == 200

        # The database exists: recorded in the audit log
        assert client.get('/settings/audit.csv')[2].count('user myadmin') == 1
    finally:
        server.close()


def test_login_page_with_an_administrator_shows_nothing():

    server = Web_Server(users={'boss': {'permissions': {'general': ['admin'], 'workflows': {}}}})
    try:
        server.start()
        assert 'data-no-administrator' not in server.client().get('/login', headers=HTML)[2]
        assert 'There is no administrator yet' not in server.read_logs()
    finally:
        server.close()
