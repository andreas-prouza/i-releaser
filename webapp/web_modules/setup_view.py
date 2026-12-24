"""
Data of the setup page (docs/features/setup-page.md): what is set up, what is missing and where it's changed.

It reads the real state each time, nothing is stored. Opening the page starts no command and loads no script:
that's the button `Run checks` (modules/setup_checks.py). Nothing here is HTML.
"""
import os

from etc import constants
from modules import current_user, first_admin, notifications, permission_config, permissions, processing_settings, setup_checks, workflow_template
from modules.db import deployment_list_data, user_mfa_data
from modules.workflow import Workflow

from web_modules import health, two_factor
from web_modules.status_view import get_status_view


OK, OPEN, WARNING = 'ok', 'open', 'warning'

FIRST_STAGE = 'START'



def _item(id: str, title: str, status: str, text: str, link: tuple[str, str]|None=None, details: list[str]|None=None) -> dict:
    """link: (URL, text) of the page where it's changed. details: a list below the text"""
    return {'id': id, 'title': title, 'status': status, 'text': text, 'link': link, 'details': details or []}



def get_setup(user: str, default_project: str) -> dict:

    workflows = Workflow.get_all_workflows_json()

    return {
        'groups': [
            {'id': 'users', 'title': 'Users', 'items': get_users()},
            {'id': 'workflows', 'title': 'Workflows', 'items': get_workflows(workflows, default_project)},
            {'id': 'operation', 'title': 'Operation', 'items': get_operation(user)},
        ],
        'checks': add_views(setup_checks.get_checks(workflows)),
        'os_user': current_user.get_os_user(),
        'service_mode': processing_settings.get_processing_mode() == 'service',
        'templates': get_templates(workflows),
        'test': get_test_deployment(user),
    }



def add_views(checks: list[dict]) -> list[dict]:
    """The checks with colour, icon and text of their status, for the script of the page too"""
    return [{**check, 'status_view': get_status_view(check['status']).__dict__} for check in checks]



#-----------------------------------------------------------------------------------------------
# Users
#-----------------------------------------------------------------------------------------------

def get_users() -> list[dict]:

    link = ('/settings/permissions', 'Permissions')
    users = permission_config.PermissionKonfig.get_user_list()
    admins = sorted(user.upper() for user in users if permission_config.is_user_allowed(user, permissions.PermissionAction.ADMIN))

    text = f"{len(admins)} of {len(users)} users: {', '.join(admins)}"
    if len(admins) == 1:
        text = f"Only {admins[0]}. If this login is blocked after failed logins, only the command line on the server helps: add a second administrator"
    items = [_item('administrators', 'Administrators', OK, text, link)]

    if first_admin.is_sample_user_left():
        items.append(_item('sample-user', 'Sample user', WARNING, f"The user {first_admin.SAMPLE_USER.upper()} of the template still exists. "
                           "Whoever has an IBM i profile with this name is an administrator: remove the user", link))
    return items



#-----------------------------------------------------------------------------------------------
# Workflows
#-----------------------------------------------------------------------------------------------

def get_workflows(workflows: list[dict], default_project: str) -> list[dict]:

    link = ('/workflows', 'Workflows')
    names = [wf['name'] for wf in workflows]
    own = [name for name in names if name != workflow_template.EXAMPLE]

    if own:
        items = [_item('workflows', 'Your workflows', OK, ', '.join(own), link)]
    else:
        text = f"Only the example {workflow_template.EXAMPLE}" if names else 'There is no workflow'
        items = [_item('workflows', 'Your workflows', OPEN, f"{text}: create one from a template below, or write a file in {constants.C_WORKFLOWS_DIR}", link)]

    invalid = Workflow.get_invalid_workflow_files()
    if invalid:
        items.append(_item('invalid-workflows', 'Invalid workflow files', OPEN, 'These files are left out:', link,
                           [f"{os.path.basename(file)}: {error}" for file, error in invalid.items()]))

    leftovers = workflow_template.get_leftover_samples(workflows)
    if leftovers:
        items.append(_item('sample-values', 'Sample values', OPEN, f"These workflows still have values of their template. Change them in {constants.C_WORKFLOWS_DIR}:", link,
                           [f"{name}: {', '.join(values)}" for name, values in leftovers.items()]))

    projects = {wf.get('default_project') for wf in workflows}
    if default_project in projects:
        items.append(_item('default-project', 'Default project', OK, f"{default_project}, shown after the login"))
    else:
        items.append(_item('default-project', 'Default project', OPEN, f"No workflow has the project '{default_project}', which is shown after the login. "
                           "Set C_DEFAULT_PROJECT in webapp/etc/global_cfg.py to the project of a workflow and restart the web app"))
    return items



