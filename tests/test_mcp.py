"""MCP server (docs/features/mcp-server.md): /mcp, its tools and the search of deployments"""
import json, os, sqlite3, uuid

import pytest

from web_server import USERS, WORKFLOWS, Web_Server
from test_api_v2 import bearer, call, create, get, stage_id


FAIL_WF = {
    'name': 'fail_mcp',
    'default_project': 'failmcp',
    'step_action': [{'processing_step': 'broken', 'environment': 'PASE', 'execute': 'echo started; echo broken >&2; exit 3', 'check_error': True}],
    'stages': [
        {'name': 'START', 'next_stages': ['END'], 'host': 'localhost', 'processing_steps': ['broken']},
        {'name': 'END'},
    ],
}

# The custom data of a deployment by the OBI extension (docs/features/mcp-server.md#search-of-deployments)
EXAMPLE = {
    'timestamp': '2026-12-14 14:36:58.108725',
    'package': {'name': 'abc-12-new-invoice', 'description': 'INV001R: new invoice layout; INV002R starts 2027-01-01'},
    'git': {'branch': 'abc-12-new-invoice', 'commit': '1e4a16c7b8f7d04f9ce4371d2539f4f7a8fd8179'},
    'jira': {'ticket-id': 'ABC-12'},
}

READ_TOOLS = ['list_projects', 'list_workflows', 'list_deployments', 'get_deployment', 'get_history', 'get_jobs', 'get_step_log', 'get_object',
              'get_object_source', 'get_compile_list', 'search_objects', 'get_object_lifecycle', 'list_object_events', 'health']



@pytest.fixture(scope='module')
def server():
    s = Web_Server(workflows={**WORKFLOWS, 'fail_mcp': FAIL_WF}, users=USERS, settings="C_MCP_ENABLED = True\n").start()
    yield s
    s.close()



def new_token(server, user: str, scope: str='read') -> str:
    status, created, _ = call(server.client(user), 'POST', '/api/v2/tokens', {'name': f"MCP {uuid.uuid4().hex[:8]}", 'scope': scope})
    assert status == 201, created
    return created['token']



class Mcp:
    """A client of the MCP server, like Claude Code: JSON-RPC with POST /mcp and the token"""

    def __init__(self, server, token: str|None, client=None):
        self.client = client or (bearer(server, token) if token else server.client())
        self.next_id = 0


    def send(self, message, headers: dict|None=None) -> tuple[int, dict|None]:
        status, _, text = self.client.request('POST', '/mcp', body=message, headers=headers)
        return status, json.loads(text) if text else None


    def rpc(self, method: str, params: dict|None=None, headers: dict|None=None) -> tuple[int, dict|None]:
        self.next_id += 1
        return self.send({'jsonrpc': '2.0', 'id': self.next_id, 'method': method, 'params': params or {}}, headers=headers)


    def tool(self, tool_name: str, /, **arguments) -> tuple[bool, dict|str]:
        """(isError, the answer as JSON, or the message of the error). Positional: a tool can have an argument `name`"""

        status, answer = self.rpc('tools/call', {'name': tool_name, 'arguments': arguments})
        assert status == 200 and 'result' in answer, answer
        result = answer['result']
        text = result['content'][0]['text']
        return result['isError'], text if result['isError'] else json.loads(text)


    def ok(self, tool_name: str, /, **arguments) -> dict:
        is_error, answer = self.tool(tool_name, **arguments)
        assert not is_error, answer
        return answer



@pytest.fixture(scope='module')
def boss(server) -> Mcp:
    return Mcp(server, new_token(server, 'boss'))


@pytest.fixture(scope='module')
def stranger(server) -> Mcp:
    """May only read seq_wf"""
    return Mcp(server, new_token(server, 'stranger'))



