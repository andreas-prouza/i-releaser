"""
Use cases of the events of objects and deployments (docs/features/object-events.md): the list with filters,
the timeline of one object, the CSV export.
"""
import csv
import datetime
import io
import json

from modules import errors, object_events, permission_config
from modules.application import deployments
from modules.application.object_details import get_object
from modules.db import meta_file_data, object_event_data


MAX_EXPORT = 10000

# Columns of the CSV export
CSV_COLUMNS = ['time', 'project', 'version', 'workflow', 'stage', 'step', 'prod_lib', 'name', 'type', 'attribute', 'event', 'level',
               'old_value', 'new_value', 'user', 'message', 'details']



def _readable() -> list[str]|None:
    return permission_config.get_readable_workflows(meta_file_data.get_workflow_names())



def _utc(value: str|None, name: str) -> str|None:
    """ISO 8601 (a date alone is midnight UTC) as it's stored: UTC with milliseconds"""

    if value is None or value == '':
        return None

    try:
        time = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise errors.Invalid_Input_Error(f"'{name}' has to be a time in ISO 8601, e.g. 2026-12-23T08:00:00+01:00") from None

    if time.tzinfo is None:
        time = time.replace(tzinfo=datetime.timezone.utc)

    return time.astimezone(datetime.timezone.utc).isoformat(timespec='milliseconds')



def _filters(project: str|None=None, deployment: int|None=None, prod_lib: str|None=None, name: str|None=None, type: str|None=None,
             attribute: str|None=None, event: str|None=None, level: str|None=None, stage: str|None=None, user: str|None=None,
             time_from: str|None=None, time_to: str|None=None, intermediate: bool=True) -> dict:

    events = [e.strip() for e in event.split(',') if e.strip()] if event else None

    if events and not all(object_events.EVENT_NAME.fullmatch(e) for e in events):
        raise errors.Invalid_Input_Error(f"Invalid event '{event}'")

    if level and level not in object_events.LEVELS:
        raise errors.Invalid_Input_Error(f"'level' has to be one of {', '.join(object_events.LEVELS)}")

    return {
        'project': project or None, 'meta_file_id': deployment, 'prod_lib': prod_lib, 'name': name, 'type': type, 'attribute': attribute,
        'events': events, 'level': level or None, 'stage': stage or None, 'user': user or None,
        'time_from': _utc(time_from, 'from'), 'time_to': _utc(time_to, 'to'),
        'hide_status': None if intermediate else object_events.INTERMEDIATE_STATUS,
    }



def list_events(limit: int=deployments.DEFAULT_LIMIT, cursor: str|None=None, **filters) -> tuple[list[dict], str|None]:
    """
    Events of the deployments the current user may read, newest first.

    Args:
        filters: project, deployment (id), prod_lib, name (a `*` at the end: names which start with it), type, attribute,
            event (several separated by commas), level, stage, user, time_from, time_to (ISO 8601),
            intermediate (False: without the intermediate statuses like `saving`).
            With an object filter also the events of the deployments which contain the object.

    Returns:
        tuple: items, cursor of the next page (None if it's the last one)
    """

    limit = deployments.check_limit(limit)
    rows = object_event_data.get_page(_readable(), before_id=deployments.decode_cursor(cursor), limit=limit + 1, **_filters(**filters))
    more = len(rows) > limit
    rows = rows[:limit]

    return rows, deployments.encode_cursor(rows[-1]['id']) if more else None



def get_object_timeline(meta_file_id: int, object_id: int, intermediate: bool=False, limit: int=200, cursor: str|None=None) -> dict:
    """
    The timeline of an object in a deployment (its dialog on the deployment page): its events, those of the deployment,
    and its events in the deployments which roll this one back (each marked with `in_rollback`).

    Returns:
        dict: items, next_cursor, rollback_of, rollbacks (the links of the deployment)
    """

    mf = deployments.get_deployment(meta_file_id)
    obj = get_object(mf, object_id)
    limit = deployments.check_limit(limit)

    rows = object_event_data.get_object_timeline(_readable(), meta_file_id, obj.prod_lib, obj.name, obj.type, obj.attribute,
                                                 hide_status=None if intermediate else object_events.INTERMEDIATE_STATUS,
                                                 before_id=deployments.decode_cursor(cursor), limit=limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]

    for row in rows:
        row['in_rollback'] = row['meta_file_id'] != meta_file_id

    return {'items': rows, 'next_cursor': deployments.encode_cursor(rows[-1]['id']) if more else None, **get_rollback_links(meta_file_id)}



def get_rollback_links(meta_file_id: int) -> dict:
    """The deployment which this one rolls back, and the ones which roll it back: only those the user may read"""

    links = meta_file_data.get_rollback_links(meta_file_id)
    readable = _readable()

    def allowed(link: dict|None) -> bool:
        return link is not None and (readable is None or link['workflow'] in readable)

    return {'rollback_of': links['rollback_of'] if allowed(links['rollback_of']) else None,
            'rollbacks': [link for link in links['rollbacks'] if allowed(link)]}



def get_event_names() -> list[str]:
    """For the filter of the page: the events of i-Releaser and those which have been recorded"""

    own = [object_events.ADDED, object_events.STATUS_CHANGED, object_events.READY_CHANGED, object_events.LEVEL_CHANGED,
           object_events.PROPERTIES_CHANGED, object_events.APPROVED, object_events.APPROVAL_INVALID]
    return sorted(set(own) | set(object_event_data.get_event_names()))



def export_csv(**filters) -> str:
    """The events of the filters as CSV, newest first, at most MAX_EXPORT"""

    rows = object_event_data.get_page(_readable(), limit=MAX_EXPORT, **_filters(**filters))

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, extrasaction='ignore')
    writer.writeheader()

    for row in rows:
        row = dict(row)
        row['details'] = json.dumps(row['details']) if row['details'] is not None else ''
        # A value which starts with = + - @ could be run as a formula by a spreadsheet
        writer.writerow({key: _safe_cell(value) for key, value in row.items()})

    return out.getvalue()



def _safe_cell(value):
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value
