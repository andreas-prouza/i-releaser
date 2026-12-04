"""
What a developer reads about the objects of a deployment on the deployment page (docs/features/object-details-in-web-app.md):
where an object goes in each stage, its source (and the changes since its last deployment), the steps which name it,
and the compile list of the deployment.

All functions check the permission `read` of the workflow.

Raises (all functions):
    errors.Not_Found_Error, errors.Permission_Denied_Error, errors.Invalid_Input_Error
"""
from __future__ import annotations

import difflib
import json
import os
import re

from modules import errors, meta_file, permission_config
from modules.application import deployments
from modules.db import app_sqlite, deployment_list_data, meta_file_data


MAX_SOURCE_BYTES = 512 * 1024
MAX_STEPS = 100
MAX_CMD_LENGTH = 300
MAX_COMPILE_LIST_LIMIT = 200
MAX_RAW_LENGTH = 2000

# Characters of IBM i names besides letters and digits: a name is found as a whole word
NAME_CHARS = r'\w$#@'



def get_object(mf: meta_file.Meta_File, object_id: int):

    obj = next((o for o in mf.deploy_objects if o.id == object_id), None)

    if obj is None:
        raise errors.Not_Found_Error(f"Object {object_id} not found in deployment {mf.id}")

    return obj



#---------------------------------------------------------
# Details
#---------------------------------------------------------

def get_targets(mf: meta_file.Meta_File, obj) -> list[dict]:
    """
    The library the object goes to in each stage with steps: the production library, or its mapping of the stage
    (`lib_mapping` with the production library as key, docs/workflow.md, as scripts/examples/target_deployment.py)
    """

    targets = []

    for stage in mf.stages:
        if not stage.processing_steps:
            continue
        mapping = stage.lib_mapping or {}
        mapped = bool(stage.lib_replacement_necessary) and obj.prod_lib in mapping
        targets.append({'stage': stage.name, 'stage_id': stage.id, 'library': mapping[obj.prod_lib] if mapped else obj.prod_lib, 'mapped': mapped})

    return targets



def get_previous_deployment(mf: meta_file.Meta_File, obj) -> dict|None:
    """The newest earlier deployment of the same project in which the object was deployed (status finished), of a readable workflow"""

    readable = permission_config.get_readable_workflows(meta_file_data.get_workflow_names())
    rows = deployment_list_data.get_object_history(mf.project, obj.prod_lib, obj.name, obj.type, obj.attribute, workflows=readable)

    return next((row for row in rows if row['meta_file_id'] < mf.id and row['object_status'] == 'finished'), None)



def find_steps(mf: meta_file.Meta_File, obj) -> tuple[list[dict], int]:
    """
    The steps and sub-steps whose command names the object. Steps aren't linked to objects (e.g. the sub-steps of
    scripts/obi.py, or object commands copied into the stages): the name as a whole word, not case sensitive.

    Returns:
        tuple: steps (at most MAX_STEPS), number of all steps found
    """

    pattern = re.compile(rf'(?<![{NAME_CHARS}]){re.escape(obj.name)}(?![{NAME_CHARS}])', re.IGNORECASE)
    found = []

    def search(stage, actions: list[dict], prefix: str) -> None:
        for i, action in enumerate(actions, 1):
            sequence = f"{prefix}{i}"
            cmd = action.get('cmd') or ''
            if pattern.search(cmd):
                runs = action.get('run_history') or []
                last = max(runs, key=lambda run: (str(run.get('create_time') or ''), run.get('id') or 0)) if runs else None
                found.append({
                    'stage': stage.name, 'stage_id': stage.id, 'sequence': sequence, 'step': action.get('processing_step') or '',
                    'status': action.get('status'),
                    'cmd': cmd if len(cmd) <= MAX_CMD_LENGTH else cmd[:MAX_CMD_LENGTH] + ' …',
                    'last_run': None if last is None else {'id': last.get('id'), 'time': last.get('create_time'),
                                                           'has_output': bool(last.get('stdout')), 'has_errors': bool(last.get('stderr'))},
                })
            search(stage, action.get('sub_actions') or [], f"{sequence}.")

    for stage in mf.stages:
        search(stage, stage.actions.get_actions_as_dict(), '')

    return found[:MAX_STEPS], len(found)



def get_object_details(meta_file_id: int, object_id: int) -> dict:

    mf = deployments.get_deployment(meta_file_id)
    obj = get_object(mf, object_id)

    steps, steps_total = find_steps(mf, obj)
    previous = get_previous_deployment(mf, obj)

    return {
        'id': obj.id,
        'targets': get_targets(mf, obj),
        'source': obj.source,
        'has_source': obj.source is not None and find_source_file(mf.meta_dir, obj.source) is not None,
        'previous': None if previous is None else {key: previous[key] for key in ['meta_file_id', 'version', 'workflow', 'deployment_status', 'create_time']},
        'steps': steps,
        'steps_total': steps_total,
    }



#---------------------------------------------------------
# Source
#---------------------------------------------------------

