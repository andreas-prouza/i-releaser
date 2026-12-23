"""The deployment page in a real browser (docs/features/web-ui-deployment-page.md, acceptance criteria "Browser tests")

Skipped if Playwright or its Chromium is not installed, see tests/browser_tools.py.
"""
import os

import pytest

from browser_tools import open_page, wait_until
from test_deployment_page import PAGE_USERS, PAGE_WORKFLOWS, SUB_SCRIPT, step
from web_server import Web_Server


pytestmark = pytest.mark.browser


WORKFLOWS = {
    **PAGE_WORKFLOWS,
    'many_wf': {
        'name': 'many_wf', 'default_project': 'many',
        'step_action': [step(f"s{i:03}", f"echo step {i}") for i in range(120)],
        'stages': [
            {'name': 'START', 'next_stages': ['END'], 'host': 'localhost', 'processing_steps': [f"s{i:03}" for i in range(120)]},
            {'name': 'END'},
        ],
    },
}



@pytest.fixture(scope='module')
def server(browser):
    """Started after `browser`: without Playwright the module is skipped before the web app is started"""
    s = Web_Server(workflows=WORKFLOWS, users=PAGE_USERS)
    with open(os.path.join(s.directory, 'scripts', 'page_subs.py'), 'w') as f:
        f.write(SUB_SCRIPT)
    s.start()
    yield s
    s.close()


@pytest.fixture()
def boss(server):
    return server.client('boss')


def fresh(boss, workflow: str) -> int:
    from test_web_deployment import cancel_open_deployments
    cancel_open_deployments(boss, WORKFLOWS[workflow]['default_project'])
    return boss.create_deployment(workflow, {'ticket': 'T-1'} if workflow in ('fail_wf', 'seq_wf') else None)


def run(boss, deployment: int, stage: str) -> dict:
    assert boss.run_stage(deployment, stage)[0] == 200
    return boss.wait_for_stage(deployment, stage, timeout=60)


@pytest.fixture(scope='module')
def failed(server):
    boss = server.client('boss')
    deployment = fresh(boss, 'fail_wf')
    run(boss, deployment, 'START')
    assert run(boss, deployment, 'DEPLOY')['status'] == 'failed'
    return deployment


def panel_title(page) -> str:
    return page.locator('#stage-steps h2').inner_text()


def steps_open(page) -> bool:
    return page.locator('#stage-steps-body').is_visible()



