"""The setup page (docs/features/setup-page.md)"""
import html, json, os, re, shutil, time

import pytest

from web_server import ROOT_DIR, WORKFLOWS, Web_Server

from modules import first_admin, totp


HTML = {'Accept': 'text/html'}

ALL = ['admin', 'read', 'start workflow', 'run', 'cancel workflow', 'delete workflow', 'edit-custom-data', 'edit-current-workflow', 'change check error']
BOSS = {'permissions': {'general': ALL, 'workflows': {}}}
# The test server has no roles
SAMPLE = {'permissions': {'general': ['admin'], 'workflows': {}}, 'detailed_infos': {'description': first_admin.SAMPLE_DESCRIPTION}}

VALUES = {'host': 'prod400', 'build_dir': '/home/build/erp', 'remote_dir': '/home/deploy/erp'}

# Instead of the real one: writes its call to a file. The host decides about the answer.
SSH = '''#!/bin/bash
echo "$*" >> "{calls}"
while [ "$1" != "--" ]; do shift; done
case "$2" in
  prod400) cd "{home}" && bash -c "$3" ;;
  hanging) sleep 60 ;;
  *) echo "ssh: Could not resolve hostname $2" >&2; exit 255 ;;
esac
'''


def read_example(name: str) -> dict:
    with open(os.path.join(ROOT_DIR, 'etc', 'examples', 'workflows', f"{name}.json")) as f:
        return json.load(f)


def templates() -> list[str]:
    return sorted(f[:-len('.json')] for f in os.listdir(os.path.join(ROOT_DIR, 'etc', 'examples', 'workflows')))


class Setup_Server(Web_Server):
    """A new installation: only the example workflow, the project `test` and a fake ssh"""

    def __init__(self, tmp_path, workflows=None, users=None, **kwargs):
        bin_dir = tmp_path / 'bin'
        home = tmp_path / 'home'
        bin_dir.mkdir()
        home.mkdir()
        self.home = str(home)
        self.ssh_calls = str(tmp_path / 'ssh-calls')
        (bin_dir / 'ssh').write_text(SSH.format(calls=self.ssh_calls, home=home))
        (bin_dir / 'ssh').chmod(0o755)

        super().__init__(workflows={'parallel_example': read_example('parallel_example')} if workflows is None else workflows,
                         users={'boss': BOSS} if users is None else users, env={'PATH': f"{bin_dir}:{os.environ['PATH']}"}, **kwargs)
        self.set_default_project('test')

    def copy_sample_notifications(self):
        # Like setup3.13.sh until 4.2.1
        shutil.copy(self.path('etc', 'examples', 'notifications.json'), self.path('etc', 'notifications.json'))

    def set_default_project(self, project: str):
        with open(self.path('webapp', 'etc', 'global_cfg.py'), 'a') as f:
            f.write(f"\nC_DEFAULT_PROJECT = '{project}'\n")

    def get_ssh_calls(self) -> list[str]:
        if not os.path.exists(self.ssh_calls):
            return []
        with open(self.ssh_calls) as f:
            return f.read().splitlines()

    def workflow_files(self) -> list[str]:
        return sorted(os.listdir(self.path('etc', 'workflows')))


@pytest.fixture
def start(tmp_path):
    servers = []

    def start_server(**kwargs) -> Setup_Server:
        server = Setup_Server(tmp_path, **kwargs)
        servers.append(server)
        return server.start()

    yield start_server
    for server in servers:
        server.close()


