"""
Events of objects and deployments (docs/features/object-events.md): when an object got a status, was included or
excluded, was approved, which checks found something about it.

Recorded by i-Releaser:
  * a change of the status, `ready`, the level or the properties of an object, when the object is saved
    (in the same transaction, so every script is covered without changes),
  * a new object of a deployment,
  * an approval of the four-eyes check, and when it becomes invalid.

Scripts add their own (e.g. a check which found a problem with an object):

    from modules import object_events

    object_events.add(meta_file, obj, 'check_failed', stage=stage_obj, level='error', message='Column ZIP gets shorter')
    object_events.add(meta_file, None, 'check_passed', stage=stage_obj, message='Disk usage 71 %')   # of the deployment
"""
from __future__ import annotations

import contextlib
import datetime
import json
import logging
import re
import sqlite3
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modules import deploy_object as do, meta_file as mf, stages as s


# Events which i-Releaser records itself
ADDED = 'added'
STATUS_CHANGED = 'status_changed'
READY_CHANGED = 'ready_changed'
LEVEL_CHANGED = 'level_changed'
PROPERTIES_CHANGED = 'properties_changed'
APPROVED = 'approved'
APPROVAL_INVALID = 'approval_invalid'

LEVELS = ['info', 'warning', 'error']

# Names of events of scripts: like `check_failed`
EVENT_NAME = re.compile(r'[a-z][a-z0-9_]{0,39}')

MAX_MESSAGE = 2000
MAX_DETAILS = 16 * 1024

# Status of an object while a step works on it: hidden in the timeline by default
INTERMEDIATE_STATUS = ['in process', 'in preperation', 'saving', 'in transfer', 'in backup', 'restoring', 'in build']


# Deployment, stage and step which run now: set by IBM_i_commands._run_action. A thread of a parallel step gets a copy of the context.
_running_step: ContextVar[tuple[int|None, str|None, str|None]] = ContextVar('object_events_running_step', default=(None, None, None))



class Object_Event_Exception(ValueError):
    pass



@contextlib.contextmanager
def running_step(meta_file_id: int|None, stage: str|None, step: str|None):
    """Events of this deployment recorded meanwhile get this stage and step (events of other deployments don't)"""

    token = _running_step.set((meta_file_id, stage, step))
    try:
        yield
    finally:
        _running_step.reset(token)



def add(meta_file: 'mf.Meta_File', obj: 'do.Deploy_Object|None', event: str, stage: 's.Stage|str|None'=None, level: str='info',
        message: str|None=None, details: dict|None=None) -> None:
    """
    An event of a script, written at once (not with the next save of the deployment).

    Args:
        obj: The object of the deployment, None: an event of the whole deployment (e.g. a check of the disk space)
        event: Name, lower case letters, digits and `_` (e.g. `check_failed`), at most 40 characters
        stage: The stage (or its name), None: the stage which runs now, if it's one of this deployment
        level: info, warning or error
        message: Shown in the timeline, at most 2,000 characters (longer ones are cut)
        details: Any JSON, at most 16 KB. Don't put passwords or other secrets into it.

    Raises:
        Object_Event_Exception: Invalid name, level or details, or an object without id (not saved yet)
    """

    if not isinstance(event, str) or not EVENT_NAME.fullmatch(event):
        raise Object_Event_Exception(f"Invalid event name '{event}': lower case letters, digits and '_', at most 40 characters, starting with a letter")

    if level not in LEVELS:
        raise Object_Event_Exception(f"Invalid level '{level}': {', '.join(LEVELS)}")

    if obj is not None and obj.id is None:
        raise Object_Event_Exception(f"Object {obj.prod_lib}/{obj.name} has no id: add it to the deployment first (meta_file.add_deploy_object)")

    if details is not None:
        try:
            text = json.dumps(details)
        except (TypeError, ValueError) as e:
            raise Object_Event_Exception(f"The details are no JSON: {e}") from None
        if len(text) > MAX_DETAILS:
            raise Object_Event_Exception(f"The details are too large (at most {MAX_DETAILS // 1024} KB)")

    stage_name = stage.name if stage is not None and not isinstance(stage, str) else stage
    row = _row(meta_file.id, obj, event, level=level, message=message, details=details, stage=stage_name)

    from modules.db import app_sqlite

    with app_sqlite.get_db_connection() as conn:
        _insert(conn.cursor(), [row])
        conn.commit()