def test_select_a_stage_and_keep_it_after_a_reload(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    try:
        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        # Without a problem the steps are closed: START is ready
        assert panel_title(page) == 'START'
        assert not steps_open(page)

        page.locator('.ir-flow-node', has_text='PROD').click()
        wait_until(page, "document.querySelector('#stage-steps h2').textContent === 'PROD'")
        assert steps_open(page)
        prod_id = boss.get_stages(deployment)['PROD']['id']
        assert page.url.endswith(f"#stage={prod_id}")
        assert page.locator('.ir-flow-node.selected').get_attribute('data-stage-id') == str(prod_id)

        page.reload(wait_until='networkidle')
        wait_until(page, "document.querySelector('#stage-steps h2').textContent === 'PROD'")
        assert steps_open(page)
        assert page.locator('.ir-flow-node.selected').get_attribute('data-stage-id') == str(prod_id)

        page.locator('[data-action="toggle-steps"]').click()
        assert not steps_open(page)

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_failed_deployment_opens_at_the_failed_step(server, browser_context, boss, failed):

    page, watch = open_page(browser_context, server, f"/show_details/{failed}")

    assert panel_title(page) == 'DEPLOY'
    assert steps_open(page)
    broken = page.locator('.ir-step[data-status="failed"]')
    assert broken.locator('[data-action="toggle-step"]').get_attribute('aria-expanded') == 'true'
    assert broken.locator('.ir-step-detail').is_visible()

    # Scrolled to it: in the visible part of the panel
    body = page.locator('#stage-steps-body').bounding_box()
    row = broken.bounding_box()
    assert body['y'] <= row['y'] < body['y'] + body['height']

    watch.assert_clean()



def test_finished_deployment_opens_with_closed_steps(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    boss.finish_deployment(deployment)

    page, watch = open_page(browser_context, server, f"/show_details/{deployment}")
    assert panel_title(page) == 'PROD'
    assert not steps_open(page)
    assert page.locator('.ir-attention').count() == 0

    watch.assert_clean()



def test_stage_with_many_steps(server, browser_context, boss):

    deployment = fresh(boss, 'many_wf')
    run(boss, deployment, 'START')

    page, watch = open_page(browser_context, server, f"/show_details/{deployment}")
    page.locator('[data-action="toggle-steps"]').click()

    # 120 finished steps are folded into one row
    assert page.locator('.ir-step-fold > summary').inner_text() == '120 finished steps'
    page.locator('.ir-step-fold > summary').click()

    # The panel scrolls inside, the page doesn't get longer
    scroll = page.evaluate("(() => { const b = document.getElementById('stage-steps-body'); return [b.scrollHeight, b.clientHeight, innerHeight]; })()")
    assert scroll[0] > scroll[1]
    assert scroll[1] <= 0.71 * scroll[2]

    page.locator('[data-action="filter-steps"]').fill('s11')
    visible = page.locator('.ir-step:not(.ir-filtered)')
    assert visible.count() == 10
    assert visible.first.locator('.ir-step-name').inner_text() == 's110'

    page.locator('[data-action="filter-steps"]').fill('')
    page.locator('[data-action="only-problems"]').check()
    assert page.locator('.ir-step:not(.ir-filtered)').count() == 0
    assert page.locator('.ir-steps-body > .ir-steps-nothing').is_visible()

    watch.assert_clean()



def test_run_a_stage_one_dialog_one_toast(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    try:
        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        page.locator('.ir-attention [data-action="run-stage"]').click()
        assert page.locator('.swal2-title').inner_text() == 'Run START?'
        page.locator('.swal2-confirm').click()

        page.wait_for_selector('.swal2-toast')
        assert page.locator('.swal2-toast .swal2-title').inner_text() == 'START started'
        assert page.locator('.swal2-popup:not(.swal2-toast)').count() == 0
        assert len(watch.posts('/api/run_stage/')) == 1

        assert boss.wait_for_stage(deployment, 'START')['status'] == 'finished'
        # The status changes on the page without loading it again (docs/features/web-ui-live-updates.md)
        start_id = boss.get_stages(deployment)['START']['id']
        wait_until(page, f"document.querySelector('.ir-flow-node[data-stage-id=\"{start_id}\"]').dataset.state === 'finished'", timeout=20000)
        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def hide_and_show_the_tab(page) -> None:
    """The live updates refresh everything when the tab is shown again (also after a lost connection)"""

    page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
        document.dispatchEvent(new Event('visibilitychange'));
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")



def test_a_step_opened_during_a_refresh_of_the_steps_stays_open(server, browser_context, failed):
    """The refresh of the live updates keeps the panel as it is when its answer arrives, not as it was at the request"""

    page, watch = open_page(browser_context, server, f"/show_details/{failed}")
    quick = page.locator('.ir-step', has_text='quick').first
    assert not quick.locator('.ir-step-detail').is_visible()

    # The refresh of the steps waits until the step has been opened
    held = []
    page.route('**/show_details/*/stage/*', lambda route: held.append(route))
    page.evaluate("document.getElementById('stage-steps').dataset.old = 'yes'")
    hide_and_show_the_tab(page)
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the steps have not been refreshed"

    quick.locator('[data-action="toggle-step"]').click()
    assert quick.locator('.ir-step-detail').is_visible()

    held[0].continue_()
    page.unroute('**/show_details/*/stage/*')
    wait_until(page, "!document.getElementById('stage-steps').dataset.old")

    assert page.locator('.ir-step', has_text='quick').first.locator('.ir-step-detail').is_visible()
    watch.assert_clean()



def test_sub_steps_the_user_collapsed_stay_collapsed(server, browser_context, boss):
    """docs/features/web-ui-collapse-sub-steps.md: the refresh keeps what the user changed, loading the page again starts with the default"""

    deployment = fresh(boss, 'subfail_wf')
    try:
        assert run(boss, deployment, 'START')['status'] == 'failed'

        def folds(page) -> list[bool]:
            return page.evaluate("[...document.querySelectorAll('#stage-steps details[data-fold-id^=\"sub-\"]')].map((d) => d.open)")

        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")
        assert steps_open(page)
        # Only the sub-steps where the stage stopped are open
        assert folds(page) == [False, True]

        summaries = page.locator('#stage-steps details[data-fold-id^="sub-"] > summary')
        summaries.nth(1).click()
        summaries.nth(0).click()
        assert folds(page) == [True, False]

        page.evaluate("document.getElementById('stage-steps').dataset.old = 'yes'")
        hide_and_show_the_tab(page)
        wait_until(page, "!document.getElementById('stage-steps').dataset.old")
        assert folds(page) == [True, False]
        watch.assert_clean()

        page.reload()
        page.wait_for_selector('#stage-steps')
        assert folds(page) == [False, True]
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_a_refresh_which_arrives_late_does_not_replace_the_selected_stage(server, browser_context, failed):
    """Select START while the refresh of DEPLOY is loaded: the answer of DEPLOY arrives last and is dropped"""

    page, watch = open_page(browser_context, server, f"/show_details/{failed}")
    assert panel_title(page) == 'DEPLOY'

    held = []
    page.route('**/show_details/*/stage/*', lambda route: held.append(route))
    hide_and_show_the_tab(page)
    page.locator('.ir-flow-node', has_text='START').click()
    for _ in range(100):
        if len(held) == 2:
            break
        page.wait_for_timeout(50)
    assert len(held) == 2, "refresh and selection not both requested"

    # START first, then the refresh of DEPLOY
    page.evaluate("document.getElementById('stage-steps').dataset.old = 'yes'")
    held[1].continue_()
    wait_until(page, "!document.getElementById('stage-steps').dataset.old")
    assert panel_title(page) == 'START'
    with page.expect_response('**/show_details/*/stage/*'):
        held[0].continue_()
    page.unroute('**/show_details/*/stage/*')
    page.wait_for_timeout(200)

    assert panel_title(page) == 'START'
    assert page.locator('.ir-flow-node.selected').inner_text().strip().startswith('START')
    watch.assert_clean()



def test_log_dialog_keeps_the_steps(server, browser_context, boss, failed):

    page, watch = open_page(browser_context, server, f"/show_details/{failed}")

    quick = page.locator('.ir-step', has_text='quick').first
    quick.locator('[data-action="toggle-step"]').click()
    assert quick.locator('.ir-step-detail').is_visible()

    quick.locator('[data-action="show-log"]').click()
    page.wait_for_selector('#log-dialog.show')
    assert 'quick' in page.locator('#log-text').inner_text()
    assert page.locator('#log-dialog-title').inner_text().startswith('quick · ')

    # Errors of the failed step in the same dialog: the tab Errors
    page.locator('#log-dialog .btn-close').click()
    page.wait_for_selector('#log-dialog', state='hidden')
    page.locator('.ir-step[data-status="failed"] [data-log-type="errors"]').first.click()
    page.wait_for_selector('#log-dialog.show')
    assert 'No such file' in page.locator('#log-text').inner_text() or 'cannot access' in page.locator('#log-text').inner_text()
    assert page.locator('[data-action="log-tab"][data-log-type="errors"]').get_attribute('aria-selected') == 'true'
    page.locator('#log-dialog .btn-close').click()
    page.wait_for_selector('#log-dialog', state='hidden')

    # The steps are as before
    assert quick.locator('.ir-step-detail').is_visible()
    assert page.locator('.ir-step[data-status="failed"] .ir-step-detail').is_visible()
    assert steps_open(page)

    watch.assert_clean()



def test_cancel_a_deployment(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

    # Canceling the dialog shows nothing
    page.locator('[data-action="cancel-deployment"]').click()
    assert page.locator('.swal2-confirm').inner_text() == 'Cancel deployment'
    page.locator('.swal2-cancel').click()
    page.wait_for_timeout(500)
    assert not page.locator('.swal2-popup').is_visible()
    assert watch.posts('/api/cancel_deployment/') == []

    page.locator('[data-action="cancel-deployment"]').click()
    page.locator('.swal2-confirm').click()
    page.wait_for_selector('.swal2-toast')
    assert page.locator('.swal2-toast .swal2-title').inner_text() == 'Deployment canceled'
    assert boss.get_deployment(deployment)['general']['status'] == 'canceled'
    # The header without the button, without loading the page again
    page.wait_for_selector('[data-action="cancel-deployment"]', state='detached', timeout=20000)
    assert 'canceled' in page.title()

    watch.assert_clean()



def test_edit_custom_data(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    try:
        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        page.locator('[data-action="edit-custom-data"]').click()
        page.locator('.swal2-html-container input').fill('T-<2>')
        page.locator('.swal2-confirm').click()
        page.wait_for_selector('.swal2-toast')
        assert page.locator('.swal2-toast .swal2-title').inner_text() == 'Custom data saved'

        assert boss.get_deployment(deployment)['custom_data']['ticket'] == 'T-<2>'
        wait_until(page, "document.querySelector('details.ir-custom-data').textContent.includes('T-<2>')", timeout=20000)
        page.locator('details.ir-custom-data > summary').click()
        assert 'T-<2>' in page.locator('details.ir-custom-data').inner_text()

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_buttons_without_permission_do_nothing(server, browser_context, boss):

    deployment = fresh(boss, 'seq_wf')
    try:
        page, watch = open_page(browser_context, server, f"/show_details/{deployment}", user='intern')

        button = page.locator('.ir-attention [data-action="run-stage"]')
        assert button.get_attribute('aria-disabled') == 'true'
        assert button.get_attribute('title') == "Needs the permission 'run' for stage START"
        # Playwright waits for an enabled element: the click is sent anyway, as by a user
        button.click(force=True)
        page.locator('[data-action="cancel-deployment"]').click(force=True)
        page.wait_for_timeout(500)
        assert not page.locator('.swal2-popup').is_visible()
        assert watch.posts('/api/') == []

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_object_dialog_and_edit(server, browser_context, boss):
    """docs/features/object-properties-in-web-app.md, docs/features/object-details-in-web-app.md"""

    from test_deployment_page import set_object_properties, write_source
    from test_web_pages import add_objects

    # Deployed before, with an older source
    first = fresh(boss, 'seq_wf')
    add_objects(server, first, [(1, 'quick', 'finished')])
    set_object_properties(server, first, 'quick', {}, source='qrpglesrc/quick.rpgle')
    write_source(server, boss, first, 'qrpglesrc/quick.rpgle', 'dcl-s a int(10);\n')
    boss.post(f"/api/cancel_deployment/{first}")

    deployment = fresh(boss, 'seq_wf')
    try:
        # `quick` is named by the command of the steps of seq_wf (`echo quick`)
        add_objects(server, deployment, [(1, 'quick', 'new'), (1, 'customer', 'finished')])
        set_object_properties(server, deployment, 'quick', {'SET_LIBL': '<b>liblist</b>', 'db_deployment': 'prepared'}, source='qrpglesrc/quick.rpgle')
        write_source(server, boss, deployment, 'qrpglesrc/quick.rpgle', 'dcl-s a int(10);\ndcl-s <b> int(10);\n')
        run(boss, deployment, 'START')

        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        # The column is named after what it is
        assert 'Source library' in page.locator('#object_list thead').inner_text()
        assert 'Target library' not in page.content()

        row = page.locator('#object_list tbody tr', has_text='quick')
        row.locator('.obj-properties').click()
        dialog = page.locator('#object-dialog')
        dialog.wait_for(state='visible')
        assert dialog.locator('#object-dialog-title').inner_text() == 'quick.file (pf)'
        details = dialog.locator('#object-dialog-details').inner_text()
        assert 'Source library' in details and 'devlib' in details and 'qrpglesrc/quick.rpgle' in details
        # As text, not as HTML
        assert '<b>liblist</b>' in dialog.locator('#object-dialog-properties code').inner_text()
        assert dialog.locator('#object-dialog b').count() == 0

        # Library in each stage, steps which name the object
        wait_until(page, "!document.getElementById('object-dialog-steps').textContent.includes('Loading')")
        targets = dialog.locator('#object-dialog-targets').inner_text()
        assert 'START' in targets and 'PROD' in targets and 'prodlib' in targets
        steps = dialog.locator('#object-dialog-steps').inner_text()
        assert 'echo quick' in steps and 'finished' in steps

        # Source and the changes since the previous deployment
        dialog.locator('#object-dialog-show-source').click()
        wait_until(page, "!document.getElementById('object-dialog-source').hidden")
        assert 'dcl-s <b> int(10);' in dialog.locator('#object-dialog-source').inner_text()
        dialog.locator('#object-dialog-compare').click()
        wait_until(page, "document.querySelector('#object-dialog-source .d-add') !== null")
        assert dialog.locator('#object-dialog-source .d-add').first.inner_text() == '+dcl-s <b> int(10);'
        assert 'Changes since version' in dialog.locator('#object-dialog-source-note').inner_text()

        # The log of a step: the object dialog closes, the log opens
        dialog.locator('#object-dialog-steps button', has_text='Log').first.click()
        page.wait_for_selector('#log-dialog.show')
        assert 'quick' in page.locator('#log-text').inner_text()
        page.locator('#log-dialog .btn-close').click()
        page.wait_for_selector('#log-dialog', state='hidden')

        # Edit: db_deployment isn't in the text, it's kept
        row.locator('.obj-properties').click()
        dialog.wait_for(state='visible')
        dialog.locator('#object-dialog-edit').click()
        text_area = page.locator('#object-properties-input')
        text_area.wait_for(state='visible')
        assert 'db_deployment' not in text_area.input_value()
        assert 'set by the DB deployment' in page.locator('.swal2-html-container').inner_text()

        text_area.fill('not json')
        page.locator('.swal2-confirm').click()
        page.wait_for_selector('.swal2-validation-message:visible')
        assert 'Not valid JSON' in page.locator('.swal2-validation-message').inner_text()

        page.locator('#object-level-input').fill('1000')
        text_area.fill('{"SET_LIBL": "liblist devlib", "remote-base-dir": "builds/x"}')
        page.locator('.swal2-confirm').click()
        wait_until(page, "document.querySelector('.swal2-validation-message').textContent.includes('from 0 to 999')")

        page.locator('#object-level-input').fill('3')
        page.locator('.swal2-confirm').click()
        page.wait_for_selector('.swal2-toast')
        assert page.locator('.swal2-toast .swal2-title').inner_text() == 'Object saved'

        # Back in the dialog with the new values
        dialog.wait_for(state='visible')
        wait_until(page, "document.querySelector('#object-dialog-properties code').textContent.includes('builds/x')")
        assert 'Level\n3' in dialog.locator('#object-dialog-details').inner_text()
        stored = next(o for o in boss.get_deployment(deployment)['objects'] if o['name'] == 'quick')
        assert stored['properties'] == {'SET_LIBL': 'liblist devlib', 'remote-base-dir': 'builds/x', 'db_deployment': 'prepared'}
        assert stored['level'] == 3
        # Bootstrap ignores Escape until the dialog has opened (it has the focus then)
        wait_until(page, "document.getElementById('object-dialog').contains(document.activeElement)")
        page.keyboard.press('Escape')
        dialog.wait_for(state='hidden')

        # A finished object without source: Edit disabled with the reason
        page.locator('#object_list tbody tr', has_text='customer').locator('.obj-properties').click()
        dialog.wait_for(state='visible')
        assert dialog.locator('#object-dialog-edit').is_disabled()
        assert dialog.locator('#object-dialog-edit-reason').inner_text() == 'The object is finished'
        assert dialog.locator('#object-dialog-no-properties').is_visible()
        wait_until(page, "document.getElementById('object-dialog-source-note').textContent.includes('no source')")

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_compile_list(server, browser_context, boss):

    import json

    from test_web_deployment import cancel_open_deployments

    cancel_open_deployments(boss, 'seq')
    compiles = [{'level': 0, 'sources': [{'source': f"qrpglesrc/p{i:03}.rpgle", 'cmds': [{'cmd': f"CRTBNDRPG PGM(devlib/p{i:03})", 'status': 'success'}]}
                                         for i in range(60)] + [{'source': 'qrpglesrc/<b>x</b>.rpgle', 'cmds': []}]}]
    status, _, text = boss.request('POST', '/api/v2/deployments', body={'workflow': 'seq_wf', 'compiles': compiles})
    assert status == 201, text
    deployment = json.loads(text)['general']['id']

    try:
        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        # Loaded when it's opened
        assert not any('/compile-list?' in r for r in watch.requests)
        page.locator('#compile-list > summary').click()
        wait_until(page, "document.getElementById('compile-list-count').textContent === '50 of 61 sources'")
        assert page.locator('#compile-list-rows tr').count() == 50
        page.locator('#compile-list-more').click()
        wait_until(page, "document.getElementById('compile-list-count').textContent === '61 of 61 sources'")
        assert page.locator('#compile-list-more').is_hidden()
        assert page.locator('#compile-list-rows b').count() == 0

        page.locator('#compile-list-search').fill('p007')
        wait_until(page, "document.getElementById('compile-list-count').textContent === '1 of 1 sources'")
        assert 'CRTBNDRPG PGM(devlib/p007)' in page.locator('#compile-list-rows').inner_text()

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def insert_event(server, meta_file_id: int, event: str, obj: tuple|None=None, **values) -> None:
    """An event as modules/object_events.py writes it; obj: (deploy_object_id, name)"""

    import sqlite3

    row = {'time': '2026-12-23T10:00:00.000+00:00', 'meta_file_id': meta_file_id, 'deploy_object_id': None, 'prod_lib': None, 'name': None,
           'type': None, 'attribute': None, 'stage': None, 'step': None, 'event': event, 'level': 'info', 'old_value': None,
           'new_value': None, 'user': None, 'message': None, 'details': None, **values}
    if obj is not None:
        row.update({'deploy_object_id': obj[0], 'prod_lib': 'prodlib', 'name': obj[1], 'type': 'file', 'attribute': 'pf'})

    with sqlite3.connect(os.path.join(server.directory, 'var', 'app.sqlite'), timeout=10) as db:
        db.execute(f"INSERT INTO object_events ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def test_object_events_in_the_dialog_and_on_the_page(server, browser_context, boss):
    """docs/features/object-events.md"""

    import sqlite3
    from test_deployment_page import objects_by_name
    from test_web_pages import add_objects

    deployment = fresh(boss, 'seq_wf')
    rollback = fresh(boss, 'fail_wf')
    try:
        add_objects(server, deployment, [(1, 'evquick', 'new'), (1, 'evother', 'new')])
        add_objects(server, rollback, [(1, 'evquick', 'new')])
        quick = objects_by_name(boss, deployment)['evquick']['id']
        rb_quick = objects_by_name(boss, rollback)['evquick']['id']

        with sqlite3.connect(os.path.join(server.directory, 'var', 'app.sqlite'), timeout=10) as db:
            db.execute("UPDATE meta_files SET rollback_of = ? WHERE id = ?", (deployment, rollback))

        insert_event(server, deployment, 'status_changed', (quick, 'evquick'), stage='START', step='deploy', old_value='new', new_value='restoring')
        insert_event(server, deployment, 'status_changed', (quick, 'evquick'), stage='START', step='deploy', old_value='restoring', new_value='restored')
        insert_event(server, deployment, 'check_failed', (quick, 'evquick'), level='error', message='<b>column</b> gets shorter', details='{"column": "<i>ZIP</i>"}')
        insert_event(server, deployment, 'check_passed', stage='START', message='Disk ok')
        insert_event(server, rollback, 'status_changed', (rb_quick, 'evquick'), stage='START', old_value='restoring', new_value='restored')

        # A change in the web app: an event with the user
        status, _, text = boss.request('PATCH', f"/api/v2/deployments/{deployment}/objects",
                                       body={'objects': [{'lib': 'devlib', 'name': 'evquick', 'type': 'file'}], 'ready': False})
        assert status == 200, text

        page, watch = open_page(browser_context, server, f"/show_details/{deployment}")

        # The header links the rollback
        assert 'Rolled back by' in page.locator('[data-rollback-links]').inner_text()

        page.locator('#object_list tbody tr', has_text='evquick').locator('.obj-properties').click()
        dialog = page.locator('#object-dialog')
        dialog.wait_for(state='visible')
        wait_until(page, "document.querySelector('#object-dialog-events table') !== null")

        events = dialog.locator('#object-dialog-events')
        text = events.inner_text()
        assert 'Excluded (not ready)' in text and 'BOSS' in text
        assert 'Status restoring → restored' in text and 'Disk ok' in text
        # Messages and details of scripts as text
        assert '<b>column</b> gets shorter' in text
        assert events.locator('b, i:not(.bi)').count() == 0
        # The intermediate status only with the switch
        assert 'new → restoring' not in text
        assert 'Rolled back by' in text
        assert events.locator('tr.ir-event-rollback').count() == 1
        assert 'Rollback' in events.locator('tr.ir-event-rollback').inner_text()

        dialog.locator('#object-dialog-intermediate').check()
        wait_until(page, "document.getElementById('object-dialog-events').textContent.includes('new → restoring')")

        # All deployments: the page Events, filtered by the object
        all_events = dialog.locator('#object-dialog-all-events')
        assert 'name=evquick' in all_events.get_attribute('href')
        all_events.click()
        page.wait_for_url('**/events?*')
        wait_until(page, "document.querySelector('#events-list table') !== null")
        assert page.locator('#events-name').input_value() == 'evquick'
        listed = page.locator('#events-list').inner_text()
        assert 'prodlib/evquick (file)' in listed and 'evother' not in listed
        # The events of its deployment too
        assert 'Disk ok' in listed

        page.select_option('#events-event', 'ready_changed')
        page.locator('#events-filter button[type="submit"]').click()
        wait_until(page, "document.querySelectorAll('#events-list tbody tr').length === 1")
        assert 'event=ready_changed' in page.url
        csv_link = page.locator('#events-csv').get_attribute('href')
        assert 'event=ready_changed' in csv_link and 'name=evquick' in csv_link

        status, headers, text = boss.get(csv_link, headers={'Accept': 'text/csv'})
        assert status == 200 and text.splitlines()[0].startswith('time,project,version')
        assert len(text.strip().splitlines()) == 2

        page.locator('#events-clear').click()
        wait_until(page, "!location.search")

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")
        boss.post(f"/api/cancel_deployment/{rollback}")
