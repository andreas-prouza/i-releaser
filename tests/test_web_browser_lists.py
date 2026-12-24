"""The lists in a real browser (docs/features/web-ui-lists.md, acceptance criteria "Browser tests")

Skipped if Playwright or its Chromium is not installed, see tests/browser_tools.py.
"""
import pytest

from browser_tools import open_page, wait_until
from test_data_retention import make_old
from test_lists import LIST_WORKFLOWS, insert_objects
from web_server import USERS, Web_Server


pytestmark = pytest.mark.browser


@pytest.fixture(scope='module')
def server(browser):
    """Started after `browser`: without Playwright the module is skipped before the web app is started"""
    s = Web_Server(workflows=LIST_WORKFLOWS, users={**USERS, 'canceler': {'permissions': {'general': ['read', 'cancel workflow'], 'workflows': {}}},
                                                         'deleter': {'permissions': {'general': ['read', 'delete workflow'], 'workflows': {}}}}).start()
    yield s
    s.close()


@pytest.fixture()
def boss(server):
    return server.client('boss')


def versions(page) -> list[str]:
    return page.locator('#deployments tbody tr td:nth-child(2)').all_inner_texts()



def test_filter_sort_and_open_deployments(server, browser_context, boss):

    deployments = [boss.create_deployment('fields_wf') for _ in range(3)]
    boss.post(f"/api/cancel_deployment/{deployments[0]}")
    try:
        page, watch = open_page(browser_context, server, '/project/fields')

        # Newest first
        assert versions(page) == ['Version 3', 'Version 2', 'Version 1']

        page.locator('#deployments th[data-field="version"] .sortable').click()
        assert versions(page) == ['Version 1', 'Version 2', 'Version 3']

        # Open ones only
        page.locator('label[for="which-open"]').click()
        assert versions(page) == ['Version 2', 'Version 3']
        page.locator('label[for="which-all"]').click()

        page.select_option('.bootstrap-table-filter-control-status', 'canceled')
        wait_until(page, "$('#deployments').bootstrapTable('getData').length === 1")
        assert versions(page) == ['Version 1']

        # A click on the row (not on the link) opens the deployment
        with page.expect_navigation():
            page.locator('#deployments tbody tr td:nth-child(4)').first.click()
        assert page.url.endswith(f"/show_details/{deployments[0]}")

        watch.assert_clean()
    finally:
        for deployment in deployments:
            boss.post(f"/api/cancel_deployment/{deployment}")



def test_cancel_and_delete_the_selected_deployments(server, browser_context, boss):
    """docs/features/web-ui-list-actions.md"""

    old, ready, other = [boss.create_deployment('queue_wf') for _ in range(3)]
    boss.post(f"/api/cancel_deployment/{old}")
    make_old(server, old)
    try:
        page, watch = open_page(browser_context, server, '/project/queue')
        cancel = page.locator('[data-action="cancel-deployments"]')
        delete = page.locator('[data-action="delete-deployments"]')

        def select(version: int) -> None:
            page.locator('#deployments tbody tr', has_text=f"Version {version}").locator('input[type="checkbox"]').click()

        # Nothing selected
        assert cancel.get_attribute('aria-disabled') == delete.get_attribute('aria-disabled') == 'true'
        assert delete.get_attribute('title') == 'Select deployments first'

        # A click on the checkbox doesn't open the deployment. An open one can't be deleted, the reason is the tooltip
        select(2)
        assert page.url.endswith('/project/queue')
        assert cancel.inner_text().strip() == 'Cancel (1)'
        assert delete.get_attribute('aria-disabled') == 'true' and 'Only finished or canceled' in delete.get_attribute('title')

        # The old canceled one is left out of the cancel, and named
        select(1)
        assert cancel.inner_text().strip() == 'Cancel (1)' and delete.inner_text().strip() == 'Delete (1)'
        cancel.click()
        assert page.locator('.swal2-title').inner_text() == 'Cancel 1 deployment?'
        assert 'Version 1: Is already canceled' in page.locator('.swal2-html-container').inner_text()
        # Not confirmed: nothing happens
        page.locator('.swal2-cancel').click()
        page.locator('.swal2-container').wait_for(state='detached')
        assert watch.posts('/api/cancel_deployment/') == []

        cancel.click()
        with page.expect_navigation():
            page.locator('.swal2-confirm').click()
        page.wait_for_load_state('networkidle')
        assert boss.get_deployment(ready)['general']['status'] == 'canceled'
        assert boss.get_deployment(other)['general']['status'] != 'canceled'

        # Another filter clears the selection: nothing is deleted which can't be seen
        select(1)
        page.locator('label[for="which-open"]').click()
        assert delete.get_attribute('aria-disabled') == 'true'
        page.locator('label[for="which-all"]').click()
        assert delete.get_attribute('aria-disabled') == 'true'

        select(1)
        delete.click()
        assert "can't be undone" in page.locator('.swal2-html-container').inner_text()
        with page.expect_navigation():
            page.locator('.swal2-confirm').click()
        page.wait_for_load_state('networkidle')
        assert versions(page) == ['Version 3', 'Version 2']
        assert boss.get(f"/api/v2/deployments/{old}")[0] == 404

        watch.assert_clean()
    finally:
        for deployment in [ready, other]:
            boss.post(f"/api/cancel_deployment/{deployment}")