def add_deployment_event(cursor: sqlite3.Cursor|None, meta_file_id: int, event: str, stage: str|None=None, level: str='info',
                         message: str|None=None, details: dict|None=None) -> None:
    """An event of i-Releaser for the whole deployment (e.g. an approval). With cursor: in the transaction of the caller."""

    row = _row(meta_file_id, None, event, level=level, message=message, details=details, stage=stage)

    if cursor is not None:
        _insert(cursor, [row])
        return

    from modules.db import app_sqlite

    with app_sqlite.get_db_connection() as conn:
        _insert(conn.cursor(), [row])
        conn.commit()



def record_added(cursor: sqlite3.Cursor, obj: 'do.Deploy_Object') -> None:
    """A new object of a deployment (deploy_object_data), in the transaction of the insert"""
    _insert(cursor, [_row(obj.meta_file_id, obj, ADDED, new_value=obj.deploy_status.value)])



def record_changes(cursor: sqlite3.Cursor, obj: 'do.Deploy_Object', old: dict|None, new: dict) -> None:
    """
    The changes of an object since it was read or saved (deploy_object_data), in the transaction of the update.
    `old` and `new` are the values of its row. Without `old` (the snapshot is gone after a failed save) nothing is recorded:
    the change isn't known.
    """

    if old is None or obj.id is None:
        return

    rows = []

    if old.get('deploy_status') != new['deploy_status']:
        rows.append(_row(obj.meta_file_id, obj, STATUS_CHANGED, level='error' if new['deploy_status'] == 'failed' else 'info',
                         old_value=old.get('deploy_status'), new_value=new['deploy_status']))

    if 'ready' in old and bool(old['ready']) != bool(new['ready']):
        rows.append(_row(obj.meta_file_id, obj, READY_CHANGED, old_value=_bool(old['ready']), new_value=_bool(new['ready'])))

    if 'level' in old and old['level'] != new['level']:
        rows.append(_row(obj.meta_file_id, obj, LEVEL_CHANGED, old_value=_text(old['level']), new_value=_text(new['level'])))

    if 'properties' in old and old['properties'] != new['properties']:
        before, after = _json(old['properties']), _json(new['properties'])
        changed = sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))
        # Names only: values can be long
        if changed:
            rows.append(_row(obj.meta_file_id, obj, PROPERTIES_CHANGED, message=', '.join(changed), details={'changed': changed}))

    _insert(cursor, rows)



def _row(meta_file_id: int, obj: 'do.Deploy_Object|None', event: str, level: str='info', old_value: str|None=None, new_value: str|None=None,
         message: str|None=None, details: dict|None=None, stage: str|None=None) -> dict:

    from modules import current_user

    running_id, running_stage, running_step = _running_step.get()

    if running_id != meta_file_id:
        running_stage = running_step = None

    if message is not None:
        message = str(message)
        if len(message) > MAX_MESSAGE:
            message = message[:MAX_MESSAGE - 1] + '…'

    return {
        'time': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'),
        'meta_file_id': meta_file_id,
        'deploy_object_id': obj.id if obj is not None else None,
        'prod_lib': obj.prod_lib if obj is not None else None,
        'name': obj.name if obj is not None else None,
        'type': obj.type if obj is not None else None,
        'attribute': obj.attribute if obj is not None else None,
        'stage': stage if stage is not None else running_stage,
        'step': running_step,
        'event': event,
        'level': level,
        'old_value': old_value,
        'new_value': new_value,
        'user': current_user.get_user(),
        'message': message,
        'details': json.dumps(details) if details is not None else None,
    }



def _insert(cursor: sqlite3.Cursor, rows: list[dict]) -> None:
    """An event which can't be written is logged: it doesn't stop the change of the object"""

    if not rows:
        return

    try:
        cursor.executemany('''
            INSERT INTO object_events (time, meta_file_id, deploy_object_id, prod_lib, name, type, attribute, stage, step, event, level,
                                       old_value, new_value, user, message, details)
            VALUES (:time, :meta_file_id, :deploy_object_id, :prod_lib, :name, :type, :attribute, :stage, :step, :event, :level,
                    :old_value, :new_value, :user, :message, :details)''', rows)

    except sqlite3.Error as e:
        logging.error(f"Events of objects not written ({', '.join(sorted({row['event'] for row in rows}))}): {e}")



def _bool(value) -> str:
    return 'true' if value else 'false'


def _text(value) -> str|None:
    return None if value is None else str(value)


def _json(value) -> dict:
    try:
        result = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}
