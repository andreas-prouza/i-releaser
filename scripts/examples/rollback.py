"""
Rollback of a deployment: restores the objects which the step `backup-old-objects` (backup_old_objects.py) saved
before the original deployment replaced them.

Workflow: etc/examples/workflows/rollback_deployment.json, started by the button of docs/examples/rollback/.
Custom data of the rollback deployment: `project` and `version` of the original deployment.

What it expects:
  * The original deployment ran `backup-old-objects`: its backup library (`b` + id, e.g. B000000123) with one save file
    per production library is still on the target system.
  * The stage with `rollback-restore` runs on the same system as the backup of the original (`host`, `execute_remote`).

What it doesn't do:
  * Objects which were new in the original deployment aren't in the backup: they stay.
  * Tables of the DB deployment (docs/db-deployment.md) aren't in the backup either: the cut-over has moved the old
    table into the backup library. They are left out with a warning.
"""
from __future__ import annotations
import logging

from modules import action_type, deploy_version, ibm_i_commands, meta_file as mf, object_events, stages as s
from modules import deploy_action as da
from modules import deploy_object as do
from modules.db import processing_user_data
from modules.db_deployment import objects as db_objects
from modules.meta_file_status import Meta_file_status
from modules.object_status import Status as Obj_Status


# Status of an object which the original deployment has deployed
DEPLOYED = [Obj_Status.RESTORED, Obj_Status.FINISHED]

# As in backup_old_objects.py
OBJECT_TYPE_MAP = {
    'sqlfunc.obj': 'SRVPGM'
}



class Rollback_Exception(Exception):
    pass



def get_objects_from_origin(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    Adds the deployed objects of the original deployment to this deployment, as new objects of its own.
    The objects of the original are not changed. Running it again adds nothing twice.
    """

    mf_orig = get_origin(meta_file)

    # The timeline of an object of the original shows the events of the rollback (docs/features/object-events.md)
    meta_file.set_rollback_of(mf_orig)

    existing = {_key(obj) for obj in meta_file.deploy_objects}
    added = 0

    for obj in mf_orig.deploy_objects:

        if obj.deploy_status not in DEPLOYED or obj.source_only:
            continue

        if db_objects.is_db_deployment_object(mf_orig, obj):
            print(f"WARNING: {obj.prod_lib}/{obj.name} was replaced by the DB deployment and is NOT rolled back. "
                  f"The old table is in {mf_orig.backup_deploy_lib}, see docs/db-deployment.md")
            continue

        if _key(obj) in existing:
            continue

        # Without id: add_deploy_object creates a new row of this deployment
        meta_file.add_deploy_object(do.Deploy_Object(
            level=obj.level,
            prod_lib=obj.prod_lib,
            lib=obj.lib,
            name=obj.name,
            type=obj.type,
            attribute=obj.attribute,
            source=obj.source,
            source_only=obj.source_only,
            properties=dict(obj.properties or {}),
        ))
        existing.add(_key(obj))
        added += 1

    if len(meta_file.deploy_objects) == 0:
        raise Rollback_Exception(f"Deployment {mf_orig.project} {mf_orig.deploy_version} has no deployed objects to roll back")

    print(f"{added} objects of deployment {mf_orig.project} {mf_orig.deploy_version} added")

    _log_in_original(meta_file, mf_orig, stage_obj, 'rollback_started', 'Rollback started')



def restore_objects(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    Restores each production library from the backup save file of the original deployment:

        RSTLIB SAVLIB(PRODLIB) DEV(*SAVF) SAVF(B000000123/PRODLIB) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB(PRODLIB)
               OMITOBJ((PRODLIB/ORDERS *FILE))

    Objects which aren't ready in this deployment are left out (OMITOBJ).
    """

    mf_orig = get_origin(meta_file)
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_RESTORE)
    meta_file.save()

    try:
        _restore_libraries(meta_file, mf_orig, stage_obj, action, cmd)
    except Exception:
        _log_in_original(meta_file, mf_orig, stage_obj, 'rollback_failed', 'Rollback failed', level='error')
        raise

    _log_in_original(meta_file, mf_orig, stage_obj, 'rollback_finished', 'Rollback finished')