def test_buttons_are_disabled_without_their_permission(server, browser_context, boss):

    deployment = boss.create_deployment('par_wf')
    boss.post(f"/api/cancel_deployment/{deployment}")
    make_old(server, deployment)

    # With one of the permissions rows can be selected, without both there are no checkboxes
    for user, missing in [('canceler', ['delete']), ('deleter', ['cancel']), ('runner', ['cancel', 'delete'])]:
        checkboxes = len(missing) == 1
        browser_context.clear_cookies()
        page, watch = open_page(browser_context, server, '/project/par', user=user)

        assert page.locator('#deployments tbody input[type="checkbox"]').count() == (1 if checkboxes else 0)
        if checkboxes:
            page.locator('#deployments tbody input[type="checkbox"]').click()

        for name in missing:
            button = page.locator(f'[data-action="{name}-deployments"]')
            assert button.is_visible() and button.get_attribute('aria-disabled') == 'true'
            assert button.get_attribute('title') == f"Needs the permission '{name} workflow'"
            button.click(force=True)
            assert page.locator('.swal2-container').count() == 0
        watch.assert_clean()
        page.close()



def test_page_through_and_search_objects(server, browser_context, boss):

    deployment = boss.create_deployment('seq_wf')
    insert_objects(server, deployment, [('prodlib', f"item{i:03}", 'pgm') for i in range(60)])
    try:
        page, watch = open_page(browser_context, server, '/list-objects')

        assert page.locator('#objects tbody tr').count() == 25
        assert 'of 60 rows' in page.locator('.pagination-info').inner_text()

        page.locator('.page-link[aria-label="to page 3"]').click()
        wait_until(page, "document.querySelectorAll('#objects tbody tr').length === 10")

        page.locator('.bootstrap-table .search input').press_sequentially('item05')
        wait_until(page, "document.querySelector('.pagination-info').textContent.includes('of 10 rows')", timeout=10000)
        assert all(name.startswith('item05') for name in page.locator('#objects tbody tr td:nth-child(3)').all_inner_texts())

        page.locator('#objects tbody [data-action="object-history"]').first.click()
        page.wait_for_selector('#object-history.show')
        assert page.locator('#object-history-body table a').first.get_attribute('href') == f"/show_details/{deployment}"
        # The events of the object in all deployments (docs/features/object-events.md)
        events = page.locator('#object-history-body a', has_text='Events of this object').get_attribute('href')
        assert events.startswith('/events?') and 'name=item05' in events and 'prod_lib=prodlib' in events

        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")



def test_start_a_workflow_with_its_fields(server, browser_context, boss):

    page, watch = open_page(browser_context, server, '/project/fields')

    page.locator('[data-action="start-workflow"]').first.click()
    assert page.locator('.swal2-title').inner_text() == 'Start a workflow'
    page.locator('#start-workflow-name').select_option('fields_wf')
    page.locator('.swal2-html-container label', has_text='jira.issue').wait_for()
    page.locator('#start-field-0').fill('T-<9>')
    page.locator('#start-field-1').fill('ERP-1')

    with page.expect_navigation():
        page.locator('.swal2-confirm').click()

    deployment = int(page.url.rstrip('/').split('/')[-1])
    try:
        assert boss.get_deployment(deployment)['custom_data'] == {'ticket': 'T-<9>', 'jira': {'issue': 'ERP-1'}}
        watch.assert_clean()
    finally:
        boss.post(f"/api/cancel_deployment/{deployment}")