def get_templates(workflows: list[dict]) -> list[dict]:
    """For the form: the fields of each template and the values it starts with"""

    names = {wf['name'].lower() for wf in workflows}
    projects = {wf.get('default_project') for wf in workflows}

    result = []
    for name, template in workflow_template.get_templates().items():
        samples = workflow_template.get_samples(template)
        project = template.get('default_project', '')
        result.append({
            'name': name,
            'stages': ' → '.join(stage['name'] for stage in template.get('stages', [])),
            'fields': [
                # Empty if it would be refused or not wanted: a name or a project which is already used
                {'name': 'name', 'label': 'Name of the workflow', 'value': '' if name.lower() in names else name, 'sample': name},
                {'name': 'project', 'label': 'Project', 'value': '' if project in projects else project, 'sample': project},
                *[{'name': field, 'label': workflow_template.FIELDS[field], 'value': '', 'sample': ', '.join(values)} for field, values in samples.items()],
            ],
        })
    return result



#-----------------------------------------------------------------------------------------------
# Operation
#-----------------------------------------------------------------------------------------------

def get_operation(user: str) -> list[dict]:
    return [_get_processing(), _get_retention(), _get_two_factor(user), _get_notifications()]



def _get_processing() -> dict:

    link = ('/settings/processing', 'Processing')
    problem = health.check_processing_service()

    if problem is not None:
        return _item('processing', 'Processing of stages', OPEN, f"{problem}: stages wait until it's started", link)

    if processing_settings.get_processing_mode() == 'service':
        return _item('processing', 'Processing of stages', OK, 'By the processing service: stages keep running when the web app is restarted', link)

    return _item('processing', 'Processing of stages', OK, 'In the web app: a running stage ends when the web app is restarted. The processing service avoids this', link)



def _get_retention() -> dict:

    days = constants.C_RETENTION_DAYS
    text = f"Finished and canceled deployments are removed {days} days after their last change" if days else 'Deployments are never removed (C_RETENTION_DAYS = 0)'
    return _item('retention', 'Data retention', OK, text, ('/settings/configuration', 'Settings'))



def _get_two_factor(user: str) -> dict:

    title = 'Two-factor authentication'

    if two_factor.get_policy() == 'off':
        return _item('two-factor', title, WARNING, 'Turned off for all users (C_2FA_POLICY in etc/settings.py)', ('/settings/security', 'Security'))

    if user_mfa_data.is_enabled(user):
        return _item('two-factor', title, OK, 'Set up for your account', ('/user', 'My account'))

    return _item('two-factor', title, WARNING, 'Not set up for your account. An administrator can change users, settings and workflows with the password alone', ('/user', 'My account'))



def get_sample_channels(config: dict) -> list[str]:
    """Channels which are used by a rule and still have the address of the template: nothing is sent with them"""

    used = {rule['channel'] for rule in config.get('rules', [])}
    return [name for name, channel in config['channels'].items() if name in used and notifications.is_sample(channel)]



def _get_notifications() -> dict:

    title = 'Notifications'
    link = ('/settings', 'System')
    config = notifications.load_config()

    if config is None:
        if os.path.isfile(constants.C_NOTIFICATIONS_CONFIG):
            return _item('notifications', title, OPEN, f"{constants.C_NOTIFICATIONS_CONFIG} is invalid: no messages are sent", link)
        return _item('notifications', title, OK, f"Not used: there is no {constants.C_NOTIFICATIONS_CONFIG}", link)

    samples = get_sample_channels(config)
    if samples:
        return _item('notifications', title, WARNING, f"Nothing is sent with {', '.join(samples)}: still the sample address of the template. "
                     f"Adapt {constants.C_NOTIFICATIONS_CONFIG}, or remove the file if you don't need notifications", link)

    return _item('notifications', title, OK, f"Channels: {', '.join(config.get('channels', {})) or 'none'}", link)



#-----------------------------------------------------------------------------------------------
# Test deployment
#-----------------------------------------------------------------------------------------------

def get_test_deployment(user: str) -> dict|None:
    """
    Returns:
        dict|None: {'workflow', 'project', 'reason'}. `reason`: why it can't be started now, None if it can. None without the workflow.
    """

    wf = next((wf for wf in Workflow.get_all_workflows_json() if wf['name'].lower() == workflow_template.EXAMPLE), None)
    if wf is None:
        return None

    reason = None
    project = wf['default_project']

    for action, stage in [(permissions.PermissionAction.START_WORKFLOW, None), (permissions.PermissionAction.RUN_WORKFLOW, FIRST_STAGE)]:
        if not permission_config.is_user_allowed(user, action, wf['name'], stage):
            reason = f"Needs the permission '{action.value}'"
            break
    else:
        # Deployments of a project run in the order of their version
        open_deployments = deployment_list_data.get_open_counts().get(project, 0)
        if open_deployments and not wf.get('parallel_deployment_execution_allowed'):
            reason = f"The project '{project}' has an open deployment. Finish or cancel it first"

    return {'workflow': wf['name'], 'project': project, 'reason': reason}
