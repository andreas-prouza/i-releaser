"""
New workflow files from the templates in etc/examples/workflows/ (docs/features/setup-page.md#workflow-from-a-template).

Only the name, the project, the target host and the directories can be chosen. Stages, steps and commands are always
those of the template: whoever creates a workflow this way can't add a command. The values go into commands and paths
of the steps, so they are checked strictly.
"""
import copy
import glob
import logging
import os
import re
import shutil

from etc import constants
from modules import errors, files
from modules.workflow import Invalid_Workflow_Error, MissingProcessingStepMappingException, StageRecursionException, Workflow


TEMPLATES_DIR = os.path.join(constants.C_LOCAL_BASE_DIR, 'etc', 'examples', 'workflows')

# Runs without changes on every system. A new installation has it as its only workflow (setup3.13.sh)
EXAMPLE = 'parallel_example'

LOCAL_HOSTS = ('localhost', '127.0.0.1')

# Attributes of the stages which belong to the system: their values in the templates are only samples
FIELDS = {
    'host': 'Target system (host name or IP address)',
    'build_dir': 'Build directory on this system',
    'remote_dir': 'Directory on the target system',
}

_NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,63}')
# Never with a `-` at the start: ssh and scp would take it as an option (e.g. -oProxyCommand=...), quoting doesn't help
_HOST = re.compile(r'[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,251}[A-Za-z0-9_])?')
_DIRECTORY = re.compile(r'(?:/[A-Za-z0-9._-]+)+/?')



def get_templates() -> dict[str, dict]:
    """The templates by the name of their file (without .json)"""

    templates = {}

    for file in sorted(glob.glob(os.path.join(TEMPLATES_DIR, '*.json'))):
        try:
            template = files.getJson(file)
            template.pop('$schema', None)
            templates[os.path.basename(file)[:-len('.json')]] = template
        except Exception as e:
            logging.error(f"Workflow template {file} can't be read: {e}")

    return templates



def get_samples(template: dict) -> dict[str, list[str]]:
    """The sample values of the template which have to be replaced: {'host': ['test400'], ...}. `localhost` isn't one."""

    samples = {}

    for field in FIELDS:
        values = list(dict.fromkeys(stage[field] for stage in template.get('stages', []) if stage.get(field)))
        values = [value for value in values if not (field == 'host' and value in LOCAL_HOSTS)]
        if values:
            samples[field] = values

    return samples



def is_host(value) -> bool:
    return isinstance(value, str) and _HOST.fullmatch(value) is not None



def is_directory(value) -> bool:
    """An absolute path without `..`. Not the root directory: scripts may clear it."""
    return isinstance(value, str) and len(value) <= 1000 and _DIRECTORY.fullmatch(value) is not None and not {'.', '..'} & set(value.split('/'))



def _check_value(field: str, value) -> str:

    value = value.strip() if isinstance(value, str) else ''

    if value == '':
        raise errors.Invalid_Input_Error(f"'{field}' is missing")

    if field in ('name', 'project'):
        if _NAME.fullmatch(value) is None:
            raise errors.Invalid_Input_Error(f"'{field}' may only have letters, digits, '_' and '-' (at most 64, not starting with '-')")
        # The names of workflows have no case
        return value.lower() if field == 'name' else value

    if field == 'host':
        if not is_host(value):
            raise errors.Invalid_Input_Error("'host' has to be a host name or an IPv4 address (letters, digits, '.', '_' and '-', not starting with '-')")
        return value

    if not is_directory(value):
        raise errors.Invalid_Input_Error(f"'{field}' has to be an absolute path with letters, digits, '.', '_', '-' and '/', without '..'")
    return value.rstrip('/')



