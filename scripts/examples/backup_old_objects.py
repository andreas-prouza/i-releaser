from __future__ import annotations
import os

from etc import constants
from modules import meta_file as mf, stages as s
from modules import deploy_action as da
from modules import ibm_i_commands
from modules.db_deployment import objects as db_objects

from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status


def backup_objects_on_target(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
     Save production objects bevore deployment
    """
    
    object_type_map = {
        'sqlfunc.obj': 'SRVPGM'
    }

    actions = stage_obj.actions
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    clear_files = stage_obj.clear_files

    last_action = action
    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_BACKUP)
    deployment_dir = ibm_i_commands.IBM_i_commands.get_deployment_dir(stage_obj, meta_file.meta_dir)

    for lib in meta_file.deploy_objects.get_lib_list_from_prod():

        includes = ''
        for obj in meta_file.deploy_objects.get_obj_list_by_prod_lib(lib):
            # Large tables of the DB deployment are kept in the backup library by the cut-over, instead of saving them
            if db_objects.is_db_deployment_object(meta_file, obj):
                continue
            obj_name = obj.name  # QSYS commands reach `cl` unchanged: no escaping (docs/scripts.md)
            obj_type = object_type_map.get(f"{obj.attribute}.{obj.type}", obj.type)
            if obj_type == 'obj':
                obj_type = obj.attribute
            includes += f" (*INCLUDE {obj_name} *{obj_type})"

        if includes == '':
            continue

        sub_action = da.Deploy_Action(
            cmd=f"SAVLIB LIB({lib}) DEV(*SAVF) SAVF({meta_file.backup_deploy_lib}/{lib}) CLEAR(*ALL) SELECT({includes}) DTACPR(*HIGH)", 
            environment=da.Command_Type.QSYS, 
            processing_step=action.processing_step, 
            stage=stage_obj.name,
            check_error=action.check_error
        )

        last_action = action.sub_actions.add_action(sub_action)
        cmd.execute_action(stage=stage_obj, action=last_action)

        # Copy save file to IFS. Not `{lib}.file`: that's the save file with the new objects (save_objects.py),
        # if they are built in a library with the name of the production library.
        savf_ifs_qsys = (
            f"/qsys.lib/{meta_file.backup_deploy_lib}.lib/{lib}.file"
        )
        savf_ifs_target = f"{deployment_dir}/backup-{lib}.file"

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CPYTOSTMF FROMMBR('{savf_ifs_qsys}') TOSTMF('{savf_ifs_target}') STMFOPT(*REPLACE)",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error,
            run_in_new_job=True
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)


    meta_file.deploy_objects.set_objects_status(Obj_Status.BACKUPED)
    meta_file.save()
