"""Read or write is decided by the route, not by the HTTP method (docs/bugfixes/token-scope-by-http-method.md)"""
import json, os, subprocess, sys

import pytest

from web_server import Web_Server


# A custom route of an older installation: without a declaration its method decides, with a warning
UNDECLARED_ROUTE = '''
from fastapi import Request
from index import app


def kind_test_undeclared(request: Request, value: str):
    return {'value': value}


app.add_api_route('/custom/kind_test_undeclared/{value}', kind_test_undeclared, methods=['GET', 'POST'])
'''

# A custom route which declares that it writes, also with GET
DECLARED_ROUTE = '''
from fastapi import Request
from index import app
from web_modules import route_kind

CALLS = []


@route_kind.write
def kind_test_write(request: Request):
    CALLS.append(1)
    return {'calls': len(CALLS)}


@route_kind.read
def kind_test_read(request: Request):
    return {'calls': len(CALLS)}


app.add_api_route('/custom/kind_test_write', kind_test_write, methods=['GET'])
app.add_api_route('/custom/kind_test_read', kind_test_read, methods=['POST'])
'''

# The actions of the Web API v1 which still accept GET (for API clients)
V1_GET_ACTIONS = [
    '/api/cancel_deployment/{id}',
    '/api/reset_deployment_status/{id}',
    '/api/start_workflow/hidden_wf',
    '/api/create_deployment/hidden_wf',
    '/api/run_stage/{id}/{stage}/continue',
    '/api/reset_stage_status/{id}/{stage}',
    '/api/reset_last_finished_stage/{id}/{stage}',
    '/api/set_check_error/{id}/{stage}/1/false',
    '/api/cancel_job/1',
]


@pytest.fixture(scope='module')
def server():
    s = Web_Server()
    with open(os.path.join(s.web_dir, 'custom', 'routes', 'kind_test_undeclared.py'), 'w') as f:
        f.write(UNDECLARED_ROUTE)
    with open(os.path.join(s.web_dir, 'custom', 'routes', 'kind_test_declared.py'), 'w') as f:
        f.write(DECLARED_ROUTE)
    s.start()
    yield s
    s.close()


def token_client(server, scope: str):
    status, _, text = server.client('boss').request('POST', '/api/v2/tokens', body={'name': f"kind test {scope} {os.urandom(4).hex()}", 'scope': scope})
    assert status == 201, text
    client = server.client()
    client.headers['Authorization'] = f"Bearer {json.loads(text)['token']}"
    client.origin = None
    return client


def new_deployment(server) -> tuple[int, int]:
    boss = server.client('boss')
    deployment = boss.create_deployment('hidden_wf')
    stage = boss.get_deployment(deployment)['general']['open_stages'][0]['id']
    return deployment, stage


def state(server, deployment: int) -> str:
    return json.dumps(server.client('boss').get_deployment(deployment), sort_keys=True)


def count_deployments(server) -> int:
    status, _, text = server.client('boss').get('/api/v2/deployments?limit=500')
    assert status == 200, text
    return len(json.loads(text)['items'])



@pytest.mark.parametrize('path', V1_GET_ACTIONS)
def test_read_token_cannot_act_with_get(server, path):

    reader = token_client(server, 'read')
    deployment, stage = new_deployment(server)
    before, deployments = state(server, deployment), count_deployments(server)

    status, _, text = reader.get(path.format(id=deployment, stage=stage))

    assert status == 403, text
    assert "scope 'read'" in text
    assert state(server, deployment) == before
    assert count_deployments(server) == deployments



def test_read_token_reads_with_post(server):

    reader = token_client(server, 'read')
    deployment, _ = new_deployment(server)
    details = server.client('boss').get_deployment(deployment)['general']

    status, _, text = reader.post(f"/api/get_meta_file_json/{deployment}")
    assert status == 200, text
    status, _, text = reader.post('/api/list_deployments/seq')
    assert status == 200, text
    status, _, text = reader.post(f"/show_details/{details['project']}/{details['deploy_version']}")
    assert status == 200, text
    status, _, text = reader.post(f"/show_details/{deployment}")
    assert status == 200, text



def test_write_token_still_acts_with_get(server):

    writer = token_client(server, 'write')
    deployment, _ = new_deployment(server)

    status, headers, text = writer.get(f"/api/cancel_deployment/{deployment}")

    assert status == 200, text
    assert headers.get('deprecation') == 'true'
    assert server.client('boss').get_deployment(deployment)['general']['status'] == 'canceled'



def test_custom_route_without_declaration_follows_its_method(server):

    reader = token_client(server, 'read')

    assert reader.get('/custom/kind_test_undeclared/abc')[0] == 200
    status, _, text = reader.post('/custom/kind_test_undeclared/abc')
    assert status == 403, text

    status, _, page = server.client('boss').get('/settings', headers={'Accept': 'text/html'})
    assert status == 200
    assert 'data-custom-routes-undeclared' in page
    assert '/custom/kind_test_undeclared/{value}' in page
    # Declared routes are not listed
    assert '/custom/kind_test_write' not in page



def test_custom_route_declared_write(server):

    reader = token_client(server, 'read')
    status, _, text = reader.get('/custom/kind_test_write')
    assert status == 403, text
    # A route declared read may also use POST
    status, _, text = reader.post('/custom/kind_test_read')
    assert status == 200, text
    calls = json.loads(text)['calls']

    boss = server.client('boss')
    assert boss.get('/custom/kind_test_write')[0] == 403
    assert boss.get('/custom/kind_test_write', headers={'Origin': 'https://evil.example'})[0] == 403
    assert json.loads(reader.post('/custom/kind_test_read')[2])['calls'] == calls

    status, _, text = boss.get('/custom/kind_test_write', headers={'Origin': boss.origin})
    assert status == 200, text
    assert json.loads(text)['calls'] == calls + 1



def test_get_action_with_a_session_needs_the_own_origin(server):

    boss = server.client('boss')
    deployment, _ = new_deployment(server)

    assert boss.get(f"/api/cancel_deployment/{deployment}", headers={'Origin': 'https://evil.example'})[0] == 403
    assert boss.get_deployment(deployment)['general']['status'] == 'ready'

    # A page which reads still works without an origin (a link, the address bar)
    assert boss.get("/api/get_projects")[0] == 200

    status, _, text = boss.get(f"/api/cancel_deployment/{deployment}", headers={'Referer': f"{boss.origin}/"})
    assert status == 200, text
    assert boss.get_deployment(deployment)['general']['status'] == 'canceled'



CHECK_ROUTES = '''
import json
from index import app
from web_modules import route_kind

checked, missing = [], []
for route in app.routes:
    if not hasattr(route, 'endpoint') or route_kind.is_custom(route):
        continue
    checked.append(route.path)
    if route_kind.get_declared_kind(route) is None:
        missing.append(route_kind.get_route_text(route))
print(json.dumps({'checked': checked, 'missing': missing}))
'''


def test_every_route_of_the_web_app_declares_its_kind():
    """Deny by default: a new route without a declaration counts as write. The test makes sure that none is forgotten."""

    s = Web_Server()
    try:
        result = subprocess.run([sys.executable, '-c', CHECK_ROUTES], cwd=s.web_dir, env=s.get_environment(),
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
        routes = json.loads(result.stdout.strip().splitlines()[-1])
        assert routes['missing'] == []
        assert {'/api/cancel_deployment/{meta_file_id}', '/api/v2/deployments', '/mcp', '/openapi.json'} <= set(routes['checked'])
    finally:
        s.close()
