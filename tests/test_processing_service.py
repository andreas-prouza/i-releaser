import unittest, sys, os, logging, signal, subprocess, threading, time
from unittest.mock import patch

# The repository root, so `etc` and `modules` are found
sys.path.insert(0, os.path.realpath(f"{os.path.dirname(__file__)}/.."))

from etc import constants
import db_tools
# Before meta_file (circular import)
from modules import current_user, errors, meta_file, workflow, processing_job, processing_service, stage_status
from modules.db import app_sqlite, meta_file_data, processing_job_data, processing_user_data
from modules.job_status import Status as Job_Status
from modules.meta_file_status import Meta_file_status
import permission_tools



WORKFLOW = {
    'name': 'service_wf',
    'default_project': 'service',
    'step_action': [
        {'processing_step': 'ok', 'environment': 'PASE', 'execute': 'echo ok', 'check_error': True},
        {'processing_step': 'broken', 'environment': 'PASE', 'execute': 'echo broken >&2; exit 1', 'check_error': True},
    ],
    'stages': [
        {'name': 'START', 'processing_steps': ['ok'], 'next_stages': ['BROKEN']},
        {'name': 'BROKEN', 'processing_steps': ['broken'], 'next_stages': ['END']},
        {'name': 'END', 'processing_steps': ['ok']},
    ],
}

IMMEDIATE_WORKFLOW = {
    'name': 'immediate_wf',
    'default_project': 'immediate',
    'step_action': [
        {'processing_step': 'ok', 'environment': 'PASE', 'execute': 'echo ok', 'check_error': True},
    ],
    'stages': [
        {'name': 'START', 'processing_steps': ['ok'], 'next_stages': ['NEXT']},
        {'name': 'NEXT', 'processing_steps': ['ok'], 'next_stages': ['END'], 'run_immediate': True},
        {'name': 'END', 'processing_steps': ['ok']},
    ],
}

SLOW_WORKFLOW = {
    'name': 'slow_wf',
    'default_project': 'slow',
    'step_action': [
        {'processing_step': 'slow', 'environment': 'PASE', 'execute': 'sleep 60', 'check_error': True},
    ],
    'stages': [
        {'name': 'START', 'processing_steps': ['slow'], 'next_stages': ['END']},
        {'name': 'END'},
    ],
}



