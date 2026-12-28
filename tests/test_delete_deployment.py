"""Cancel and delete in the deployment list (docs/features/web-ui-list-actions.md)"""
import copy, datetime, html, json, os

import pytest

from test_data_retention import db, finished_deployment, make_old
from test_lists import HTML, list_page, rows_of
from test_route_kind import token_client
from web_server import USERS, Web_Server


DELETER = {'deleter': {'permissions': {'general': ['read'], 'workflows': {'seq_wf': {'general': ['delete workflow'], 'stages': {}}}}}}


@pytest.fixture(scope='module')
def server():
    s = Web_Server(users={**copy.deepcopy(USERS), **DELETER}, settings="C_RETENTION_ARCHIVE = True\n").start()
    yield s
    s.close()


@pytest.fixture()
def boss(server):
    return server.client('boss')


def canceled_deployment(client, workflow: str='seq_wf') -> int:
    deployment = client.create_deployment(workflow)
    assert client.post(f"/api/cancel_deployment/{deployment}")[0] == 200
    return deployment


def delete(client, deployment: int) -> tuple[int, str]:
    status, _, text = client.request('DELETE', f"/api/v2/deployments/{deployment}")
    return status, text


def exists(server, deployment: int) -> bool:
    with db(server) as conn:
        return conn.execute("SELECT count(*) FROM meta_files WHERE id = ?", (deployment,)).fetchone()[0] == 1


def set_update_time(server, deployment: int, days: int) -> None:
    time = datetime.datetime.now() - datetime.timedelta(days=days)
    with db(server) as conn:
        conn.execute("UPDATE meta_files SET update_time = ? WHERE id = ?", (time.isoformat(sep=' '), deployment))



def test_page_of_a_deleted_deployment(server, boss):
    """The version stays, its deployment is gone (docs/bugfixes/page-of-deleted-deployment.md)"""

    deployment = canceled_deployment(boss)
    make_old(server, deployment)
    with db(server) as conn:
        project, version = conn.execute("""SELECT dv.project, dv.version FROM meta_files mf JOIN deploy_versions dv ON dv.id = mf.deploy_version_id
                                           WHERE mf.id = ?""", (deployment,)).fetchone()
    assert boss.get(f"/show_details/{project}/{version}")[0] == 200

    assert delete(boss, deployment)[0] == 204

    status, _, text = boss.get(f"/show_details/{project}/{version}")
    assert status == 404 and 'has been deleted' in text
    assert boss.get(f"/show_details/{project}/99999")[0] == 404



def test_delete(server, boss):

    deployment = canceled_deployment(boss)
    make_old(server, deployment)
    with db(server) as conn:
        meta_dir, version = conn.execute("""SELECT mf.meta_dir, dv.version FROM meta_files mf JOIN deploy_versions dv ON dv.id = mf.deploy_version_id
                                            WHERE mf.id = ?""", (deployment,)).fetchone()
    assert os.path.isdir(meta_dir)

    assert delete(boss, deployment)[0] == 204

    assert not exists(server, deployment) and not os.path.exists(meta_dir)
    with db(server) as conn:
        for table in ['stages', 'run_history', 'processing_users', 'workflow_definitions']:
            assert conn.execute(f"SELECT count(*) FROM {table} WHERE meta_file_id = ?", (deployment,)).fetchone()[0] == 0, table
        entry = conn.execute("SELECT * FROM audit_log WHERE event = 'data_removed' ORDER BY id DESC").fetchone()
    assert (entry['user'], entry['object']) == ('boss', f"seq {version}")

    # C_RETENTION_ARCHIVE
    archive = json.loads(entry['details'])['archive']
    assert os.path.exists(os.path.join(server.directory, archive))

    assert delete(boss, deployment)[0] == 404



