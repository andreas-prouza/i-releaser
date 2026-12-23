"""Reading the events of objects and deployments (docs/features/object-events.md). Written by modules/object_events.py."""
import json

from modules.db import app_sqlite
from modules.db.deployment_list_data import _escape_like, _workflow_filter


_SELECT = """
    SELECT e.id, e.time, e.meta_file_id, e.deploy_object_id, e.prod_lib, e.name, e.type, e.attribute, e.stage, e.step,
           e.event, e.level, e.old_value, e.new_value, e.user, e.message, e.details,
           mf.project, dv.version, wd.name AS workflow, mf.rollback_of
      FROM object_events e
      JOIN meta_files mf ON mf.id = e.meta_file_id
      LEFT JOIN deploy_versions dv ON dv.id = mf.deploy_version_id
      LEFT JOIN workflow_definitions wd ON wd.meta_file_id = mf.id
"""



def _object_condition(alias: str, prod_lib: str|None, name: str|None, type: str|None, attribute: str|None) -> tuple[list[str], list]:
    """
    Conditions on the object columns of a table. `name` with a `*` at the end: names which start with it (as on IBM i).
    The objects are stored in lower case.
    """

    conditions, params = [], []

    if name:
        name = name.lower()
        if name.endswith('*'):
            conditions.append(f"{alias}.name LIKE ? ESCAPE '\\'")
            params.append(_escape_like(name[:-1]) + '%')
        else:
            conditions.append(f"{alias}.name = ?")
            params.append(name)

    for column, value in [('prod_lib', prod_lib), ('type', type), ('attribute', attribute)]:
        if value:
            conditions.append(f"{alias}.{column} = ?")
            params.append(value.lower())

    return conditions, params



def get_page(workflows: list[str]|None, project: str|None=None, meta_file_id: int|None=None, prod_lib: str|None=None, name: str|None=None,
             type: str|None=None, attribute: str|None=None, events: list[str]|None=None, level: str|None=None, stage: str|None=None,
             user: str|None=None, time_from: str|None=None, time_to: str|None=None, hide_status: list[str]|None=None,
             with_deployment_events: bool=True, before_id: int|None=None, limit: int=50) -> list[dict]:
    """
    Events newest first.

    Args:
        workflows: Only deployments of these workflows (None: all)
        prod_lib, name, type, attribute: Only events of these objects; with `with_deployment_events` also the events of
            the deployments (not of an object, e.g. an approval) which contain such an object
        events: Only these events
        time_from, time_to: UTC, ISO 8601; from inclusive, to exclusive
        hide_status: Leave out changes to these statuses (e.g. the intermediate ones)
    """

    conditions, params = ['1 = 1'], []

    object_conditions, object_params = _object_condition('e', prod_lib, name, type, attribute)

    if object_conditions:
        condition = f"({' AND '.join(object_conditions)})"
        params += object_params

        if with_deployment_events:
            in_deployment, in_params = _object_condition('do', prod_lib, name, type, attribute)
            condition = (f"({condition} OR (e.deploy_object_id IS NULL AND e.meta_file_id IN "
                         f"(SELECT do.meta_file_id FROM deploy_objects do WHERE {' AND '.join(in_deployment)})))")
            params += in_params

        conditions.append(condition)

    for column, value in [('mf.project', project), ('e.meta_file_id', meta_file_id), ('e.level', level), ('e.stage', stage)]:
        if value is not None and value != '':
            conditions.append(f"{column} = ?")
            params.append(value)

    if user:
        conditions.append("LOWER(e.user) = ?")
        params.append(user.lower())

    if events:
        conditions.append(f"e.event IN ({', '.join('?' * len(events))})")
        params += events

    if time_from:
        conditions.append("e.time >= ?")
        params.append(time_from)

    if time_to:
        conditions.append("e.time < ?")
        params.append(time_to)

    if hide_status:
        conditions.append(f"NOT (e.event = 'status_changed' AND e.new_value IN ({', '.join('?' * len(hide_status))}))")
        params += hide_status

    if before_id is not None:
        conditions.append("e.id < ?")
        params.append(before_id)

    where, workflow_params = _workflow_filter('e.meta_file_id', workflows)

    with app_sqlite.get_db_connection() as conn:
        rows = conn.execute(f"{_SELECT} WHERE {' AND '.join(conditions)} {where} ORDER BY e.id DESC LIMIT ?",
                            (*params, *workflow_params, limit)).fetchall()

    return [_to_dict(row) for row in rows]



def get_object_timeline(workflows: list[str]|None, meta_file_id: int, prod_lib: str, name: str, type: str, attribute: str,
                        hide_status: list[str]|None=None, before_id: int|None=None, limit: int=200) -> list[dict]:
    """
    Events of an object in a deployment, newest first: its own, those of the deployment, and its events in the
    deployments which roll this one back (`rollback_of`, docs/features/object-events.md, requirement 5).
    """

    identity = "e.prod_lib = ? AND e.name = ? AND e.type = ? AND e.attribute = ?"
    obj = [prod_lib, name, type, attribute]

    conditions = [f"""((e.meta_file_id = ? AND (e.deploy_object_id IS NULL OR ({identity})))
                       OR (e.meta_file_id IN (SELECT id FROM meta_files WHERE rollback_of = ?) AND e.deploy_object_id IS NOT NULL AND {identity}))"""]
    params = [meta_file_id, *obj, meta_file_id, *obj]

    if hide_status:
        conditions.append(f"NOT (e.event = 'status_changed' AND e.new_value IN ({', '.join('?' * len(hide_status))}))")
        params += hide_status

    if before_id is not None:
        conditions.append("e.id < ?")
        params.append(before_id)

    where, workflow_params = _workflow_filter('e.meta_file_id', workflows)

    with app_sqlite.get_db_connection() as conn:
        rows = conn.execute(f"{_SELECT} WHERE {' AND '.join(conditions)} {where} ORDER BY e.id DESC LIMIT ?",
                            (*params, *workflow_params, limit)).fetchall()

    return [_to_dict(row) for row in rows]



def get_event_names() -> list[str]:
    """All names of events which have been recorded (for the filter of the page)"""

    with app_sqlite.get_db_connection() as conn:
        return [row['event'] for row in conn.execute("SELECT DISTINCT event FROM object_events ORDER BY event")]



def _to_dict(row) -> dict:

    event = dict(row)

    try:
        event['details'] = json.loads(event['details']) if event['details'] else None
    except ValueError:
        pass

    return event
