"""The setup page in a real browser (docs/features/setup-page.md)

Skipped if Playwright or its Chromium is not installed, see tests/browser_tools.py.
"""
import json

import pytest

from browser_tools import horizontal_overflow, open_page, wait_until
from test_setup_page import Setup_Server


pytestmark = pytest.mark.browser

CHECKED = "document.querySelectorAll('#setup-checks tr').length > 0 && document.querySelectorAll('#setup-checks tr[data-status=\"not checked\"]').length === 0"



@pytest.fixture
def server(browser, tmp_path):
    s = Setup_Server(tmp_path)
    s.start()
    yield s
    s.close()



def fill(page, template: str, **values) -> None:
    page.select_option('#workflow-template', template)
    for name, value in values.items():
        page.fill(f"#workflow-field-{name}", value)



def submit(page) -> None:
    page.click('#workflow-form button[type=submit]')



def test_from_the_empty_list_to_the_test_deployment(server, browser_context):

    page, watch = open_page(browser_context, server, '/')
    page.click('[data-setup-link]')
    page.wait_for_url('**/settings/setup')

    # A workflow from a template: only the fields which it uses
    build_dir = server.home
    fill(page, 'deploy_2_test', name='erp', project='erp', host='prod400', build_dir=build_dir, remote_dir=build_dir)
    assert page.locator('#workflow-preview').is_hidden()
    submit(page)
    page.wait_for_selector('#workflow-preview:not([hidden])')

    preview = json.loads(page.locator('#workflow-preview code').inner_text())
    assert (preview['name'], preview['default_project']) == ('erp', 'erp')
    assert server.workflow_files() == ['parallel_example.json'], 'the preview writes nothing'

    page.click('[data-action="create-workflow"]')
    page.wait_for_selector('.swal2-toast')
    assert page.locator('.swal2-toast .swal2-title').inner_text() == 'Workflow erp created'
    with open(server.path('etc', 'workflows', 'erp.json')) as f:
        assert json.load(f) == preview

    # Its directories, scripts and its target system
    assert page.locator('#setup-checks tr[data-check="host"]').get_attribute('data-status') == 'not checked'
    assert server.get_ssh_calls() == []
    page.click('[data-action="run-setup-checks"]')
    wait_until(page, CHECKED)
    assert page.locator('#setup-checks tr[data-check="host"]').get_attribute('data-status') == 'ok'
    assert len(server.get_ssh_calls()) == 1
    assert page.locator('[data-action="run-setup-checks"]').is_enabled()

    # The test deployment
    page.click('[data-action="start-test-deployment"]')
    page.wait_for_url('**/show_details/*')
    deployment = int(page.url.rstrip('/').rsplit('/', 1)[1])
    assert server.client('boss').wait_for_stage(deployment, 'START')['status'] == 'finished'
    watch.assert_clean()



def test_errors_and_warnings_of_the_form(server, browser_context):

    page, watch = open_page(browser_context, server, '/settings/setup')

    # A value which the server refuses
    fill(page, 'deploy_2_test', name='erp', project='test', host='-oProxyCommand=x', build_dir='/a', remote_dir='/b')
    submit(page)
    page.wait_for_selector('#workflow-error:not([hidden])')
    assert page.locator('#workflow-error').inner_text().strip() != ''
    assert page.locator('#workflow-preview').is_hidden()

    # The project of parallel_example: allowed, with a warning
    page.fill('#workflow-field-host', 'prod400')
    assert page.locator('#workflow-error').is_hidden()
    submit(page)
    page.wait_for_selector('#workflow-preview:not([hidden])')
    assert 'parallel_example' in page.locator('#workflow-warnings').inner_text()

    # A changed value isn't the previewed one anymore
    page.fill('#workflow-field-name', 'erp2')
    assert page.locator('#workflow-preview').is_hidden()

    assert server.workflow_files() == ['parallel_example.json']
    watch.assert_clean(allow=('422', ))



@pytest.mark.parametrize('width', [768, 1440])
def test_fits_in_the_window(server, browser_context, width):

    page, watch = open_page(browser_context, server, '/settings/setup')
    page.set_viewport_size({'width': width, 'height': 900})

    assert horizontal_overflow(page) == 0
    watch.assert_clean()
