"""The example script of a rollback (scripts/examples/rollback.py, docs/bugfixes/rollback-example-changes-original.md)"""
import contextlib, importlib.util, io, json, logging, os, re, sys, unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT_DIR = os.path.realpath(f"{os.path.dirname(__file__)}/..")
sys.path.insert(0, ROOT_DIR)

import db_tools
# Before meta_file (circular import)
from modules import deploy_version  # noqa: F401
from modules import deploy_action, deploy_object as do, errors, run_history, workflow
from modules.cmd_status import Status as Cmd_Status
from modules.db import app_sqlite, meta_file_data, processing_user_data
from modules.db_deployment import objects as db_objects
from modules.meta_file_status import Meta_file_status
from modules.object_status import Status as Obj_Status



DEPLOY_WORKFLOW = {
    'name': 'rb_deploy_wf',
    'default_project': 'erp',
    'parallel_deployment_execution_allowed': True,
    'step_action': [{'processing_step': 'echo', 'environment': 'PASE', 'execute': 'echo ok', 'check_error': True}],
    'stages': [
        {'name': 'START', 'processing_steps': ['echo'], 'next_stages': ['END']},
        {'name': 'END'},
    ],
}


def load_example_script(name: str):
    spec = importlib.util.spec_from_file_location(f"example_{name}", os.path.join(ROOT_DIR, 'scripts', 'examples', f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(*path):
    with open(os.path.join(ROOT_DIR, *path)) as f:
        return json.load(f)



class TestRollbackExample(unittest.TestCase):


    def setUp(self):

        db_tools.use_temp_db(self)

        # The templates of a new installation
        workflows = {wf['name']: wf for wf in [DEPLOY_WORKFLOW, read_json('etc', 'examples', 'workflows', 'rollback_deployment.json')]}

        self.patches = [
            patch.object(workflow.Workflow, 'get_workflow_by_name', side_effect=lambda name: workflow.Workflow(dict=workflows[name])),
            patch.object(workflow.Workflow, 'get_default_step_mapping', return_value=read_json('etc', 'examples', 'default_step_action.json')),
            patch('modules.ibm_i_commands.IBM_i_commands.execute_action', lambda _, stage, action, continue_run=True: self.execute(action)),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

        logger = logging.getLogger()
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.CRITICAL)

        self.commands = []
        self.existing_files = []  # 'lib/file'
        self.checks = []
        self.rollback = load_example_script('rollback')
        self.stage = SimpleNamespace(name='ROLLBACK', lib_replacement_necessary=False, lib_mapping={})

        self.original = self.create_original()


    def execute(self, action) -> None:

        if not action.cmd.startswith('CHKOBJ'):
            self.commands.append(action.cmd)
            return

        file = action.cmd.split('(')[1].split(')')[0]
        self.checks.append(file)
        exists = file in self.existing_files
        action.status = Cmd_Status.FINISHED if exists else Cmd_Status.FAILED
        action.run_history.append(run_history.Run_History(status=action.status, stderr='' if exists else 'CPF9801: Object not found.'))


    def create_original(self, status: Meta_file_status=Meta_file_status.FINISHED):
        """A deployment with deployed objects and some which must not be rolled back"""

        original = meta_file_data.create_new_meta_file('rb_deploy_wf')

        for prod_lib, lib, name, obj_type, attribute, deploy_status, extra in [
            ('prodlib', 'devlib', 'orders', 'file', 'pf', Obj_Status.RESTORED, {}),
            ('prodlib', 'devlib', 'ord001', 'pgm', 'rpgle', Obj_Status.FINISHED, {}),
            ('prodlib', 'devlib', '$ord002', 'pgm', 'rpgle', Obj_Status.RESTORED, {}),
            ('prodsrv', 'devsrv', 'ordsrv', 'srvpgm', 'rpgle', Obj_Status.RESTORED, {}),
            ('prodlib', 'devlib', 'notdone', 'pgm', 'rpgle', Obj_Status.FAILED, {}),
            ('prodlib', 'devlib', 'ordsrc', 'file', 'pf', Obj_Status.FINISHED, {'source_only': True}),
            ('prodlib', 'devlib', 'bigtable', 'file', 'table', Obj_Status.FINISHED, {'properties': {db_objects.C_PROPERTY: db_objects.C_DEPLOYED}}),
        ]:
            obj = do.Deploy_Object(level=1, prod_lib=prod_lib, lib=lib, name=name, type=obj_type, attribute=attribute,
                                   source_only=extra.get('source_only', False), properties=extra.get('properties', {}))
            original.add_deploy_object(obj)
            obj.deploy_status = deploy_status

        original.save()
        original.set_status(status)
        return original


    def create_rollback(self, original=None, **custom_data):

        original = original or self.original
        custom_data = custom_data or {'project': original.project, 'version': original.deploy_version}
        return meta_file_data.create_new_meta_file('rollback_deployment', custom_data=custom_data)


    def action(self, step: str):
        return SimpleNamespace(processing_step=step, check_error=True, sub_actions=deploy_action.Deploy_Action_List_list())


    def object_rows(self, meta_file_id: int) -> dict:
        with app_sqlite.get_db_connection() as conn:
            rows = conn.execute("SELECT id, name, deploy_status, ready FROM deploy_objects WHERE meta_file_id = ? ORDER BY id", (meta_file_id,)).fetchall()
        return {row['name']: dict(row) for row in rows}


    def run_rollback(self, rollback):
        """Both steps, each saved afterwards like a step of a stage run"""
        self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))
        rollback.save()
        self.rollback.restore_objects(rollback, self.stage, self.action('rollback-restore'))
        rollback.save()


    def test_rollback_doesnt_change_the_original(self):

        before = self.object_rows(self.original.id)
        rollback = self.create_rollback()

        self.run_rollback(rollback)

        self.assertEqual(self.object_rows(self.original.id), before)

        # Own rows of the rollback, also after loading it again
        rows = self.object_rows(rollback.id)
        self.assertEqual(set(rows), {'orders', 'ord001', '$ord002', 'ordsrv'})
        self.assertFalse({row['id'] for row in rows.values()} & {row['id'] for row in before.values()})
        self.assertEqual({row['deploy_status'] for row in rows.values()}, {Obj_Status.RESTORED.value})

        loaded = meta_file_data.get_meta_file_by_id(rollback.id)
        self.assertEqual(len(loaded.deploy_objects), 4)


    def test_restore_from_the_backup_of_the_original(self):

        rollback = self.create_rollback()
        self.run_rollback(rollback)

        backup_lib = self.original.backup_deploy_lib
        self.assertEqual(backup_lib, f"b{str(self.original.id).zfill(9)}")
        self.assertEqual(self.commands, [
            f"RSTLIB SAVLIB(prodlib) DEV(*SAVF) SAVF({backup_lib}/prodlib) SELECT((*INCLUDE orders *file) (*INCLUDE ord001 *pgm) (*INCLUDE $ord002 *pgm)) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB(prodlib)",
            f"RSTLIB SAVLIB(prodsrv) DEV(*SAVF) SAVF({backup_lib}/prodsrv) SELECT((*INCLUDE ordsrv *srvpgm)) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB(prodsrv)",
        ])


    def test_objects_which_arent_ready_are_left_out(self):

        rollback = self.create_rollback()
        self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))

        for obj in rollback.deploy_objects:
            if obj.name in ('orders', '$ord002'):
                obj.ready = False
            if obj.name == 'ordsrv':
                obj.ready = False
        rollback.save()

        self.rollback.restore_objects(rollback, self.stage, self.action('rollback-restore'))

        # Not escaped: QSYS commands reach `cl` unchanged
        self.assertEqual(len(self.commands), 1)
        self.assertIn(' SELECT((*INCLUDE ord001 *pgm)) ', self.commands[0])

        rows = self.object_rows(rollback.id)
        self.assertEqual(rows['ord001']['deploy_status'], Obj_Status.RESTORED.value)
        self.assertEqual(rows['orders']['deploy_status'], Obj_Status.NEW.value)
        self.assertEqual(rows['ordsrv']['deploy_status'], Obj_Status.NEW.value)


    def test_only_deployed_objects_are_restored(self):
        """The backup has all objects of the original, also the ones it hasn't deployed or has changed without replacing their data"""

        self.run_rollback(self.create_rollback())

        selected = [set(re.findall(r'\*INCLUDE (\S+)', cmd)) for cmd in self.commands]
        self.assertEqual(selected, [{'orders', 'ord001', '$ord002'}, {'ordsrv'}])


    def test_existing_physical_file_keeps_its_data(self):

        self.existing_files = ['prodlib/orders']
        rollback = self.create_rollback()

        with patch('builtins.print') as output:
            self.run_rollback(rollback)

        self.assertIn('prodlib/orders exists and is NOT rolled back', str(output.call_args_list))
        self.assertNotIn('orders', ' '.join(self.commands))
        self.assertEqual(self.checks, ['prodlib/orders'])

        rows = self.object_rows(rollback.id)
        self.assertEqual((rows['orders']['ready'], rows['orders']['deploy_status'] == Obj_Status.RESTORED.value), (0, False))
        self.assertEqual(rows['ord001']['deploy_status'], Obj_Status.RESTORED.value)


    def test_library_mapping_is_checked_for_physical_files(self):

        self.stage.lib_replacement_necessary = True
        self.stage.lib_mapping = {'prodlib': 'testlib'}
        self.existing_files = ['prodlib/orders']

        self.run_rollback(self.create_rollback())

        self.assertEqual(self.checks, ['testlib/orders'])
        self.assertIn('*INCLUDE orders *file', self.commands[0])


    def test_nothing_left_to_restore(self):

        self.existing_files = ['prodlib/orders']
        rollback = self.create_rollback()
        self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))
        for obj in rollback.deploy_objects:
            obj.ready = obj.name == 'orders'

        with self.assertRaisesRegex(self.rollback.Rollback_Exception, 'no object left'):
            self.rollback.restore_objects(rollback, self.stage, self.action('rollback-restore'))

        self.assertEqual(self.commands, [])


    def test_library_mapping_by_production_library(self):

        self.stage.lib_replacement_necessary = True
        self.stage.lib_mapping = {'prodlib': 'testlib'}

        self.run_rollback(self.create_rollback())

        self.assertTrue(self.commands[0].endswith('RSTLIB(testlib)'), self.commands[0])
        self.assertTrue(self.commands[1].endswith('RSTLIB(prodsrv)'), self.commands[1])


    def test_getting_the_objects_again_adds_nothing(self):

        rollback = self.create_rollback()

        for _ in range(2):
            self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))

        self.assertEqual(len(self.object_rows(rollback.id)), 4)


    def test_history_of_the_original(self):

        rollback = self.create_rollback()
        self.run_rollback(rollback)

        entries = [row['details'] for row in processing_user_data.get_processing_user_by_meta_id(self.original.id) if row['action'] == 'custom_action']

        self.assertEqual(entries, [
            f"Rollback started by deployment {rollback.project} {rollback.deploy_version} (stage ROLLBACK)",
            f"Rollback finished by deployment {rollback.project} {rollback.deploy_version} (stage ROLLBACK). "
            "Not rolled back, because they were created from their source: prodlib/ordsrc",
        ])


    def test_link_and_events_of_the_original(self):

        rollback = self.create_rollback()
        self.run_rollback(rollback)

        self.assertEqual(meta_file_data.get_rollback_links(rollback.id)['rollback_of']['id'], self.original.id)

        with app_sqlite.get_db_connection() as conn:
            rows = conn.execute("SELECT event, level, stage, details FROM object_events WHERE meta_file_id = ? AND deploy_object_id IS NULL ORDER BY id",
                                (self.original.id,)).fetchall()

        self.assertEqual([(row['event'], row['level'], row['stage']) for row in rows], [('rollback_started', 'info', None), ('rollback_finished', 'warning', None)])
        self.assertEqual(json.loads(rows[0]['details'])['rollback_id'], rollback.id)


    def test_failed_restore(self):

        rollback = self.create_rollback()
        self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))

        def fail(_, stage, action, continue_run=True):
            raise RuntimeError('CPF3782')

        with patch('modules.ibm_i_commands.IBM_i_commands.execute_action', fail), self.assertRaises(RuntimeError):
            self.rollback.restore_objects(rollback, self.stage, self.action('rollback-restore'))

        with app_sqlite.get_db_connection() as conn:
            events = [row['event'] for row in conn.execute("SELECT event FROM object_events WHERE meta_file_id = ? AND deploy_object_id IS NULL ORDER BY id", (self.original.id,))]

        self.assertEqual(events, ['rollback_started', 'rollback_failed'])


    def test_invalid_original(self):

        cases = [
            ({'project': self.original.project}, 'is missing'),
            ({'project': self.original.project, 'version': 'abc'}, 'not a number'),
        ]

        for custom_data, message in cases:
            with self.subTest(custom_data=custom_data):
                rollback = self.create_rollback(**custom_data)
                with self.assertRaisesRegex(self.rollback.Rollback_Exception, message):
                    self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))

        first = self.create_rollback()
        second = self.create_rollback(project=first.project, version=first.deploy_version)
        with self.assertRaisesRegex(self.rollback.Rollback_Exception, 'is a rollback itself'):
            self.rollback.get_objects_from_origin(second, self.stage, self.action('rollback-get-objects'))

        running = self.create_original(status=Meta_file_status.IN_PROCESS)
        with self.assertRaisesRegex(self.rollback.Rollback_Exception, 'is running'):
            self.rollback.get_objects_from_origin(self.create_rollback(running), self.stage, self.action('rollback-get-objects'))

        self.assertEqual(self.commands, [])


    def test_deleted_original(self):
        """docs/bugfixes/page-of-deleted-deployment.md"""

        rollback = self.create_rollback()
        with app_sqlite.get_db_connection() as conn:
            conn.execute("DELETE FROM meta_files WHERE id = ?", (self.original.id,))
            conn.commit()

        with self.assertRaisesRegex(errors.Not_Found_Error, 'has been deleted'):
            self.rollback.get_objects_from_origin(rollback, self.stage, self.action('rollback-get-objects'))

        self.assertEqual(self.commands, [])


    def test_objects_created_from_source_are_named(self):
        """docs/bugfixes/rollback-skips-source-objects-silently.md"""

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.rollback.get_objects_from_origin(self.create_rollback(), self.stage, self.action('rollback-get-objects'))

        warnings = [line for line in output.getvalue().splitlines() if 'from its source' in line]
        self.assertEqual(warnings, [f"WARNING: prodlib/ordsrc was created from its source and is NOT rolled back. "
                                    f"If it existed before, its old version is in the save file {self.original.backup_deploy_lib}/prodlib"])


    def test_finished_without_a_note_if_nothing_is_left_out(self):

        next(obj for obj in self.original.deploy_objects if obj.name == 'ordsrc').deploy_status = Obj_Status.FAILED
        self.original.save()
        rollback = self.create_rollback()
        self.run_rollback(rollback)

        with app_sqlite.get_db_connection() as conn:
            row = conn.execute("SELECT level, message FROM object_events WHERE event = 'rollback_finished'").fetchone()

        self.assertEqual(row['level'], 'info')
        self.assertTrue(row['message'].endswith('(stage ROLLBACK)'), row['message'])


    def test_only_objects_created_from_source(self):

        original = meta_file_data.create_new_meta_file('rb_deploy_wf')
        view = do.Deploy_Object(level=1, prod_lib='prodlib', lib='devlib', name='ordv', type='file', attribute='sqlview', source_only=True, properties={})
        original.add_deploy_object(view)
        view.deploy_status = Obj_Status.FINISHED
        original.save()
        original.set_status(Meta_file_status.FAILED)

        with self.assertRaisesRegex(self.rollback.Rollback_Exception, 'created from their source: prodlib/ordv'):
            self.rollback.get_objects_from_origin(self.create_rollback(original), self.stage, self.action('rollback-get-objects'))


    def test_nothing_deployed(self):

        nothing = meta_file_data.create_new_meta_file('rb_deploy_wf')
        nothing.set_status(Meta_file_status.FAILED)

        with self.assertRaisesRegex(self.rollback.Rollback_Exception, 'no deployed objects'):
            self.rollback.get_objects_from_origin(self.create_rollback(nothing), self.stage, self.action('rollback-get-objects'))