class TestProcessingService(unittest.TestCase):


    def setUp(self):

        db_tools.use_temp_db(self)

        self.patches = [
            patch.object(constants, 'C_SERVICE_SOCKET', os.path.join(self.tmp_dir, 'processing-service.sock')),
            patch.object(constants, 'C_SERVICE_PID_FILE', os.path.join(self.tmp_dir, 'processing-service.pid')),
            patch.object(constants, 'C_SERVICE_LOCK_FILE', os.path.join(self.tmp_dir, 'processing-service.lock')),
            patch.object(constants, 'C_PROCESSING_MODE', 'service'),
            patch.object(workflow.Workflow, 'get_default_step_mapping', return_value=[]),
        ]
        for p in self.patches:
            p.start()

        current_user.set_user('ALICE')
        # A job checks the permission of its user when it starts (docs/bugfixes/scheduled-run-without-permission-check.md)
        self.permissions = permission_tools.use_permissions(self.tmp_dir, {'alice': ['read', 'run'], 'bob': ['read', 'run']})

        self.root_logger = logging.getLogger()
        self.root_level = self.root_logger.level
        self.root_logger.setLevel(logging.INFO)
        self.null_handler = logging.NullHandler()
        self.root_logger.addHandler(self.null_handler)

        self.service = None
        self.projects = 0


    def tearDown(self):

        if self.service is not None:
            for pid in self.service.children:
                self.kill_job_process(pid)
            self.service.stop()

        self.root_logger.removeHandler(self.null_handler)
        self.root_logger.setLevel(self.root_level)

        current_user.set_user(None)
        permission_tools.stop_permissions(self.permissions)

        for p in reversed(self.patches):
            p.stop()



    def create_meta_file(self, wf: dict=WORKFLOW) -> meta_file.Meta_File:

        # Deployments of the same project can't be run in parallel
        self.projects += 1
        wf = dict(wf, default_project=f"{wf['default_project']}{self.projects}")

        # The workflow is stored with the deployment
        with patch.object(workflow.Workflow, 'get_workflow_by_name', return_value=workflow.Workflow(dict=wf)):
            mf = meta_file_data.create_new_meta_file(workflow_name=wf['name'])
        mf.set_status(Meta_file_status.READY)
        return mf


    def get_stage(self, mf: meta_file.Meta_File, name: str='START'):
        return meta_file_data.get_meta_file_by_id(mf.id).get_stages_by_name(name)[0]


    def start_service(self) -> processing_service.Service:
        self.service = processing_service.Service()
        self.service.start()
        return self.service


    def kill_job_process(self, pid: int) -> None:
        # A job process is the leader of its own process group, which includes the commands of its steps
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


    def wait_for(self, condition, timeout: float=20) -> bool:

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.05)
        return False


    def get_dead_pid(self) -> int:
        p = subprocess.Popen(['true'])
        p.wait()
        return p.pid



    def test_run_job(self):

        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)

        self.assertEqual(job.status, Job_Status.QUEUED)
        self.assertEqual(job.user, 'ALICE')
        self.assertEqual([j.id for j in meta_file_data.get_meta_file_by_id(mf.id).processing_jobs], [job.id])

        # Another user is using the web app meanwhile
        current_user.set_user('BOB')

        self.assertEqual(processing_service.run_job(job.id), Job_Status.FINISHED)

        job = processing_job_data.get_job(job.id)
        self.assertEqual(job.status, Job_Status.FINISHED)
        self.assertEqual(job.pid, os.getpid())
        self.assertIsNone(job.error)
        self.assertIsNotNone(job.end_time)

        loaded = meta_file_data.get_meta_file_by_id(mf.id)
        self.assertEqual(loaded.get_stages_by_name('START')[0].status, stage_status.Status.FINISHED)
        self.assertEqual(loaded.status, Meta_file_status.READY)
        self.assertEqual(loaded.processing_jobs, [])

        runs = [u for u in processing_user_data.get_processing_user_by_meta_id(mf.id) if u['action'] == 'run_stage']
        self.assertEqual([u['user'] for u in runs], ['ALICE'])



    def test_run_job_failed(self):

        mf = self.create_meta_file()
        processing_service.run_job(mf.run_current_stage_as_job(self.get_stage(mf).id).id)

        mf = meta_file_data.get_meta_file_by_id(mf.id)
        job = mf.run_current_stage_as_job(self.get_stage(mf, 'BROKEN').id)

        self.assertEqual(processing_service.run_job(job.id), Job_Status.FAILED)

        job = processing_job_data.get_job(job.id)
        self.assertEqual(job.status, Job_Status.FAILED)
        self.assertIn('broken', job.error)

        loaded = meta_file_data.get_meta_file_by_id(mf.id)
        self.assertEqual(loaded.get_stages_by_name('BROKEN')[0].status, stage_status.Status.FAILED)
        self.assertEqual(loaded.status, Meta_file_status.FAILED)



    def test_run_job_with_immediate_stage(self):

        mf = self.create_meta_file(IMMEDIATE_WORKFLOW)
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)

        self.assertEqual(processing_service.run_job(job.id), Job_Status.FINISHED)

        # The following stage has been run by the same job
        self.assertEqual(self.get_stage(mf, 'NEXT').status, stage_status.Status.FINISHED)
        self.assertEqual(self.get_stage(mf, 'END').status, stage_status.Status.READY)
        self.assertEqual(len(processing_job_data.get_jobs()), 1)

        runs = [u for u in processing_user_data.get_processing_user_by_meta_id(mf.id) if u['action'] == 'run_stage']
        self.assertEqual([(u['stage'], u['user']) for u in runs], [('START', 'ALICE'), ('NEXT', 'ALICE')])



    def test_run_job_of_missing_meta_file(self):

        job = processing_job_data.create_job(meta_file_id=4711, stage_id=1)

        self.assertEqual(processing_service.run_job(job.id), Job_Status.FAILED)
        self.assertIn('4711', processing_job_data.get_job(job.id).error)
        self.assertRaises(errors.Not_Found_Error, processing_service.run_job, 4712)



    def test_stage_is_queued_only_once(self):

        mf = self.create_meta_file()
        start = self.get_stage(mf)
        job = mf.run_current_stage_as_job(start.id)

        with self.assertRaises(errors.Conflict_Error) as e:
            mf.run_current_stage_as_job(start.id)
        self.assertIn(f"job {job.id}", str(e.exception))

        # Like a deployment which is in process
        self.assertRaises(errors.Conflict_Error, mf.run_current_stage_as_job, self.get_stage(mf, 'BROKEN').id)

        mf.parallel_deployment_execution_allowed = True
        self.assertRaises(errors.Conflict_Error, mf.run_current_stage_as_job, start.id)
        mf.check_no_active_job(self.get_stage(mf, 'BROKEN').id)
        mf.parallel_deployment_execution_allowed = False

        self.assertTrue(processing_job_data.cancel_job(job.id))
        self.assertFalse(processing_job_data.cancel_job(job.id))
        self.assertEqual(processing_job_data.get_job(job.id).status, Job_Status.CANCELED)

        mf.run_current_stage_as_job(start.id)
        self.assertEqual(len(processing_job_data.get_active_jobs(mf.id)), 1)



    def test_job_is_claimed_only_once(self):

        first = self.create_meta_file()
        second = self.create_meta_file()
        canceled = self.create_meta_file()

        jobs = [mf.run_current_stage_as_job(self.get_stage(mf).id) for mf in [first, canceled, second]]
        self.assertEqual(processing_job_data.cancel_queued_jobs(canceled.id), 1)

        claimed = processing_job_data.claim_next_job()
        self.assertEqual(claimed.id, jobs[0].id)
        self.assertEqual(claimed.status, Job_Status.RUNNING)
        self.assertIsNotNone(claimed.start_time)
        self.assertIsNotNone(claimed.heartbeat)
        self.assertIsNone(claimed.pid)

        # A running job can't be removed from the queue
        self.assertFalse(processing_job_data.cancel_job(claimed.id))
        self.assertEqual(processing_job_data.cancel_queued_jobs(first.id), 0)

        self.assertEqual(processing_job_data.claim_next_job().id, jobs[2].id)
        self.assertIsNone(processing_job_data.claim_next_job())



    def test_recover_orphans(self):

        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)
        processing_job_data.claim_next_job()

        # Its process is going to be started
        self.assertEqual(processing_service.recover_orphans(), [])

        # Its process is running
        processing_job_data.set_job_pid(job.id, os.getpid())
        self.assertEqual(processing_service.recover_orphans(), [])

        # The stage was in process, when the job process died
        mf = meta_file_data.get_meta_file_by_id(mf.id)
        mf.get_stages_by_name('START')[0].set_status(stage_status.Status.IN_PROCESS)
        mf.set_status(Meta_file_status.IN_PROCESS)
        processing_job_data.set_job_pid(job.id, self.get_dead_pid())

        with patch.object(processing_service.hooks, 'emit') as emit:
            self.assertEqual([j.id for j in processing_service.recover_orphans()], [job.id])

        emit.assert_called_once()
        self.assertEqual(emit.call_args.args[0], processing_service.hooks.Event.STAGE_FAILED)

        job = processing_job_data.get_job(job.id)
        self.assertEqual(job.status, Job_Status.FAILED)
        self.assertIn("doesn't exist anymore", job.error)

        loaded = meta_file_data.get_meta_file_by_id(mf.id)
        self.assertEqual(loaded.get_stages_by_name('START')[0].status, stage_status.Status.FAILED)
        self.assertEqual(loaded.status, Meta_file_status.FAILED)

        # It can be run again
        loaded.set_status(Meta_file_status.READY)
        loaded.run_current_stage_as_job(loaded.get_stages_by_name('START')[0].id)



    def test_recover_job_without_sign_of_life(self):

        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)
        processing_job_data.claim_next_job()
        processing_job_data.set_job_pid(job.id, os.getpid())

        with patch.object(constants, 'C_SERVICE_HEARTBEAT_TIMEOUT', -1):
            self.assertEqual([j.id for j in processing_service.recover_orphans()], [job.id])

        self.assertIn('No sign of life', processing_job_data.get_job(job.id).error)



    def test_heartbeat(self):

        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)
        claimed = processing_job_data.claim_next_job()

        # A time has to pass: the heartbeat is a time
        time.sleep(0.01)
        processing_job_data.touch_heartbeat(job.id)

        self.assertGreater(processing_job_data.get_job(job.id).heartbeat, claimed.heartbeat)
        self.assertAlmostEqual(processing_job_data.get_job(job.id).heartbeat, time.time(), delta=5)



    def test_notify(self):

        self.assertFalse(processing_service.notify())

        service = self.start_service()
        self.assertTrue(processing_service.notify())
        self.assertEqual(int(open(constants.C_SERVICE_PID_FILE).read()), os.getpid())

        # Only one service
        self.assertRaises(processing_service.ServiceAlreadyRunningException, processing_service.Service().start)

        service.stop()
        self.service = None
        self.assertFalse(processing_service.notify())
        self.assertFalse(os.path.exists(constants.C_SERVICE_SOCKET))
        self.assertFalse(os.path.exists(constants.C_SERVICE_PID_FILE))

        # Left over of a killed service
        open(constants.C_SERVICE_SOCKET, 'w').close()
        self.assertFalse(processing_service.notify())
        self.start_service()
        self.assertTrue(processing_service.notify())



    def test_long_socket_path(self):

        # Longer than a unix socket path can be
        socket_dir = os.path.join(self.tmp_dir, 'x' * 60, 'y' * 60)
        os.makedirs(os.path.join(socket_dir, 'webapp'))
        cwd = os.getcwd()

        try:
            # Like the service and the web app
            os.chdir(os.path.join(socket_dir, 'webapp'))

            with patch.object(constants, 'C_SERVICE_SOCKET', os.path.join(socket_dir, 'var', 'processing-service.sock')):
                self.assertEqual(processing_service.get_socket_address(), '../var/processing-service.sock')
                self.assertFalse(processing_service.notify())

                service = self.start_service()
                self.assertTrue(os.path.exists(constants.C_SERVICE_SOCKET))
                self.assertTrue(processing_service.notify())

                service.stop()
                self.service = None
                self.assertFalse(os.path.exists(constants.C_SERVICE_SOCKET))
        finally:
            os.chdir(cwd)



    def test_start_stage_as_thread(self):

        mf = self.create_meta_file()
        start = self.get_stage(mf)

        with patch.object(constants, 'C_PROCESSING_MODE', 'thread'), \
             patch.object(meta_file.Meta_File, 'run_current_stage_as_thread') as as_thread:
            self.assertEqual(mf.start_stage(start.id, continue_run=False), {'mode': 'thread'})

        as_thread.assert_called_once_with(start.id, None, False)
        self.assertEqual(processing_job_data.get_jobs(), [])

        with patch.object(constants, 'C_PROCESSING_MODE', 'unknown'):
            self.assertRaisesRegex(errors.App_Error, "C_PROCESSING_MODE 'unknown' is invalid", mf.start_stage, start.id)



    def test_start_stage_without_service(self):

        mf = self.create_meta_file()
        signature = meta_file_data.get_meta_file_by_id(mf.id).get_state_signature()

        result = mf.start_stage(self.get_stage(mf).id, continue_run=False)

        self.assertEqual(result['mode'], 'service')
        self.assertFalse(result['service_running'])

        job = processing_job_data.get_job(result['job_id'])
        self.assertEqual(job.status, Job_Status.QUEUED)
        self.assertFalse(job.continue_run)

        # The web app shows the queued stage
        loaded = meta_file_data.get_meta_file_by_id(mf.id)
        self.assertEqual(loaded.get_all_data_as_dict()['processing_jobs'][0]['status'], 'queued')
        self.assertNotEqual(loaded.get_state_signature()['page'], signature['page'])
        self.assertEqual(loaded.get_state_signature()['stages'], signature['stages'])



    def test_service_runs_queued_job(self):

        mf = self.create_meta_file()

        # Queued while the service was not running
        waiting = self.create_meta_file()
        waiting_job = waiting.run_current_stage_as_job(self.get_stage(waiting).id)

        service = self.start_service()
        result = mf.start_stage(self.get_stage(mf).id)
        self.assertTrue(result['service_running'])

        # It's woken up by start_stage
        started = time.monotonic()
        service.run_once(timeout=30)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(len(service.children), 2)

        def all_finished():
            service.run_once(timeout=0.1)
            return len(service.children) == 0

        self.assertTrue(self.wait_for(all_finished))

        for job_id, deployment in [(result['job_id'], mf), (waiting_job.id, waiting)]:
            job = processing_job_data.get_job(job_id)
            self.assertEqual(job.status, Job_Status.FINISHED)
            self.assertNotEqual(job.pid, os.getpid())
            self.assertEqual(self.get_stage(deployment).status, stage_status.Status.FINISHED)

        runs = [u for u in processing_user_data.get_processing_user_by_meta_id(mf.id) if u['action'] == 'run_stage']
        self.assertEqual([u['user'] for u in runs], ['ALICE'])



    def test_job_process_runs_parallel_steps(self):

        # Only succeeds, if both steps run at the same time
        meet = f"touch {self.tmp_dir}/step_$$; for i in $(seq 200); do [ $(ls {self.tmp_dir}/step_* | wc -l) -ge 2 ] && exit 0; sleep 0.02; done; exit 1"

        wf = {
            'name': 'parallel_wf',
            'default_project': 'parallel',
            'step_action': [
                {'processing_step': 'one', 'environment': 'PASE', 'execute': meet, 'parallel_group': 'group', 'parallel': True},
                {'processing_step': 'two', 'environment': 'PASE', 'execute': meet, 'parallel_group': 'group', 'parallel': True},
            ],
            'stages': [
                {'name': 'START', 'processing_steps': ['one', 'two'], 'next_stages': ['END']},
                {'name': 'END'},
            ],
        }

        mf = self.create_meta_file(wf)
        service = self.start_service()
        result = mf.start_stage(self.get_stage(mf).id)

        service.run_once(timeout=30)

        def all_finished():
            service.run_once(timeout=0.1)
            return len(service.children) == 0

        self.assertTrue(self.wait_for(all_finished))

        job = processing_job_data.get_job(result['job_id'])
        self.assertIsNone(job.error)
        self.assertEqual(job.status, Job_Status.FINISHED)
        self.assertNotEqual(job.pid, os.getpid())
        self.assertEqual(self.get_stage(mf).status, stage_status.Status.FINISHED)



    def test_service_respects_max_parallel_jobs(self):

        deployments = [self.create_meta_file(SLOW_WORKFLOW) for _ in range(3)]
        for mf in deployments:
            mf.run_current_stage_as_job(self.get_stage(mf).id)

        service = self.start_service()

        with patch.object(constants, 'C_SERVICE_MAX_PARALLEL_JOBS', 2):
            service.run_once(timeout=0)
            service.run_once(timeout=0)

        self.assertEqual(len(service.children), 2)
        self.assertEqual([j.status for j in processing_job_data.get_jobs()], [Job_Status.RUNNING, Job_Status.RUNNING, Job_Status.QUEUED])



    def test_service_aborts_job_of_killed_process(self):

        mf = self.create_meta_file(SLOW_WORKFLOW)
        service = self.start_service()
        result = mf.start_stage(self.get_stage(mf).id)

        service.run_once(timeout=30)
        pid = next(iter(service.children))

        self.assertTrue(self.wait_for(lambda: self.get_stage(mf).status == stage_status.Status.IN_PROCESS))
        self.assertEqual(processing_job_data.get_job(result['job_id']).pid, pid)

        # Still running after the service has been restarted
        service.stop()
        restarted = processing_service.Service()
        restarted.start()
        restarted.run_once(timeout=0)
        restarted.stop()
        self.assertEqual(processing_job_data.get_job(result['job_id']).status, Job_Status.RUNNING)
        service.start()

        self.kill_job_process(pid)

        def aborted():
            service.run_once(timeout=0.1)
            return processing_job_data.get_job(result['job_id']).status == Job_Status.FAILED

        self.assertTrue(self.wait_for(aborted))
        self.assertEqual(service.children, {})
        self.assertIn('ended unexpectedly (signal 9)', processing_job_data.get_job(result['job_id']).error)

        loaded = meta_file_data.get_meta_file_by_id(mf.id)
        self.assertEqual(loaded.get_stages_by_name('START')[0].status, stage_status.Status.FAILED)
        self.assertEqual(loaded.status, Meta_file_status.FAILED)