def build(template_name: str, values: dict) -> dict:
    """
    The workflow of a template with the values `name`, `project` and those of FIELDS which the template has.
    Each value counts for all stages with a sample value.

    Raises:
        errors.Not_Found_Error: No such template
        errors.Invalid_Input_Error: A value is missing, invalid or not used by the template
    """

    template = get_templates().get(template_name) if isinstance(template_name, str) else None
    if template is None:
        raise errors.Not_Found_Error(f"There is no workflow template '{template_name}'")

    if not isinstance(values, dict):
        raise errors.Invalid_Input_Error("'values' has to be an object")

    samples = get_samples(template)
    fields = ['name', 'project', *samples]

    unknown = sorted(str(key) for key in values if key not in fields)
    if unknown:
        raise errors.Invalid_Input_Error(f"The template '{template_name}' has no {', '.join(unknown)}")

    checked = {field: _check_value(field, values.get(field)) for field in fields}

    definition = copy.deepcopy(template)
    definition['name'] = checked['name']
    definition['default_project'] = checked['project']

    for stage in definition['stages']:
        for field, sample_values in samples.items():
            if stage.get(field) in sample_values:
                stage[field] = checked[field]

    try:
        Workflow.validate_workflow(copy.deepcopy(definition), f"{checked['name']}.json")
    except (Invalid_Workflow_Error, MissingProcessingStepMappingException, StageRecursionException) as e:
        # E.g. a step of the template which is missing in etc/default_step_action.json of an older installation
        raise errors.Invalid_Input_Error(str(e)) from e

    return definition



def get_workflows_of_project(project: str) -> list[str]:
    return [wf['name'] for wf in Workflow.get_all_workflows_json() if wf.get('default_project') == project]



def get_warnings(definition: dict) -> list[str]:
    """What isn't wrong, but probably not wanted"""

    others = get_workflows_of_project(definition['default_project'])
    if not others:
        return []

    return [f"The project '{definition['default_project']}' is already used by {', '.join(others)}. Deployments of a project share their version numbers "
            "and run in the order of their version: an open deployment of one workflow blocks the others."]



def check_new(name: str) -> None:
    """
    Raises:
        errors.Conflict_Error: There is already a workflow or a file with this name (without case)
    """

    if name in [wf['name'].lower() for wf in Workflow.get_all_workflows_json()]:
        raise errors.Conflict_Error(f"There is already a workflow '{name}'")

    # Also an invalid file, which isn't in the list of the workflows
    if f"{name}.json" in [os.path.basename(file).lower() for file in Workflow.get_workflow_files()]:
        raise errors.Conflict_Error(f"There is already a file '{name}.json' in {constants.C_WORKFLOWS_DIR}")



def create(template_name: str, values: dict) -> tuple[dict, str]:
    """
    Writes a new workflow file. An existing one is never changed.

    Returns:
        tuple: The workflow and the path of its file
    """

    definition = build(template_name, values)
    file = os.path.join(constants.C_WORKFLOWS_DIR, f"{definition['name']}.json")

    # Two requests at the same time, also in different processes of the web app
    with files.lock(f"{constants.C_WORKFLOWS_DIR}.lock"):
        check_new(definition['name'])
        files.writeJson(definition, file)
        # A new file of writeJson is only readable by its owner, but the processing service may run as another user
        shutil.copymode(os.path.join(TEMPLATES_DIR, f"{template_name}.json"), file)

    logging.info(f"Workflow {definition['name']} created from the template {template_name}: {file}")
    return definition, file



def get_leftover_samples(workflows: list[dict]) -> dict[str, list[str]]:
    """
    Workflows which still have sample values of a template: {name: ["DEPLOY: host = test400", ...]}

    The sample host is a clear sign: then the directories are listed too. Without it, only a sample `build_dir` which
    doesn't exist here is reported: the sample directories are usual names, so an installation may really use them.
    """

    samples = {field: set() for field in FIELDS}
    for template in get_templates().values():
        for field, values in get_samples(template).items():
            samples[field] |= set(values)

    result = {}

    for wf in workflows:
        stages = wf.get('stages', [])
        has_sample_host = any(stage.get('host') in samples['host'] for stage in stages)

        found = []
        for stage in stages:
            for field in FIELDS:
                value = stage.get(field)
                if value not in samples[field]:
                    continue
                if has_sample_host or (field == 'build_dir' and not os.path.isdir(value)):
                    found.append(f"{stage['name']}: {field} = {value}")
        if found:
            result[wf['name']] = found

    return result