def db(server):
    conn = sqlite3.connect(os.path.join(server.directory, 'var', 'app.sqlite'), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn



#---------------------------------------------------------
# Protocol
#---------------------------------------------------------

def test_initialize_ping_and_tools(boss):

    status, answer = boss.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}})
    assert status == 200, answer
    assert answer['id'] == boss.next_id and answer['jsonrpc'] == '2.0'
    result = answer['result']
    assert result['protocolVersion'] == '2025-06-18'
    assert result['capabilities'] == {'tools': {'listChanged': False}}
    assert result['serverInfo']['name'] == 'i-releaser'
    assert 'instructions' in result

    # Another version: the newest the server knows
    assert boss.rpc('initialize', {'protocolVersion': '1999-01-01'})[1]['result']['protocolVersion'] == '2025-11-25'

    # A notification has no answer
    status, answer = boss.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    assert (status, answer) == (202, None)

    assert boss.rpc('ping')[1]['result'] == {}

    tools = boss.rpc('tools/list')[1]['result']['tools']
    assert sorted(tool['name'] for tool in tools) == sorted(READ_TOOLS)
    for tool in tools:
        assert tool['description'] and tool['annotations']['readOnlyHint'] is True, tool
        schema = tool['inputSchema']
        assert schema['type'] == 'object' and schema['additionalProperties'] is False, tool

    search = next(tool for tool in tools if tool['name'] == 'list_deployments')
    assert 'ticket' in search['inputSchema']['properties']['search']['description']
    assert next(tool for tool in tools if tool['name'] == 'get_step_log')['inputSchema']['required'] == ['id', 'step_id']



