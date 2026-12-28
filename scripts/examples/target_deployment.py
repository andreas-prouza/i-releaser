import os

from etc import constants
from modules import meta_file as mf, stages as s
from modules import deploy_action as da
from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status
from modules import ibm_i_commands
from modules.db_deployment import objects as db_objects


class Restore_Exception(Exception):
    pass



def restore_objects_on_target(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
     RSTLIB SAVLIB(MYLIB) DEV(*SAVF) SAVF(QGPL/MYSAVF) RSTLIB(RSTLIB)
            SELECT((*INCLUDE TEST *PGM) (*INCLUDE TEST *FILE)) 

     Expects the save files of `save_objects.py` in the directory of the deployment:
     on the target system the copy of `transfer.py` in `remote_dir`, if the stage has `execute_remote`.

     Raises:
         Restore_Exception: A physical file already exists in the library it would be restored into. Nothing has been restored.
    """

    # As in save_objects.py
    object_type_map = {
        'sqlfunc.obj': 'SRVPGM'
    }

    actions = stage_obj.actions

    clear_files = stage_obj.clear_files
    deployment_dir = ibm_i_commands.IBM_i_commands.get_deployment_dir(stage_obj, meta_file.meta_dir)
    last_added_action = action
    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    check_physical_files(meta_file, stage_obj, action)

    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_RESTORE)

    for lib in meta_file.deploy_objects.get_lib_list_with_prod_lib(ready=True, objects_only=True):

      # One save file per build library, its objects can go into more than one production library
      includes = {}

      for obj in meta_file.deploy_objects:

        if obj.lib != lib['lib'] or not obj.ready or obj.source_only:
          continue

        # Replaced by the cut-over. Raises an error if the cut-over hasn't been done yet.
        if db_objects.check_deploy_object(meta_file, obj):
          continue

        obj_type = object_type_map.get(f"{obj.attribute}.{obj.type}", obj.type)
        if obj_type == 'obj':
          obj_type = obj.attribute
        includes.setdefault(obj.prod_lib, []).append(f"(*INCLUDE {obj.name} *{obj_type})")

      # Without objects to restore, save_objects.py has written no save file
      if not includes:
        continue

      last_added_action = action.sub_actions.add_action(da.Deploy_Action(
        cmd=f"CRTSAVF {meta_file.remote_deploy_lib}/{lib['lib']}",
        environment=da.Command_Type.QSYS,
        processing_step=action.processing_step,
        stage=stage_obj.name,
        check_error=False
      ))
      cmd.execute_action(stage=stage_obj, action=last_added_action)

      last_added_action = action.sub_actions.add_action(da.Deploy_Action(
        cmd=f"CLRSAVF {meta_file.remote_deploy_lib}/{lib['lib']}",
        environment=da.Command_Type.QSYS,
        processing_step=action.processing_step,
        stage=stage_obj.name,
        check_error=action.check_error
      ))
      cmd.execute_action(stage=stage_obj, action=last_added_action)

      # Copy savf from IFS to QSYS file system
      savf = f"{meta_file.remote_deploy_lib}/{lib['lib']}"
      savf_ifs_qsys = f"/qsys.lib/{meta_file.remote_deploy_lib}.lib/{lib['lib']}.file"
      savf_ifs = f"{deployment_dir}/{lib['lib']}.file"

      last_added_action = action.sub_actions.add_action(da.Deploy_Action(
        cmd=f"CPYFRMSTMF FROMSTMF('{savf_ifs}') TOMBR('{savf_ifs_qsys}') MBROPT(*REPLACE)", 
        environment=da.Command_Type.QSYS, 
        processing_step=action.processing_step, 
        stage=stage_obj.name, 
        run_in_new_job=True,
        check_error=action.check_error
      ))
      cmd.execute_action(stage=stage_obj, action=last_added_action)

      # Restore all objects
      for prod_lib, select in includes.items():

        last_added_action = action.sub_actions.add_action(da.Deploy_Action(
          cmd=f"RSTLIB SAVLIB({lib['lib']}) DEV(*SAVF) SAVF({savf}) SELECT({' '.join(select)}) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB({get_target_lib(stage_obj, prod_lib)})",
          environment=da.Command_Type.QSYS,
          processing_step=action.processing_step,
          stage=stage_obj.name,
          run_in_new_job=True,
          check_error=action.check_error
        ))
        cmd.execute_action(stage=stage_obj, action=last_added_action)

    meta_file.deploy_objects.set_objects_status(Obj_Status.RESTORED)
    meta_file.save()



def get_target_lib(stage_obj: s.Stage, prod_lib: str) -> str:
    """The production library or its replacement in this stage (`lib_mapping`)"""

    if stage_obj.lib_replacement_necessary:
        return stage_obj.lib_mapping.get(prod_lib, prod_lib)

    return prod_lib



def check_physical_files(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    RSTLIB replaces a physical file together with its data: the rows of the target would be lost.
    So only new files are restored. All files are checked before the first object is restored.
    """

    existing = []

    for obj in meta_file.deploy_objects:

        if not obj.ready or obj.source_only or obj.attribute not in constants.C_PHYSICAL_FILE_ATTRIBUTES:
            continue

        # Replaced by the cut-over, which keeps the data. Raises an error if the cut-over hasn't been done yet.
        if db_objects.check_deploy_object(meta_file, obj):
            continue

        file = f"{get_target_lib(stage_obj, obj.prod_lib)}/{obj.name}"
        if ibm_i_commands.IBM_i_commands(meta_file).object_exists(stage_obj, action, file):
            existing.append(file)

    if existing:
        raise Restore_Exception(f"Nothing has been restored, because these physical files already exist and would lose their data: {', '.join(existing)}. "
                                "Deploy them with the DB deployment (docs/db-deployment.md).")