def _restore_libraries(meta_file: mf.Meta_File, mf_orig: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action, cmd: ibm_i_commands.IBM_i_commands) -> None:

    for prod_lib in meta_file.deploy_objects.get_lib_list_from_prod(ready=True):

        restore_to_lib = prod_lib
        if stage_obj.lib_replacement_necessary:
            restore_to_lib = stage_obj.lib_mapping.get(prod_lib, restore_to_lib)

        # QSYS commands reach `cl` unchanged: names aren't escaped (docs/scripts.md)
        omit = ' '.join(f"({prod_lib}/{obj.name} *{_qsys_type(obj)})" for obj in meta_file.deploy_objects.get_obj_list_by_prod_lib(prod_lib, ready=False))

        sub_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"RSTLIB SAVLIB({prod_lib}) DEV(*SAVF) SAVF({mf_orig.backup_deploy_lib}/{prod_lib}) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB({restore_to_lib})"
                + (f" OMITOBJ({omit})" if omit else ''),
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            run_in_new_job=True,
            check_error=action.check_error
        ))
        cmd.execute_action(stage=stage_obj, action=sub_action)

        for obj in meta_file.deploy_objects.get_obj_list_by_prod_lib(prod_lib, ready=True):
            obj.deploy_status = Obj_Status.RESTORED
        meta_file.save()



def get_origin(meta_file: mf.Meta_File) -> mf.Meta_File:
    """
    The deployment of `project` and `version` in the custom data

    Raises:
        Rollback_Exception: Missing values, the original is this deployment, a rollback itself, or is running
    """

    custom_data = meta_file.custom_data or {}
    project = custom_data.get('project')
    version = custom_data.get('version')

    if not project or version in (None, ''):
        raise Rollback_Exception(f"Project ({project}) or version ({version}) of the deployment to roll back is missing in the custom data")

    try:
        version = int(version)
    except (TypeError, ValueError):
        raise Rollback_Exception(f"Version '{version}' of the deployment to roll back is not a number") from None

    mf_orig: mf.Meta_File = deploy_version.Deploy_Version.get_deployment(str(project), version)

    if mf_orig.id == meta_file.id:
        raise Rollback_Exception("A deployment can't roll back itself")

    if mf_orig.workflow.name == meta_file.workflow.name:
        raise Rollback_Exception(f"Deployment {mf_orig.project} {mf_orig.deploy_version} is a rollback itself: it has no backup")

    if mf_orig.status == Meta_file_status.IN_PROCESS:
        raise Rollback_Exception(f"Deployment {mf_orig.project} {mf_orig.deploy_version} is running")

    logging.debug(f"Rollback of deployment {mf_orig.id} ({mf_orig.project} {mf_orig.deploy_version}), backup library {mf_orig.backup_deploy_lib}")

    return mf_orig



def _log_in_original(meta_file: mf.Meta_File, mf_orig: mf.Meta_File, stage_obj: s.Stage, event: str, text: str, level: str='info') -> None:
    """History and event of the original deployment"""

    message = f"{text} by deployment {meta_file.project} {meta_file.deploy_version} (stage {stage_obj.name})"

    processing_user_data.create_action_log(action=action_type.Action_type.CUSTOM_ACTION, meta_file=mf_orig, details=message)
    object_events.add(mf_orig, None, event, level=level, message=message,
                      details={'rollback_id': meta_file.id, 'project': meta_file.project, 'version': meta_file.deploy_version, 'stage': stage_obj.name})



def _key(obj: do.Deploy_Object) -> tuple:
    return (obj.prod_lib, obj.name, obj.type, obj.attribute)



def _qsys_type(obj: do.Deploy_Object) -> str:
    obj_type = OBJECT_TYPE_MAP.get(f"{obj.attribute}.{obj.type}", obj.type)
    return obj.attribute if obj_type == 'obj' else obj_type