def test_protocol_errors(server, boss):

    assert boss.rpc('resources/list')[1]['error']['code'] == -32601

    status, answer = boss.send([{'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}])
    assert status == 400 and answer['error']['code'] == -32600

    status, _, text = boss.client.request('POST', '/mcp', body=None, headers={'Content-Type': 'application/json'})
    assert status == 400 and json.loads(text)['error']['code'] == -32700

    assert boss.send({'jsonrpc': '2.0', 'id': True, 'method': 'ping'})[1]['error']['code'] == -32600
    assert boss.rpc('tools/call', {'name': 'no_such_tool'})[1]['error']['code'] == -32602
    assert boss.rpc('tools/call', {'name': 'list_projects', 'arguments': []})[1]['error']['code'] == -32602
    assert boss.send({'jsonrpc': '2.0', 'id': 6, 'method': 'tools/list', 'params': []})[1]['error']['code'] == -32602

    # A response of the client: accepted, no answer
    assert boss.send({'jsonrpc': '2.0', 'id': 5, 'result': {}}) == (202, None)

    status, answer = boss.rpc('ping', headers={'MCP-Protocol-Version': '1999-01-01'})
    assert status == 400 and answer['error']['code'] == -32600
    assert boss.rpc('ping', headers={'MCP-Protocol-Version': '2025-06-18'})[0] == 200

    status, _, text = boss.client.request('POST', '/mcp', body={'jsonrpc': '2.0', 'id': 1, 'method': 'ping', 'params': {'x': 'y' * 300_000}})
    assert status == 413, text



def test_only_with_a_token(server, boss):

    # No login
    assert Mcp(server, None).rpc('ping')[0] == 401
    # The session of the web app
    status, answer = Mcp(server, None, client=server.client('boss')).rpc('ping')
    assert status == 403 and 'API token' in answer['message'], answer
    # An invalid token
    assert Mcp(server, 'irt_invalid').rpc('ping')[0] == 401

    # GET: no SSE stream
    status, _, text = boss.client.request('GET', '/mcp')
    assert status == 405 and json.loads(text)['status'] == 'error'

    # The Origin of another site (DNS rebinding)
    other = Mcp(server, new_token(server, 'boss'))
    other.client.origin = 'http://evil.example.com'
    status, answer = other.rpc('ping')
    assert status == 403 and 'origin' in answer['message'], answer



def test_a_write_token_can_use_it_as_well(server):

    writer = Mcp(server, new_token(server, 'boss', scope='write'))
    assert sorted(tool['name'] for tool in writer.rpc('tools/list')[1]['result']['tools']) == sorted(READ_TOOLS)
    assert writer.ok('list_projects')['items']



def test_disabled():

    s = Web_Server(workflows=WORKFLOWS, users=USERS).start()
    try:
        status, answer = Mcp(s, new_token(s, 'boss')).rpc('ping')
        assert status == 404 and answer['status'] == 'error', answer
    finally:
        s.close()



#---------------------------------------------------------
# Tools
#---------------------------------------------------------

@pytest.fixture(scope='module')
def failed(server) -> dict:
    """A deployment whose stage START has failed, with objects"""

    from test_web_pages import add_objects

    web = server.client('boss')
    deployment = create(web, 'fail_mcp', custom_data={'ticket': 'FAIL-1'})
    deployment_id = deployment['general']['id']
    add_objects(server, deployment_id, [(1, 'orders', 'new'), (2, 'customer', 'failed')])

    status, _, text = web.request('POST', f"/api/v2/deployments/{deployment_id}/stages/{stage_id(deployment, 'START')}/runs", body={})
    assert status == 202, text
    web.wait_for_stage(deployment_id, 'START')

    return get(web, deployment_id)



def test_failed_deployment(server, boss, failed):

    summary = boss.ok('get_deployment', id=failed['general']['id'])

    assert (summary['id'], summary['project'], summary['workflow'], summary['custom_data']) == (failed['general']['id'], 'failmcp', 'fail_mcp', {'ticket': 'FAIL-1'})
    start = summary['stages'][0]
    assert (start['name'], start['status'], start['four_eyes_check']) == ('START', 'failed', False)
    assert start['step_counts'] == {'failed': 1}
    assert [step['processing_step'] for step in start['failed_steps']] == ['broken']
    step_id = start['failed_steps'][0]['id']
    assert [step['id'] for step in start['steps']] == [step_id]

    assert summary['objects']['total'] == 2 and summary['objects']['by_status'] == {'new': 1, 'failed': 1}
    assert {obj['name'] for obj in summary['objects']['items']} == {'orders', 'customer'}

    runs = boss.ok('get_step_log', id=summary['id'], step_id=step_id)['items']
    assert 'started' in runs[-1]['stdout'] and 'broken' in runs[-1]['stderr']
    assert runs[-1]['status'] == 'failed'



def test_each_tool_with_and_without_permission(server, boss, stranger, failed):

    deployment = failed['general']['id']
    step = boss.ok('get_deployment', id=deployment)['stages'][0]['steps'][0]['id']
    obj = next(o for o in failed['objects'] if o['name'] == 'orders')
    lifecycle = {'project': 'failmcp', 'prod_lib': 'prodlib', 'name': 'orders', 'type': 'file', 'attribute': 'pf'}

    calls = {
        'get_deployment': {'id': deployment},
        'get_history': {'id': deployment},
        'get_jobs': {'id': deployment},
        'get_step_log': {'id': deployment, 'step_id': step},
        'get_object': {'id': deployment, 'object_id': obj['id']},
        'get_object_source': {'id': deployment, 'object_id': obj['id']},
    }

    for name, arguments in calls.items():
        # The user of the token may read it: answers. A user who may only read seq_wf: an error of the tool
        is_error, answer = boss.tool(name, **arguments)
        assert not is_error or name == 'get_object_source', (name, answer)
        is_error, answer = stranger.tool(name, **arguments)
        assert is_error and 'permission' in answer, (name, answer)
        # An unknown deployment
        is_error, answer = boss.tool(name, **{**arguments, 'id': 999999})
        assert is_error and 'not found' in answer.lower(), (name, answer)

    # Without a copy of the source: the error of the use case, as in the Web API (404)
    assert boss.tool('get_object_source', **calls['get_object_source'])[0] is True
    assert call(server.client('boss'), 'GET', f"/api/v2/deployments/{deployment}/objects/{obj['id']}/source")[0] == 404

    # No compile list: an error; one of another workflow: the permission
    assert boss.tool('get_compile_list', id=deployment)[0] is True
    assert 'permission' in stranger.tool('get_compile_list', id=deployment)[1]

    # Lists only contain what the user may read
    assert 'failmcp' in [p['name'] for p in boss.ok('list_projects')['items']]
    assert 'failmcp' not in [p['name'] for p in stranger.ok('list_projects')['items']]
    assert 'fail_mcp' in [w['name'] for w in boss.ok('list_workflows')['items']]
    assert [w['name'] for w in stranger.ok('list_workflows')['items']] == ['seq_wf']
    assert deployment in [d['id'] for d in boss.ok('list_deployments', project='failmcp')['items']]
    assert stranger.ok('list_deployments', project='failmcp')['items'] == []

    assert [o['name'] for o in boss.ok('search_objects', name='orders', project='failmcp')['items']] == ['orders']
    assert stranger.ok('search_objects', name='orders', project='failmcp')['items'] == []
    assert [row['meta_file_id'] for row in boss.ok('get_object_lifecycle', **lifecycle)['items']] == [deployment]
    is_error, answer = stranger.tool('get_object_lifecycle', **lifecycle)
    assert is_error and 'No deployment' in answer

    # Events of objects (docs/features/object-events.md): only of readable deployments
    with sqlite3.connect(os.path.join(server.directory, 'var', 'app.sqlite'), timeout=10) as conn:
        conn.execute("""INSERT INTO object_events (time, meta_file_id, deploy_object_id, prod_lib, name, type, attribute, stage, event, level, message)
                        VALUES ('2026-12-23T10:00:00.000+00:00', ?, ?, 'prodlib', 'orders', 'file', 'pf', 'START', 'check_failed', 'error', 'Column gets shorter')""",
                     (deployment, obj['id']))
    found = boss.ok('list_object_events', name='ORD*', deployment=deployment, level='error')
    assert [(e['event'], e['name'], e['message']) for e in found['items']] == [('check_failed', 'orders', 'Column gets shorter')]
    assert found['next_cursor'] is None
    assert stranger.ok('list_object_events', deployment=deployment)['items'] == []
    is_error, answer = boss.tool('list_object_events', time_from='yesterday')
    assert is_error and 'ISO 8601' in answer

    assert boss.ok('health')['status'] in ('ok', 'error')

    # Invalid arguments: an error of the tool, which names the argument
    is_error, answer = boss.tool('get_deployment', id='x')
    assert is_error and 'id' in answer
    is_error, answer = boss.tool('get_deployment', id=deployment, typo=1)
    assert is_error and 'typo' in answer
    is_error, answer = boss.tool('list_deployments', limit=1000)
    assert is_error and 'limit' in answer



def test_tools_give_the_data_of_the_web_api(server, boss, failed):

    web = server.client('boss')
    deployment = failed['general']['id']

    def v2(path: str):
        status, data, _ = call(web, 'GET', f"/api/v2/deployments/{deployment}{path}")
        assert status == 200, data
        return data

    assert boss.ok('get_history', id=deployment)['items'] == v2('/history')['items']
    assert boss.ok('get_jobs', id=deployment)['items'] == v2('/jobs')['items']

    obj = next(o for o in failed['objects'] if o['name'] == 'orders')
    assert boss.ok('get_object', id=deployment, object_id=obj['id']) == v2(f"/objects/{obj['id']}")

    step = boss.ok('get_deployment', id=deployment)['stages'][0]['failed_steps'][0]['id']
    assert boss.ok('get_step_log', id=deployment, step_id=step)['items'] == v2(f"/steps/{step}/log")['items']

    page = call(web, 'GET', '/api/v2/deployments?project=failmcp')[1]
    items = boss.ok('list_deployments', project='failmcp')['items']
    assert [{k: v for k, v in item.items() if k != 'custom_data'} for item in items] == page['items']



def test_no_tool_changes_data(server, boss, failed):

    tables = ['meta_files', 'stages', 'actions', 'deploy_objects', 'processing_users', 'processing_jobs', 'run_history', 'action_run_history']

    def dump():
        with db(server) as conn:
            return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")] for table in tables}

    before = dump()

    deployment = failed['general']['id']
    obj = next(o for o in failed['objects'] if o['name'] == 'orders')
    step = boss.ok('get_deployment', id=deployment)['stages'][0]['failed_steps'][0]['id']
    for name, arguments in {
        'list_projects': {}, 'list_workflows': {}, 'list_deployments': {'search': 'FAIL-1'}, 'get_deployment': {'id': deployment},
        'get_history': {'id': deployment}, 'get_jobs': {'id': deployment}, 'get_step_log': {'id': deployment, 'step_id': step},
        'get_object': {'id': deployment, 'object_id': obj['id']}, 'get_object_source': {'id': deployment, 'object_id': obj['id'], 'compare': True},
        'get_compile_list': {'id': deployment}, 'search_objects': {'search': 'ord'}, 'health': {}, 'list_object_events': {'name': 'orders'},
        'get_object_lifecycle': {'project': 'failmcp', 'prod_lib': 'prodlib', 'name': 'orders', 'type': 'file', 'attribute': 'pf'},
    }.items():
        boss.tool(name, **arguments)

    assert dump() == before



def test_undeclared_tool_counts_as_write(monkeypatch):
    """Deny by default (requirement 8): a tool without a declaration of its kind is neither seen nor called with a read token"""

    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'webapp'))
    from web_modules import mcp_tools

    assert all(tool.kind == mcp_tools.READ for tool in mcp_tools.TOOLS.values())

    undeclared = mcp_tools.Tool('change_something', "Change", "Changes something", mcp_tools.No_Arguments, lambda args: {})
    assert undeclared.kind == mcp_tools.WRITE
    assert undeclared.get_definition()['annotations']['readOnlyHint'] is False
    monkeypatch.setitem(mcp_tools.TOOLS, undeclared.name, undeclared)

    assert undeclared not in mcp_tools.get_tools('read')
    assert mcp_tools.find_tool('change_something', 'read') is None
    assert mcp_tools.find_tool('change_something', 'write') is undeclared
    # An unknown scope: like `read`
    assert mcp_tools.find_tool('change_something', None) is None



#---------------------------------------------------------
# Search of deployments (docs/features/mcp-server.md#search-of-deployments)
#---------------------------------------------------------

@pytest.fixture(scope='module')
def example(server) -> int:
    return create(server.client('boss'), custom_data=EXAMPLE)['general']['id']



def found(client: Mcp, search: str, **arguments) -> list[int]:
    return [item['id'] for item in client.ok('list_deployments', search=search, limit=100, **arguments)['items']]



def test_search_by_ticket_package_description_and_commit(server, boss, example):

    for search in ['ABC-12', 'abc-12', 'INV001R', 'inv001r', '1e4a16c', 'new invoice', 'Invoice  NEW', 'abc-12-new-invoice']:
        assert example in found(boss, search), search

    # Only the values, not the names of the fields
    for search in ['ticket-id', 'branch', 'package', 'timestamp']:
        assert example not in found(boss, search), search

    # The answer contains the custom data, to check which deployment is meant
    item = next(item for item in boss.ok('list_deployments', search='ABC-12')['items'] if item['id'] == example)
    assert item['custom_data'] == EXAMPLE



def test_search_finds_the_commit_project_and_workflow(server, boss):

    commit = uuid.uuid4().hex + 'abcdefgh'
    deployment = create(server.client('boss'), commit=commit)['general']['id']

    assert deployment in found(boss, commit[:10])
    assert deployment in found(boss, commit[:10].upper())
    assert deployment in found(boss, f"seq_wf {commit[:7]}")
    assert deployment not in found(boss, f"hidden_wf {commit[:7]}")



def test_search_needs_all_words(server, boss, example):

    other = create(server.client('boss'), custom_data={'note': 'new feature'})['general']['id']

    assert example in found(boss, 'new invoice') and other not in found(boss, 'new invoice')
    assert {example, other} <= set(found(boss, 'new'))



def test_search_has_no_wildcards(server, boss):

    deployment = create(server.client('boss'), custom_data={'rate': 'abc 50% x_y'})['general']['id']

    assert deployment in found(boss, '50%') and deployment in found(boss, 'x_y')
    assert deployment not in found(boss, 'a%c') and deployment not in found(boss, 'x_z') and deployment not in found(boss, 'b_c')



def test_search_only_finds_readable_deployments(server, boss, stranger):

    word = f"secret{uuid.uuid4().hex[:6]}"
    hidden = create(server.client('boss'), 'hidden_wf', custom_data={'note': word})['general']['id']

    assert found(boss, word) == [hidden]
    assert found(stranger, word) == []



def test_search_follows_changes_of_the_custom_data(server, boss):

    web = server.client('boss')
    old, new = f"OLD-{uuid.uuid4().hex[:6]}", f"NEW-{uuid.uuid4().hex[:6]}"
    deployment = create(web, custom_data={'ticket': old})['general']['id']
    assert found(boss, old) == [deployment]

    status, data, _ = call(web, 'PATCH', f"/api/v2/deployments/{deployment}/custom-data", {'fields': {'$.ticket': new}})
    assert status == 200, data

    assert found(boss, old) == []
    assert found(boss, new) == [deployment]



def test_list_cuts_the_custom_data(server, boss):

    word = f"large{uuid.uuid4().hex[:6]}"
    deployment = create(server.client('boss'), custom_data={'name': word, 'text': 'x' * 3000})['general']['id']

    item = boss.ok('list_deployments', search=word)['items'][0]
    assert item['id'] == deployment
    assert item['custom_data_truncated'] is True
    assert isinstance(item['custom_data'], str) and len(item['custom_data']) == 1024 and item['custom_data'].startswith('{"name"')

    # The deployment itself has it up to 8 KB
    assert boss.ok('get_deployment', id=deployment)['custom_data']['text'] == 'x' * 3000



def test_search_limits(boss):

    is_error, answer = boss.tool('list_deployments', search='x' * 201)
    assert is_error and '200 characters' in answer
    is_error, answer = boss.tool('list_deployments', search=' '.join('w' * 11))
    assert is_error and '10 words' in answer