def items(client) -> dict:
    """{id: (status, text)} of the points of the page"""

    status, _, page = client.get('/settings/setup', headers=HTML)
    assert status == 200
    found = {}
    for id, state, content in re.findall(r'<li data-setup-item="([^"]+)" data-status="([^"]+)">(.*?)\n            </li>', page, re.S):
        found[id] = (state, html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', content))))
    return found


def create(client, template: str, **values):
    return client.post_json('/api/setup/workflow', {'template': template, 'values': values})


def run_checks(client) -> dict:
    status, data = client.post_json('/api/setup/checks')
    assert status == 200, data
    return {check['name']: (check['status'], check['text']) for check in data['checks']}


#-------------------------------------------------------------------------
# The points of the page
#-------------------------------------------------------------------------

def test_only_for_administrators(start):

    server = start(users={'boss': BOSS, 'intern': {'permissions': {'general': [p for p in ALL if p != 'admin'], 'workflows': {}}}})
    intern = server.client('intern')

    assert intern.get('/settings/setup')[0] == 403
    for path, body in [('/api/setup/checks', {}), ('/api/setup/test_deployment', {}),
                       ('/api/setup/workflow', {'template': 'parallel_example', 'values': {'name': 'x', 'project': 'x'}}),
                       ('/api/setup/workflow/preview', {'template': 'parallel_example', 'values': {'name': 'x', 'project': 'x'}})]:
        assert intern.post(path, body)[0] == 403, path

    assert server.workflow_files() == ['parallel_example.json']
    # Without deployments, only administrators get the link
    assert 'data-setup-link' not in intern.get('/', headers=HTML)[2]


def test_new_installation_shows_its_open_points_and_later_ok(start):

    server = start(users={'boss': BOSS, 'myuser': SAMPLE})
    boss = server.client('boss')
    server.copy_sample_notifications()

    before = items(boss)
    assert before['administrators'][0] == 'ok' and 'BOSS, MYUSER' in before['administrators'][1]
    assert before['sample-user'][0] == 'warning'
    assert before['workflows'][0] == 'open' and 'Only the example parallel_example' in before['workflows'][1]
    assert before['default-project'][0] == 'ok'
    assert before['processing'][0] == 'ok' and before['retention'][0] == 'ok'
    assert before['two-factor'][0] == 'warning'
    # Of an older version
    assert before['notifications'][0] == 'warning' and 'Nothing is sent with mail, teams' in before['notifications'][1]
    assert boss.get('/settings', headers=HTML)[2].count('(sample address of the template: nothing is sent)') == 2
    assert 'sample-values' not in before and 'invalid-workflows' not in before

    # All corrected, without a restart
    assert create(boss, 'deploy_2_test', name='erp_release', project='erp', **VALUES)[0] == 200
    boss.post_json('/api/save_permissions', {'deleted_users': ['myuser']})
    os.remove(server.path('etc', 'notifications.json'))

    after = items(boss)
    assert after['workflows'] == ('ok', ' ok Your workflows erp_release Workflows ')
    assert 'sample-user' not in after
    assert after['notifications'][0] == 'ok' and 'Not used' in after['notifications'][1]
    assert after['administrators'][0] == 'ok' and 'Only BOSS' in after['administrators'][1]
    assert 'sample-values' not in after


def test_problems_of_the_configuration(start):

    server = start(workflows={'broken': {'name': 'broken'}, 'rollback_deployment': read_example('rollback_deployment')})
    server.write_app_settings({'C_PROCESSING_MODE': 'service'})
    with open(server.path('etc', 'notifications.json'), 'w') as f:
        f.write('{"channels": 1}')

    found = items(server.client('boss'))
    assert found['invalid-workflows'][0] == 'open' and 'broken.json: No default_project name' in found['invalid-workflows'][1]
    assert found['sample-values'][0] == 'open' and 'rollback_deployment: ROLLBACK: host = test400, ROLLBACK: remote_dir = /home/deploy/target' in found['sample-values'][1]
    assert found['default-project'][0] == 'open' and "No workflow has the project 'test'" in found['default-project'][1]
    assert found['processing'][0] == 'open' and 'The processing service is not running' in found['processing'][1]
    assert found['notifications'][0] == 'open'


def test_no_workflow_at_all(start):

    server = start(workflows={})
    boss = server.client('boss')

    assert items(boss)['workflows'][0] == 'open'
    page = boss.get('/settings/setup', headers=HTML)[2]
    # Nothing to check and nothing to start
    assert 'data-action="run-setup-checks"' not in page and 'data-action="start-test-deployment"' not in page
    assert boss.post_json('/api/setup/test_deployment')[0] == 404
    assert run_checks(boss) == {}


def test_sample_directories_alone_are_no_problem_if_they_exist(tmp_path):
    """They are usual names: an installation may really use them"""

    from unittest.mock import patch
    from modules import workflow_template

    wf = {'name': 'own', 'stages': [{'name': 'SAVE', 'host': 'localhost', 'build_dir': '/home/deploy/build'},
                                    {'name': 'DEPLOY', 'host': 'prod400', 'build_dir': '/home/deploy/build', 'remote_dir': '/home/deploy/target'}]}

    with patch.object(workflow_template.os.path, 'isdir', return_value=False):
        assert workflow_template.get_leftover_samples([wf]) == {'own': ['SAVE: build_dir = /home/deploy/build', 'DEPLOY: build_dir = /home/deploy/build']}
    with patch.object(workflow_template.os.path, 'isdir', return_value=True):
        assert workflow_template.get_leftover_samples([wf]) == {}
        wf['stages'][1]['host'] = 'test400'
        assert 'DEPLOY: host = test400' in workflow_template.get_leftover_samples([wf])['own']


def test_link_on_the_empty_list_only_until_the_first_deployment(start):

    server = start()
    boss = server.client('boss')
    assert 'href="/settings/setup" data-setup-link' in boss.get('/', headers=HTML)[2]

    boss.create_deployment('parallel_example')
    create(boss, 'parallel_example', name='other', project='other')
    assert 'No deployments in this project yet' in boss.get('/project/other', headers=HTML)[2]
    assert 'data-setup-link' not in boss.get('/project/other', headers=HTML)[2]


#-------------------------------------------------------------------------
# Checks
#-------------------------------------------------------------------------

def checked_workflow(build_dir: str, marker: str='marker.run') -> dict:
    return {'name': 'checked', 'default_project': 'checked',
            'hooks': {'stage_failed': ['pre.no_hook']},
            'step_action': [{'processing_step': step, 'environment': 'SCRIPT', 'execute': execute} for step, execute in
                            {'marker': marker, 'no_file': 'nofile.run', 'no_function': 'pre.nothing', 'broken': 'broken.run', 'exits': 'exits.run'}.items()],
            'stages': [{'name': 'START', 'host': 'localhost', 'build_dir': build_dir, 'processing_steps': ['marker', 'no_file', 'no_function', 'broken', 'exits'], 'next_stages': ['MISSING']},
                       {'name': 'MISSING', 'host': 'unknown400', 'build_dir': '/no/such/directory', 'remote_dir': '/home/x', 'next_stages': ['OPTION']},
                       {'name': 'OPTION', 'host': '-oProxyCommand=touch /tmp/ir-owned', 'next_stages': ['PROD']},
                       {'name': 'PROD', 'host': 'prod400', 'remote_dir': 'target', 'next_stages': ['PROD2']},
                       {'name': 'PROD2', 'host': 'prod400', 'remote_dir': "~/it's missing", 'next_stages': ['END']},
                       {'name': 'END'}]}


def test_checks_only_with_the_button_and_with_the_reason(start, tmp_path):

    server = start(workflows={'checked': checked_workflow(str(tmp_path))})
    os.mkdir(os.path.join(server.home, 'target'))
    marker = str(tmp_path / 'marker')
    for name, content in {'marker': f"open({marker!r}, 'w').close()\ndef run(meta_file, stage, action): pass\n",
                          'broken': 'import does_not_exist\n', 'exits': 'raise SystemExit(3)\n'}.items():
        with open(server.path('scripts', f"{name}.py"), 'w') as f:
            f.write(content)

    boss = server.client('boss')
    page = boss.get('/settings/setup', headers=HTML)[2]
    assert len(re.findall(r'<tr data-check="\w+" data-status="not checked">', page)) == 11
    # Opening the page starts no command and loads no script
    assert server.get_ssh_calls() == [] and not os.path.exists(marker)

    result = run_checks(boss)
    assert os.path.exists(marker)

    assert result[str(tmp_path)] == ('ok', '')
    assert result['/no/such/directory'][0] == 'open' and "doesn't exist" in result['/no/such/directory'][1]
    assert result['marker.run'] == ('ok', '')
    assert result['nofile.run'] == ('open', 'Script file scripts/nofile.py not found')
    assert result['pre.nothing'][0] == 'open' and result['pre.no_hook'][0] == 'open'
    assert 'ModuleNotFoundError' in result['broken.run'][1] and 'SystemExit' in result['exits.run'][1]
    assert result['unknown400'][0] == 'open' and 'Could not resolve hostname' in result['unknown400'][1] and 'ssh unknown400' in result['unknown400'][1]
    assert result['prod400'][0] == 'open' and result['prod400'][1].endswith("there is no directory ~/it's missing")
    # An option of ssh as host is never called
    assert result['-oProxyCommand=touch /tmp/ir-owned'] == ('open', 'This is not a valid host name. It has not been called.')
    assert len(server.get_ssh_calls()) == 2
    assert all('BatchMode=yes' in call and 'ConnectTimeout=' in call for call in server.get_ssh_calls())

    os.mkdir(os.path.join(server.home, "it's missing"))
    assert run_checks(boss)['prod400'] == ('ok', 'The login works, the directory exists')


def test_a_host_without_answer_does_not_block_the_page(start):

    from concurrent.futures import ThreadPoolExecutor
    from modules import setup_checks

    server = start(workflows={'slow': {'name': 'slow', 'default_project': 'test', 'stages': [{'name': 'START', 'host': 'hanging', 'next_stages': ['END']}, {'name': 'END'}]}})
    boss, other = server.client('boss'), server.client('boss')

    with ThreadPoolExecutor(1) as executor:
        started = time.time()
        checks = executor.submit(run_checks, boss)
        while not server.get_ssh_calls():
            assert time.time() - started < 10
            time.sleep(0.05)

        # Meanwhile: other requests work, a second run is refused
        before = time.time()
        assert other.get('/settings/setup', headers=HTML)[0] == 200
        assert time.time() - before < 5
        status, data = other.post_json('/api/setup/checks')
        assert status == 409 and 'already running' in data['message']

        result = checks.result(timeout=setup_checks.SSH_TIMEOUT_SECONDS + 15)

    assert result['hanging'][0] == 'open' and 'No answer within' in result['hanging'][1]


#-------------------------------------------------------------------------
# Workflow from a template
#-------------------------------------------------------------------------

def test_workflow_of_each_template_differs_only_in_the_values(start):

    server = start(workflows={})
    boss = server.client('boss')

    for template in templates():
        original = read_example(template)
        has = {field for stage in original['stages'] for field in VALUES if stage.get(field) not in (None, 'localhost')}
        values = {'name': f"My_{template}", 'project': f"p_{template}", **{field: VALUES[field] for field in has}}

        status, preview = boss.post_json('/api/setup/workflow/preview', {'template': template, 'values': values})
        assert status == 200 and preview['warnings'] == [], preview
        assert f"my_{template}.json" not in server.workflow_files()

        status, data = create(boss, template, **values)
        assert status == 200, data
        with open(server.path('etc', 'workflows', f"my_{template}.json")) as f:
            created = json.load(f)
        assert created == preview['workflow']
        # Like the template, so the processing service of another user can read it too
        assert os.stat(server.path('etc', 'workflows', f"my_{template}.json")).st_mode & 0o777 == os.stat(server.path('etc', 'examples', 'workflows', f"{template}.json")).st_mode & 0o777

        expected = {**original, 'name': f"my_{template}", 'default_project': f"p_{template}"}
        for stage in expected['stages']:
            for field in VALUES:
                if stage.get(field) not in (None, 'localhost'):
                    stage[field] = VALUES[field]
        assert created == expected

        assert boss.create_deployment(f"my_{template}") > 0


def test_each_template_has_one_sample_per_field():
    """docs/features/setup-page.md, decision 3: one value of the form counts for all stages"""

    from modules import workflow_template

    assert sorted(workflow_template.get_templates()) == templates()
    for name, template in workflow_template.get_templates().items():
        assert all(len(values) == 1 for values in workflow_template.get_samples(template).values()), name


@pytest.fixture(scope='module')
def server(tmp_path_factory):
    s = Setup_Server(tmp_path_factory.mktemp('setup')).start()
    yield s
    s.close()


@pytest.mark.parametrize('field, value', [
    ('host', '-oProxyCommand=x'), ('host', 'a b'), ('host', 'a;b'), ('host', 'user@host'), ('host', 'a\nb'), ('host', ''), ('host', 7), ('host', None),
    ('build_dir', '../x'), ('build_dir', 'x'), ('build_dir', '/a/../b'), ('build_dir', '/'), ('build_dir', '//'), ('build_dir', '/a b'), ('build_dir', '/a;b'),
    ('remote_dir', '/a/$(id)'), ('remote_dir', '~/x'), ('remote_dir', "/a'b"), ('remote_dir', '/a/.'), ('remote_dir', '/a\n/b'),
    ('name', '../x'), ('name', 'a/b'), ('name', '-a'), ('name', 'a.b'), ('name', 'ä'), ('name', 'a' * 65), ('name', ''),
    ('project', '../x'), ('project', 'a b'), ('project', '-x'), ('project', []),
    ('step_action', 'x'),
])
def test_invalid_values_are_refused(server, field, value):

    before = server.workflow_files()
    values = {'name': 'invalid', 'project': 'invalid', **VALUES, field: value}
    boss = server.client('boss')

    for path in ['/api/setup/workflow/preview', '/api/setup/workflow']:
        status, data = boss.post_json(path, {'template': 'deploy_2_test', 'values': values})
        assert status == 422 and data['message'], data

    assert server.workflow_files() == before


def test_unknown_templates_and_wrong_requests(server):

    boss = server.client('boss')
    for template in ['nothing', '../workflows/parallel_example', '', None, ['x']]:
        assert create(boss, template, name='x', project='x')[0] == 404, template
    assert boss.post_json('/api/setup/workflow', {'template': 'parallel_example'})[0] == 422
    assert boss.post_json('/api/setup/workflow', {'template': 'parallel_example', 'values': []})[0] == 422
    # The template has no target host
    assert create(boss, 'parallel_example', name='x', project='x', host='prod400')[0] == 422


def test_an_existing_workflow_is_never_changed(server):

    boss = server.client('boss')
    invalid = server.path('etc', 'workflows', 'Invalid_File.json')
    with open(invalid, 'w') as f:
        f.write('{')

    try:
        with open(server.path('etc', 'workflows', 'parallel_example.json')) as f:
            before = f.read()

        # The name of a workflow and the name of an (invalid) file, without case
        for name in ['parallel_example', 'Parallel_Example', 'invalid_file']:
            assert create(boss, 'parallel_example', name=name, project='x')[0] == 409, name
            assert boss.post_json('/api/setup/workflow/preview', {'template': 'parallel_example', 'values': {'name': name, 'project': 'x'}})[0] == 409

        with open(server.path('etc', 'workflows', 'parallel_example.json')) as f:
            assert f.read() == before
        with open(invalid) as f:
            assert f.read() == '{'
    finally:
        os.remove(invalid)


def test_two_requests_at_the_same_time_create_one_workflow(server):

    from concurrent.futures import ThreadPoolExecutor

    clients = [server.client('boss') for _ in range(6)]
    with ThreadPoolExecutor(len(clients)) as executor:
        results = list(executor.map(lambda c: create(c[1], 'parallel_example', name='same', project=f"p{c[0]}")[0], enumerate(clients)))

    assert sorted(results) == [200, 409, 409, 409, 409, 409]


def test_preview_warns_about_a_used_project(server):

    status, data = server.client('boss').post_json('/api/setup/workflow/preview', {'template': 'deploy_2_test', 'values': {'name': 'erp', 'project': 'test', **VALUES}})
    assert status == 200
    assert len(data['warnings']) == 1 and "'test' is already used by parallel_example" in data['warnings'][0]


def test_token_can_not_create_a_workflow(server):

    boss = server.client('boss')
    status, token = boss.post_json('/api/v2/tokens', {'name': 'setup test', 'scope': 'write'})
    assert status in (200, 201), token

    client = server.client()
    client.headers['Authorization'] = f"Bearer {token['token']}"
    status, data = create(client, 'parallel_example', name='by_token', project='by_token')
    assert status == 403, data
    assert 'by_token.json' not in server.workflow_files()


def test_creating_needs_a_recent_code_and_is_in_the_audit_log(start):

    server = start(settings='C_2FA_STEP_UP_MINUTES = 0.02\n')
    boss = server.client('boss')

    secret = boss.post_json('/api/mfa/setup')[1]['secret']
    step = totp.get_step()
    status, data = boss.post_json('/api/mfa/enable', {'code': totp.get_code(secret, step)})
    assert status == 200, data
    assert items(boss)['two-factor'][0] == 'ok'

    # The code has been entered more than 1.2 seconds ago
    time.sleep(1.5)
    status, data = create(boss, 'deploy_2_test', name='erp', project='erp', **VALUES)
    assert status == 403 and data['step_up'] is True
    assert server.workflow_files() == ['parallel_example.json']

    assert boss.post_json('/api/mfa/verify', {'code': totp.get_code(secret, step + 1)})[0] == 200
    assert create(boss, 'deploy_2_test', name='erp', project='erp', **VALUES)[0] == 200

    lines = [line for line in boss.get('/settings/audit.csv')[2].splitlines() if ',workflow_created,' in line]
    assert len(lines) == 1
    for value in ['boss', 'erp', 'deploy_2_test', *VALUES.values()]:
        assert value in lines[0]


#-------------------------------------------------------------------------
# Test deployment
#-------------------------------------------------------------------------

def test_test_deployment_runs_its_first_stage(start):

    server = start()
    boss = server.client('boss')

    status, data = boss.post_json('/api/setup/test_deployment')
    assert status == 200, data
    assert boss.wait_for_stage(data['meta_file_id'], 'START')['status'] == 'finished'
    assert boss.get_deployment(data['meta_file_id'])['general']['project'] == 'test'

    # Deployments of the example don't wait for each other
    assert boss.post_json('/api/setup/test_deployment')[0] == 200


def test_open_test_deployment_blocks_the_next_one(start):
    """The example of an older installation: as long as a deployment is open, the next one would wait for it"""

    example = read_example('parallel_example')
    del example['parallel_deployment_execution_allowed']
    server = start(workflows={'parallel_example': example})
    boss = server.client('boss')

    status, data = boss.post_json('/api/setup/test_deployment')
    assert status == 200, data
    assert boss.wait_for_stage(data['meta_file_id'], 'START')['status'] == 'finished'

    status, data = boss.post_json('/api/setup/test_deployment')
    assert status == 409 and 'has an open deployment' in data['message']
    page = boss.get('/settings/setup', headers=HTML)[2]
    assert re.search(r'data-action="start-test-deployment"\s+aria-disabled="true"', page)


def test_test_deployment_needs_the_permissions(start):

    server = start(users={'boss': {'permissions': {'general': ['admin', 'read', 'start workflow'], 'workflows': {}}}})
    boss = server.client('boss')

    status, data = boss.post_json('/api/setup/test_deployment')
    assert status == 409 and "Needs the permission 'run'" in data['message']
    # Nothing has been created
    assert 'data-setup-link' in boss.get('/', headers=HTML)[2]


def test_workflows_of_the_tests_are_reported_as_own(start):
    server = start(workflows=WORKFLOWS)
    assert items(server.client('boss'))['workflows'][0] == 'ok'