if __name__ == '__main__':
    unittest.main()



def is_running(pid: int) -> bool:
    """Not a zombie: its parent may not have fetched its end yet"""
    state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return state != '' and not state.startswith('Z')



class TestHangingJobProcess(unittest.TestCase):
    """docs/bugfixes/job-abort-leaves-process-running.md"""

    # The setup of TestProcessingService, without its tests
    setUp = TestProcessingService.setUp
    tearDown = TestProcessingService.tearDown
    create_meta_file = TestProcessingService.create_meta_file
    get_stage = TestProcessingService.get_stage

    LOCK_HOLDER = """
import fcntl, sys, time
f = open(sys.argv[1], 'a')
if sys.argv[2] == 'lock':
    fcntl.lockf(f, fcntl.LOCK_EX)
print('ready', flush=True)
time.sleep(60)
"""

    def start_process(self, job_id: int, hold_lock: bool) -> subprocess.Popen:
        lock_file = processing_service.get_job_lock_file(job_id)
        os.makedirs(os.path.dirname(lock_file), exist_ok=True)
        process = subprocess.Popen([sys.executable, '-c', self.LOCK_HOLDER, lock_file, 'lock' if hold_lock else 'no'],
                                   stdout=subprocess.PIPE, text=True, start_new_session=True)
        process.stdout.readline()
        self.addCleanup(lambda: process.poll() is None and process.kill())
        return process

    def hanging_job(self, hold_lock: bool) -> tuple:
        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)
        processing_job_data.claim_next_job()
        # As in a run: the stage is in process
        mf.claim_stage(self.get_stage(mf).id)
        process = self.start_process(job.id, hold_lock)
        processing_job_data.set_job_pid(job.id, process.pid)
        with app_sqlite.get_db_connection() as conn:
            conn.execute("UPDATE processing_jobs SET heartbeat = ? WHERE id = ?", (time.time() - constants.C_SERVICE_HEARTBEAT_TIMEOUT - 10, job.id))
            conn.commit()
        return job, process

    def test_process_of_the_job_is_ended(self):

        job, process = self.hanging_job(hold_lock=True)

        self.assertEqual([j.id for j in processing_service.recover_orphans()], [job.id])

        self.assertIsNotNone(process.wait(timeout=15))
        job = processing_job_data.get_job(job.id)
        self.assertEqual(job.status, Job_Status.FAILED)
        self.assertIn('The process has been ended', job.error)

        # It can't overwrite the status of its job afterwards
        processing_job_data.finish_job(job.id, Job_Status.FINISHED)
        self.assertEqual(processing_job_data.get_job(job.id).status, Job_Status.FAILED)

    # Like a job: its commands have their own session. The second one is a child of the first, in one more session.
    JOB_WITH_COMMANDS = """
import fcntl, subprocess, sys, time
f = open(sys.argv[1], 'a')
fcntl.lockf(f, fcntl.LOCK_EX)
inner = "import subprocess, time; p = subprocess.Popen(['sleep', '60'], start_new_session=True); print(p.pid, flush=True); time.sleep(60)"
command = subprocess.Popen([sys.executable, '-c', inner], stdout=subprocess.PIPE, text=True, start_new_session=True)
print(command.pid, command.stdout.readline().strip(), flush=True)
command.wait()
open(sys.argv[2], 'w').write('next step')
time.sleep(60)
"""

    def start_job_with_commands(self, job_id: int) -> tuple[subprocess.Popen, list[int], str]:
        lock_file = processing_service.get_job_lock_file(job_id)
        os.makedirs(os.path.dirname(lock_file), exist_ok=True)
        next_step = f"{lock_file}.next_step"
        process = subprocess.Popen([sys.executable, '-c', self.JOB_WITH_COMMANDS, lock_file, next_step], stdout=subprocess.PIPE, text=True, start_new_session=True)
        commands = [int(pid) for pid in process.stdout.readline().split()]
        self.assertEqual(len(commands), 2)

        def kill():
            for pid in [process.pid, *commands]:
                processing_service.signal_group(pid, signal.SIGKILL)
            process.wait()

        self.addCleanup(kill)
        return process, commands, next_step

    def assert_ended(self, pids: list[int]) -> None:
        end = time.time() + 10
        while running := [pid for pid in pids if is_running(pid)]:
            self.assertLess(time.time(), end, f"Still running: {running}")
            time.sleep(0.1)

    def test_commands_of_the_job_are_ended(self):
        """docs/bugfixes/hanging-job-leaves-command-running.md"""

        job, placeholder = self.hanging_job(hold_lock=False)
        placeholder.kill()
        placeholder.wait()
        process, commands, next_step = self.start_job_with_commands(job.id)
        other = subprocess.Popen(['sleep', '60'], start_new_session=True)
        self.addCleanup(lambda: (other.kill(), other.wait()))
        processing_job_data.set_job_pid(job.id, process.pid)
        with app_sqlite.get_db_connection() as conn:
            conn.execute("UPDATE processing_jobs SET heartbeat = ? WHERE id = ?", (time.time() - constants.C_SERVICE_HEARTBEAT_TIMEOUT - 10, job.id))
            conn.commit()

        self.assertEqual([j.id for j in processing_service.recover_orphans()], [job.id])

        self.assert_ended([process.pid, *commands])
        self.assertFalse(os.path.exists(next_step), 'the job must not go on when its command has been ended')
        self.assertIsNone(other.poll(), 'a process which is not of the job')

    def test_job_is_ended_if_its_commands_cannot_be_found(self):

        job, process = self.hanging_job(hold_lock=True)

        with patch.object(processing_service.subprocess, 'run', side_effect=FileNotFoundError('ps')), self.assertLogs(level='ERROR') as logs:
            processing_service.recover_orphans()

        self.assertIsNotNone(process.wait(timeout=15))
        self.assertIn('they may still be running', '\n'.join(logs.output))

    def test_other_process_with_the_pid_is_not_ended(self):

        job, process = self.hanging_job(hold_lock=False)

        processing_service.recover_orphans()

        self.assertIsNone(process.poll())
        self.assertEqual(processing_job_data.get_job(job.id).status, Job_Status.FAILED)

    def test_slow_hook_does_not_delay_the_service(self):

        job, process = self.hanging_job(hold_lock=False)
        slow = threading.Event()

        def hook(*args, **kwargs):
            time.sleep(5)
            slow.set()

        with patch.object(processing_service.hooks, 'emit', side_effect=hook):
            start = time.time()
            processing_service.recover_orphans()
            self.assertLess(time.time() - start, 3)

        self.assertTrue(slow.wait(10))

    def test_run_stops_when_its_job_has_ended(self):

        mf = self.create_meta_file()
        job = mf.run_current_stage_as_job(self.get_stage(mf).id)
        processing_job_data.claim_next_job()
        processing_job_data.finish_job(job.id, Job_Status.FAILED, 'aborted')

        token = processing_job.current_job_id.set(job.id)
        try:
            with self.assertRaises(processing_job.Job_Ended_Exception):
                processing_job.check_job_running()
        finally:
            processing_job.current_job_id.reset(token)
