from __future__ import annotations
import os, logging

from etc import constants
from modules import meta_file as mf, stages as s
from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status
from modules.db_deployment import objects as db_objects
from modules import deploy_action as da
from modules import ibm_i_commands


OBJECT_TYPE_MAP = {
    'sqlfunc.obj': 'SRVPGM'
}



class Save_Exception(Exception):
    pass



def init_save(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """Create library & save files to transfer new objects

    Args:
        meta_file (mf.Meta_File): Meta file object
        stage_obj (s.Stage): Run for this stage
    """

    actions = stage_obj.actions
    cmd = ibm_i_commands.IBM_i_commands(meta_file)
    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_SAVE)

    last_added_action = action.sub_actions.add_action(da.Deploy_Action(
        cmd=f"CRTLIB {meta_file.main_deploy_lib}",
        environment=da.Command_Type.QSYS,
        processing_step=action.processing_step,
        stage=stage_obj.name,
        check_error=False
    ))
    cmd.execute_action(stage=stage_obj, action=last_added_action)

    # Create save files for each lib to deploy
    for lib in meta_file.deploy_objects.get_lib_list_with_prod_lib(ready=True):

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CRTSAVF {meta_file.main_deploy_lib}/{lib['lib']}",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=False
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CLRSAVF {meta_file.main_deploy_lib}/{lib['lib']}",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)





def save_objects_to_savf(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    SAVLIB LIB(MYLIB) DEV(*SAVF) SAVF(QGPL/MYSAVF)
           SELECT(
                  (*INCLUDE TEST *PGM)
                  (*INCLUDE TEST *FILE)
                 )
    """

    actions = stage_obj.actions
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    deployment_dir = meta_file.meta_dir
    logging.debug(f"Deployment dir: {deployment_dir}")
    last_added_action = action

    objects = get_objects_to_save(meta_file)
    check_objects_exist(meta_file, stage_obj, action, objects)

    for lib, lib_objects in objects.items():

        includes = ""
        for obj, obj_type in lib_objects:
            includes += f" (*INCLUDE {obj.name} *{obj_type})"  # QSYS commands reach `cl` unchanged: no escaping (docs/scripts.md)
            clear_build_file(meta_file, stage_obj, action, obj)

        savf = f"{meta_file.main_deploy_lib}/{lib}"
        savf_ifs_qsys = (
            f"/qsys.lib/{meta_file.main_deploy_lib}.lib/{lib}.file"
        )
        savf_ifs_target = f"{deployment_dir}/{lib}.file"

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"SAVLIB LIB({lib}) DEV(*SAVF) SAVF({savf}) CLEAR(*ALL) SELECT({includes}) DTACPR(*HIGH)",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CPYTOSTMF FROMMBR('{savf_ifs_qsys}') TOSTMF('{savf_ifs_target}') STMFOPT(*REPLACE)",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error,
            run_in_new_job=True
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

    logging.debug(f"Number of actions generated: {len(action.sub_actions)}")

    meta_file.deploy_objects.set_objects_status(Obj_Status.SAVED)



def get_objects_to_save(meta_file: mf.Meta_File, db_deployment: bool=False) -> dict:
    """
    The objects of each build library with their type: {lib: [(object, type)]}
    A build library has one save file, for all production libraries its objects go into. Each object is in it once.

    Args:
        db_deployment: Also the tables which are replaced by the cut-over of the DB deployment
    """

    objects = {}

    for obj in meta_file.deploy_objects:

        if not obj.ready:
            continue

        if obj.source_only:
            logging.info(f"Only source {obj.source} detected, skip adding build commands")
            continue

        if not db_deployment and db_objects.is_db_deployment_object(meta_file, obj):
            continue

        obj_type = OBJECT_TYPE_MAP.get(f"{obj.attribute}.{obj.type}", obj.type)
        if obj_type == 'obj':
            obj_type = obj.attribute

        lib_objects = objects.setdefault(obj.lib, [])
        if (obj.name, obj_type) not in [(o.name, t) for o, t in lib_objects]:
            lib_objects.append((obj, obj_type))

    return objects



def check_objects_exist(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action, objects: dict) -> None:
    """SAVLIB and RSTLIB don't report an object which doesn't exist, so it would be missing in production without an error"""

    names = [(f"{lib}/{obj.name}", f"*{obj_type}") for lib, lib_objects in objects.items() for obj, obj_type in lib_objects]
    missing = ibm_i_commands.IBM_i_commands(meta_file).get_missing_objects(stage_obj, action, names)

    if missing:
        raise Save_Exception(f"Nothing has been saved, because these objects don't exist: {', '.join(f'{name} ({obj_type})' for name, obj_type in missing)}. "
                             "Build them, or exclude them from the deployment.")



def clear_build_file(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action, obj) -> None:
    """
    `clear_files` of the stage: removes the rows of a physical file from the build library, so no test data is deployed.
    Never in a library which is also a production library of the deployment: it could be the production file.
    """

    if stage_obj.clear_files is not True or obj.attribute not in constants.C_PHYSICAL_FILE_ATTRIBUTES:
        return

    if obj.lib in meta_file.deploy_objects.get_lib_list_from_prod():
        print(f"WARNING: {obj.lib}/{obj.name} is NOT cleared and saved with its rows: {obj.lib} is also a production library")
        return

    sub_step = action.sub_actions.add_action(da.Deploy_Action(
        cmd=f"CLRPFM {obj.lib}/{obj.name}",
        environment=da.Command_Type.QSYS,
        processing_step=action.processing_step,
        stage=stage_obj.name,
        check_error=action.check_error
    ))
    ibm_i_commands.IBM_i_commands(meta_file).execute_action(stage=stage_obj, action=sub_step)



def save_sources_to_savf(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    SAVLIB LIB(MYLIB) DEV(*SAVF) SAVF(QGPL/MYSAVF)
           SELECT(
                  (*INCLUDE TEST *PGM)
                  (*INCLUDE TEST *FILE)
                 )
    """
    
    actions = stage_obj.actions
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    deployment_dir = meta_file.meta_dir
    logging.debug(f"Deployment dir: {deployment_dir}")
    last_added_action = action

    objects = get_objects_to_save(meta_file, db_deployment=True)
    check_objects_exist(meta_file, stage_obj, action, objects)

    for lib, lib_objects in objects.items():

        includes = ""
        for obj, obj_type in lib_objects:
            includes += f" (*INCLUDE {obj.name} *{obj_type})"  # QSYS commands reach `cl` unchanged: no escaping (docs/scripts.md)
            clear_build_file(meta_file, stage_obj, action, obj)

        savf = f"{meta_file.main_deploy_lib}/{lib}"
        savf_ifs_qsys = (
            f"/qsys.lib/{meta_file.main_deploy_lib}.lib/{lib}.file"
        )
        savf_ifs_target = f"{deployment_dir}/{lib}.file"

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"SAVLIB LIB({lib}) DEV(*SAVF) SAVF({savf}) CLEAR(*ALL) SELECT({includes}) DTACPR(*HIGH)",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CPYTOSTMF FROMMBR('{savf_ifs_qsys}') TOSTMF('{savf_ifs_target}') STMFOPT(*REPLACE)",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error,
            run_in_new_job=True
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

    logging.debug(f"Number of actions generated: {len(action.sub_actions)}")

    meta_file.deploy_objects.set_objects_status(Obj_Status.SAVED)