def find_source_file(meta_dir: str|None, source: str) -> str|None:
    """
    The copy of the source in the deployment (`{meta_dir}/src/{source}`, made by scripts/obi.py when the objects are loaded),
    None if there is none. Not the build directory: its source may have changed since. Only files inside `src`.
    """

    if not meta_dir or not source:
        return None

    base = os.path.realpath(os.path.join(meta_dir, 'src'))
    path = os.path.realpath(os.path.join(base, source))

    if not path.startswith(base + os.sep) or not os.path.isfile(path):
        return None

    return path



def read_source_file(path: str) -> dict:

    size = os.path.getsize(path)

    with open(path, 'rb') as f:
        data = f.read(MAX_SOURCE_BYTES)

    if b'\0' in data:
        return {'text': None, 'binary': True, 'truncated': False, 'size': size}

    return {'text': data.decode('utf-8', errors='replace'), 'binary': False, 'truncated': size > MAX_SOURCE_BYTES, 'size': size}



def get_object_source(meta_file_id: int, object_id: int, compare: bool=False) -> dict:
    """
    The source of the object as it was deployed.

    Args:
        compare: Also the changes since the previous deployment of the object (unified diff)
    """

    mf = deployments.get_deployment(meta_file_id)
    obj = get_object(mf, object_id)

    path = find_source_file(mf.meta_dir, obj.source)

    if path is None:
        raise errors.Not_Found_Error(f"The deployment has no copy of the source of {obj.prod_lib}/{obj.name}")

    result = {'source': obj.source, **read_source_file(path)}

    if not compare:
        return result

    previous = get_previous_deployment(mf, obj)
    result['previous'] = None

    if previous is None:
        return result

    with app_sqlite.get_db_connection() as conn:
        previous_dir = meta_file_data.get_meta_dir(conn.cursor(), meta_file_id=previous['meta_file_id'])

    previous_path = find_source_file(previous_dir, previous['source'] or obj.source)
    result['previous'] = {'meta_file_id': previous['meta_file_id'], 'version': previous['version'], 'found': previous_path is not None, 'diff': None}

    if previous_path is None or result['binary']:
        return result

    old = read_source_file(previous_path)
    if old['binary']:
        return result

    result['previous']['diff'] = '\n'.join(difflib.unified_diff(old['text'].splitlines(), result['text'].splitlines(),
                                                                fromfile=f"Version {previous['version']}", tofile='This deployment', lineterm=''))
    result['previous']['truncated'] = old['truncated'] or result['truncated']

    return result



#---------------------------------------------------------
# Compile list
#---------------------------------------------------------

def get_compile_rows(compiles: list) -> list[dict]:
    """One row per source of the compile list (`[{"level": 0, "sources": [{"source": ..., "cmds": [...]}]}]`).
    Its values come from the user who created the deployment: an entry of another form is shown as JSON."""

    rows = []

    for level in compiles:

        if not isinstance(level, dict) or not isinstance(level.get('sources'), list):
            rows.append({'level': None, 'source': None, 'cmds': [], 'raw': json.dumps(level, ensure_ascii=False, default=str)[:MAX_RAW_LENGTH]})
            continue

        for source in level['sources']:
            if not isinstance(source, dict):
                rows.append({'level': level.get('level'), 'source': str(source), 'cmds': [], 'raw': None})
                continue
            cmds = [{'cmd': str(cmd.get('cmd') or ''), 'status': None if cmd.get('status') is None else str(cmd.get('status')), 'ignore': bool(cmd.get('ignore'))}
                    for cmd in source.get('cmds') or [] if isinstance(cmd, dict)]
            rows.append({'level': level.get('level'), 'source': None if source.get('source') is None else str(source.get('source')), 'cmds': cmds, 'raw': None})

    return rows



def has_compile_list(mf: meta_file.Meta_File) -> bool:
    """Without reading the file (it can have up to C_MAX_COMPILE_LIST_SIZE)"""
    return os.path.isfile(mf.get_compile_list_file()) or bool((mf.custom_data or {}).get('compiles'))



def get_compile_list(meta_file_id: int, search: str='', limit: int=50, cursor: str|None=None) -> tuple[list[dict], int, str|None]:
    """
    Returns:
        tuple: rows of the page, number of all rows which match `search`, cursor of the next page (None if it's the last one)
    """

    if not 1 <= limit <= MAX_COMPILE_LIST_LIMIT:
        raise errors.Invalid_Input_Error(f"'limit' has to be between 1 and {MAX_COMPILE_LIST_LIMIT}")

    offset = deployments.decode_cursor(cursor) or 0

    mf = deployments.get_deployment(meta_file_id)
    compiles = mf.get_compile_list()

    if compiles is None:
        raise errors.Not_Found_Error(f"Deployment {meta_file_id} has no compile list")

    rows = get_compile_rows(compiles if isinstance(compiles, list) else [compiles])

    words = search.lower().split()
    if words:
        def text(row: dict) -> str:
            return ' '.join([str(row['level']), row['source'] or '', row['raw'] or ''] + [f"{c['cmd']} {c['status'] or ''}" for c in row['cmds']]).lower()
        rows = [row for row in rows if all(word in text(row) for word in words)]

    more = len(rows) > offset + limit
    return rows[offset:offset + limit], len(rows), deployments.encode_cursor(offset + limit) if more else None
