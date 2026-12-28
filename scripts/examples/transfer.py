import os, logging

from etc import constants
from modules import meta_file as mf, stages as s
from modules import deploy_action as da
from modules import ibm_i_commands
from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status


def transfer_to_target(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """Copies the directory of the deployment (with the save files of `save_objects.py`) into `remote_dir` of the target system.
    `remote_dir` has to exist there.

    Args:
        stage (str): _description_
    Example:
        scp -rp /i-releaser/meta/erp/2026-12-27/42 target_server:/home/deploy/erp    -> /home/deploy/erp/42
    """

    actions = stage_obj.actions
    deployment_dir = meta_file.meta_dir
    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_TRANSVER)

    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    run_action = action.sub_actions.add_action(da.Deploy_Action(
        # BatchMode: fail instead of waiting for a password
        cmd=f"scp -o BatchMode=yes -rp {deployment_dir} {stage_obj.host}:{stage_obj.remote_dir}",
        environment=da.Command_Type.PASE,
        processing_step=action.processing_step,
        check_error=action.check_error, run_in_new_job=action.run_in_new_job,
        stage=stage_obj.name
    ))

    cmd.execute_action(stage=stage_obj, action=run_action)

    meta_file.deploy_objects.set_objects_status(Obj_Status.TRANSVERRED)