def test_only_ended_deployments_without_a_change_for_6_months(server, boss):

    ready = boss.create_deployment('seq_wf')
    make_old(server, ready)
    canceled = canceled_deployment(boss)
    try:
        status, text = delete(boss, ready)
        assert status == 409 and 'Only finished or canceled' in text

        for days, reason in [(0, 'less than 6 months'), (175, 'less than 6 months')]:
            set_update_time(server, canceled, days)
            status, text = delete(boss, canceled)
            assert status == 409 and reason in text

        # A stage which still runs
        set_update_time(server, canceled, 190)
        with db(server) as conn:
            stage, stage_status = conn.execute("SELECT id, status FROM stages WHERE meta_file_id = ? ORDER BY id", (canceled,)).fetchone()
            conn.execute("UPDATE stages SET status = 'in process' WHERE id = ?", (stage,))
        status, text = delete(boss, canceled)
        assert status == 409 and 'still running' in text
        with db(server) as conn:
            conn.execute("UPDATE stages SET status = ? WHERE id = ?", (stage_status, stage))

        assert exists(server, ready) and exists(server, canceled)
        assert delete(boss, canceled)[0] == 204
    finally:
        boss.post(f"/api/cancel_deployment/{ready}")



def test_min_age_is_a_setting(server, boss):

    path = '/api/settings/C_DELETE_MIN_AGE_MONTHS'
    deployment = canceled_deployment(boss)
    set_update_time(server, deployment, 40)
    try:
        for months in [2, 1]:
            assert boss.post_json(path, {'value': months})[0] == 200
            reason = {row['id']: row['reasons']['delete'] for row in rows_of(list_page(boss, '/project/seq')[1])}[deployment]
            assert reason == ('Its last change is less than 2 months ago' if months == 2 else None)

        # 0: at once
        set_update_time(server, deployment, 0)
        assert delete(boss, deployment)[0] == 409
        assert boss.post_json(path, {'value': 0})[0] == 200
        assert delete(boss, deployment)[0] == 204

        assert boss.post_json(path, {'value': -1})[0] == 422
    finally:
        assert boss.request('DELETE', path)[0] == 200



def test_newest_finished_deployment_stays(server, boss):

    older, newest = finished_deployment(boss), finished_deployment(boss)
    for deployment in [older, newest]:
        make_old(server, deployment)

    status, text = delete(boss, newest)
    assert status == 409 and 'in production' in text
    assert delete(boss, older)[0] == 204
    assert exists(server, newest)



def test_permission(server, boss):

    seq, hidden = canceled_deployment(boss), canceled_deployment(boss, 'hidden_wf')
    for deployment in [seq, hidden]:
        make_old(server, deployment)

    # Only for the workflow of the permission; `cancel workflow` or `run` isn't enough
    deleter = server.client('deleter')
    assert delete(server.client('runner'), seq)[0] == 403
    assert delete(deleter, hidden)[0] == 403
    # Not with a token
    assert delete(token_client(server, 'write'), seq)[0] == 403
    assert exists(server, seq) and exists(server, hidden)

    assert delete(deleter, seq)[0] == 204



def test_list(server, boss):

    ready, old = boss.create_deployment('seq_wf'), canceled_deployment(boss)
    make_old(server, old)
    try:
        def reasons(client) -> dict:
            return {row['id']: row['reasons'] for row in rows_of(list_page(client, '/project/seq')[1])}

        assert reasons(boss)[ready] == {'cancel': None, 'delete': 'Only finished or canceled deployments can be deleted'}
        assert reasons(boss)[old] == {'cancel': 'Is already canceled', 'delete': None}
        assert reasons(server.client('deleter'))[ready]['cancel'] == "Needs the permission 'cancel workflow'"
        assert reasons(server.client('runner'))[old]['delete'] == "Needs the permission 'delete workflow'"

        # Both buttons are always shown, disabled with the reason without their permission
        for user, may_cancel, may_delete in [('boss', True, True), ('deleter', False, True), ('runner', False, False)]:
            text = html.unescape(server.client(user).get('/project/seq', headers=HTML)[2])
            for name, allowed in [('cancel', may_cancel), ('delete', may_delete)]:
                assert f'data-action="{name}-deployments"' in text, (user, name)
                assert (f"data-reason=\"Needs the permission '{name} workflow'\"" not in text) == allowed, (user, name)
    finally:
        boss.post(f"/api/cancel_deployment/{ready}")
