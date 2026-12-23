from __future__ import annotations
import os, logging

from etc import constants
from modules import meta_file as mf, stages as s
from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status
from modules.db_deployment import objects as db_objects
from modules import deploy_action as da
from modules import ibm_i_commands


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

    object_type_map = {
        'sqlfunc.obj': 'SRVPGM'
    }
    
    actions = stage_obj.actions
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    clear_files = stage_obj.clear_files
    deployment_dir = meta_file.meta_dir
    logging.debug(f"Deployment dir: {deployment_dir}")
    last_added_action = action

    for lib in meta_file.deploy_objects.get_lib_list_with_prod_lib(ready=True):
        includes = ""
        for obj in meta_file.deploy_objects.get_obj_list_by_prod_lib(lib["prod_lib"], ready=True):

            if obj.source_only:
                logging.info(f"Only source {obj.source} detected, skip adding build commands")
                continue

            # They are replaced by the cut-over of the DB deployment
            if db_objects.is_db_deployment_object(meta_file, obj):
                continue

            obj_name = obj.name  # QSYS commands reach `cl` unchanged: no escaping (docs/scripts.md)
            obj_type = object_type_map.get(f"{obj.attribute}.{obj.type}", obj.type)
            if obj_type == 'obj':
                obj_type = obj.attribute

            includes += f" (*INCLUDE {obj_name} *{obj_type})"

            if (
                clear_files is True
                and obj.attribute in constants.C_PHYSICAL_FILE_ATTRIBUTES
            ):
                last_added_action = action.sub_actions.add_action(da.Deploy_Action(
                    cmd=f"CLRPFM {obj.lib}/{obj_name}",
                    environment=da.Command_Type.QSYS,
                    processing_step=action.processing_step,
                    stage=stage_obj.name,
                    check_error=action.check_error
                ))
                cmd.execute_action(stage=stage_obj, action=last_added_action)

        savf = f"{meta_file.main_deploy_lib}/{lib['lib']}"
        savf_ifs_qsys = (
            f"/qsys.lib/{meta_file.main_deploy_lib}.lib/{lib['lib']}.file"
        )
        savf_ifs_target = f"{deployment_dir}/{lib['lib']}.file"

        if includes == "":
            continue

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"SAVLIB LIB({lib['lib']}) DEV(*SAVF) SAVF({savf}) CLEAR(*ALL) SELECT({includes}) DTACPR(*HIGH)",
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

    clear_files = stage_obj.clear_files
    deployment_dir = meta_file.meta_dir
    logging.debug(f"Deployment dir: {deployment_dir}")
    last_added_action = action

    for lib in meta_file.deploy_objects.get_lib_list_with_prod_lib(ready=True, objects_only=True):
        includes = ""
        for obj in meta_file.deploy_objects.get_obj_list_by_prod_lib(lib["prod_lib"], ready=True, objects_only=True):

            if obj.source_only:
                logging.info(f"Only source {obj.source} detected, skip adding build commands")
                continue

            obj_name = obj.name  # QSYS commands reach `cl` unchanged: no escaping (docs/scripts.md)
            includes += f" (*INCLUDE {obj_name} *{obj.type})"

            if (
                clear_files is True
                and obj.attribute in constants.C_PHYSICAL_FILE_ATTRIBUTES
            ):
                last_added_action = action.sub_actions.add_action(da.Deploy_Action(
                    cmd=f"CLRPFM {obj.lib}/{obj_name}",
                    environment=da.Command_Type.QSYS,
                    processing_step=action.processing_step,
                    stage=stage_obj.name,
                    check_error=action.check_error
                ))
                cmd.execute_action(stage=stage_obj, action=last_added_action)

        savf = f"{meta_file.main_deploy_lib}/{lib['lib']}"
        savf_ifs_qsys = (
            f"/qsys.lib/{meta_file.main_deploy_lib}.lib/{lib['lib']}.file"
        )
        savf_ifs_target = f"{deployment_dir}/{lib['lib']}.file"

        if includes == "":
            continue

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"SAVLIB LIB({lib['lib']}) DEV(*SAVF) SAVF({savf}) CLEAR(*ALL) SELECT({includes}) DTACPR(*HIGH)",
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

