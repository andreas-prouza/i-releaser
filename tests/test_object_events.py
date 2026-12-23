"""Events of objects and deployments (docs/features/object-events.md)"""
import csv, io, logging, os, sys, unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.realpath(f"{os.path.dirname(__file__)}/.."))

import db_tools
# Before meta_file (circular import)
from modules import deploy_version  # noqa: F401
from modules import current_user, deploy_object as do, errors, four_eyes, object_events, permission_config, workflow
from modules.application import deployments, events
from modules.db import app_sqlite, meta_file_data
from modules.meta_file_status import Meta_file_status
from modules.object_status import Status as Obj_Status



def deploy_step(meta_file, stage_obj, action):
    """Like a deployment script: restoring, saved, then restored"""
    meta_file.deploy_objects.set_objects_status(Obj_Status.IN_RESTORE)
    meta_file.save()
    meta_file.deploy_objects.set_objects_status(Obj_Status.RESTORED)


WORKFLOWS = {
    'ev_wf': {
        'name': 'ev_wf',
        'default_project': 'ev',
        'parallel_deployment_execution_allowed': True,
        'step_action': [{'processing_step': 'deploy', 'environment': 'SCRIPT', 'execute': 'ev_script.deploy_step', 'check_error': True}],
        'stages': [
            {'name': 'START', 'processing_steps': ['deploy'], 'next_stages': ['PROD']},
            {'name': 'PROD', 'processing_steps': ['deploy'], 'next_stages': ['END'], 'four_eyes_check': True},
            {'name': 'END'},
        ],
    },
    'ev_rollback': {
        'name': 'ev_rollback',
        'default_project': 'ev_rb',
        'parallel_deployment_execution_allowed': True,
        'stages': [{'name': 'START', 'next_stages': ['END']}, {'name': 'END'}],
    },
    'ev_other': {
        'name': 'ev_other',
        'default_project': 'ev_other',
        'parallel_deployment_execution_allowed': True,
        'stages': [{'name': 'START', 'next_stages': ['END']}, {'name': 'END'}],
    },
}

OBJECTS = [
    # prod_lib, lib, name, type, attribute
    ('prodlib', 'devlib', 'orders', 'file', 'pf'),
    ('prodlib', 'devlib', 'ord001', 'pgm', 'rpgle'),
    ('prodsrv', 'devsrv', 'ordsrv', 'srvpgm', 'rpgle'),
]



class Object_Events_Test(unittest.TestCase):


    def setUp(self):

        db_tools.use_temp_db(self)

        self.readable = None

        for p in [
            patch.object(workflow.Workflow, 'get_workflow_by_name', side_effect=lambda name: workflow.Workflow(dict=WORKFLOWS[name])),
            patch.object(workflow.Workflow, 'get_default_step_mapping', return_value=[]),
            patch.dict(sys.modules, {'scripts.ev_script': SimpleNamespace(deploy_step=deploy_step)}),
            patch.object(permission_config, 'check_user_permission', side_effect=self.check_permission),
            patch.object(permission_config, 'get_readable_workflows', side_effect=lambda names: self.readable),
        ]:
            p.start()
            self.addCleanup(p.stop)

        logger = logging.getLogger()
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.CRITICAL)

        current_user.set_user(None)
        self.addCleanup(current_user.set_user, None)


    def check_permission(self, action, workflow=None, *args, **kwargs):
        if self.readable is not None and workflow not in self.readable:
            raise errors.Permission_Denied_Error(f"No permission for {workflow}")


    def create(self, workflow_name: str='ev_wf', objects=OBJECTS):
        mf = meta_file_data.create_new_meta_file(workflow_name)
        for prod_lib, lib, name, obj_type, attribute in objects:
            mf.add_deploy_object(do.Deploy_Object(level=1, prod_lib=prod_lib, lib=lib, name=name, type=obj_type, attribute=attribute))
        mf.set_status(Meta_file_status.READY)
        return self.reload(mf)


    def reload(self, mf):
        return meta_file_data.get_meta_file_by_id(mf.id)


    def obj(self, mf, name: str):
        return next(o for o in mf.deploy_objects if o.name == name)


    def run_stage(self, mf, name: str):
        mf = self.reload(mf)
        mf.run_current_stage(mf.get_stages_by_name(name)[0].id)
        return self.reload(mf)


    def rows(self, **where) -> list[dict]:
        """Events oldest first"""
        conditions = ' AND '.join(f"{key} = ?" for key in where) or '1 = 1'
        with app_sqlite.get_db_connection() as conn:
            return [dict(row) for row in conn.execute(f"SELECT * FROM object_events WHERE {conditions} ORDER BY id", tuple(where.values()))]



class TestRecording(Object_Events_Test):


    def test_new_objects_are_added(self):

        mf = self.create()

        rows = self.rows(meta_file_id=mf.id)
        self.assertEqual([(r['event'], r['name'], r['new_value']) for r in rows],
                         [('added', 'orders', 'new'), ('added', 'ord001', 'new'), ('added', 'ordsrv', 'new')])
        self.assertEqual({r['deploy_object_id'] for r in rows}, {o.id for o in mf.deploy_objects})


    def test_status_changes_of_a_stage_run(self):

        mf = self.create()
        mf.deploy_objects.get_deploy_object(lib='devlib', name='ord001', type='pgm').ready = False
        mf.save()

        mf = self.run_stage(mf, 'START')

        changes = [(r['name'], r['old_value'], r['new_value'], r['stage'], r['step']) for r in self.rows(meta_file_id=mf.id, event='status_changed')]
        self.assertEqual(changes, [
            ('orders', 'new', 'restoring', 'START', 'deploy'),
            ('ordsrv', 'new', 'restoring', 'START', 'deploy'),
            ('orders', 'restoring', 'restored', 'START', 'deploy'),
            ('ordsrv', 'restoring', 'restored', 'START', 'deploy'),
        ])


    def test_a_status_written_again_records_nothing(self):

        mf = self.create()
        before = len(self.rows())

        mf.save()
        obj = self.obj(mf, 'orders')
        obj.deploy_status = Obj_Status.SAVED
        mf.save()
        mf.save()

        self.assertEqual(len(self.rows()), before + 1)


    def test_a_failed_status_is_an_error(self):

        mf = self.create()
        self.obj(mf, 'orders').deploy_status = Obj_Status.FAILED
        mf.save()

        self.assertEqual(self.rows(event='status_changed')[0]['level'], 'error')


    def test_bulk_change_of_ready_is_one_event_per_object(self):

        mf = self.create()
        current_user.set_user('alice')

        deployments.set_objects_ready(mf.id, [{'lib': 'devlib', 'name': 'orders', 'type': 'file'}, {'lib': 'devsrv', 'name': 'ordsrv', 'type': 'srvpgm'}], False)

        rows = self.rows(event='ready_changed')
        self.assertEqual([(r['name'], r['old_value'], r['new_value'], r['user']) for r in rows],
                         [('orders', 'true', 'false', 'ALICE'), ('ordsrv', 'true', 'false', 'ALICE')])
        self.assertIsNone(rows[0]['stage'])


    def test_level_and_properties(self):

        mf = self.create()
        obj = self.obj(mf, 'ord001')

        deployments.change_object(mf.id, obj.id, level=5, properties={'SET_LIBL': 'a b', 'OWNER': 'x'})

        level = self.rows(event='level_changed')
        self.assertEqual([(r['old_value'], r['new_value']) for r in level], [('1', '5')])

        properties = self.rows(event='properties_changed')
        # Names only, not the values
        self.assertEqual([(r['message'], r['details']) for r in properties], [('OWNER, SET_LIBL', '{"changed": ["OWNER", "SET_LIBL"]}')])


    def test_approval_and_invalid_approval(self):

        mf = self.create()
        stage = mf.get_stages_by_name('PROD')[0]
        current_user.set_user('bob')

        four_eyes.approve(mf, stage, 'bob')
        four_eyes.invalidate_if_changed(self.reload(mf), 'level of an object', always=True)

        rows = [r for r in self.rows(meta_file_id=mf.id) if r['deploy_object_id'] is None]
        self.assertEqual([(r['event'], r['stage'], r['level'], r['user']) for r in rows],
                         [('approved', 'PROD', 'info', 'BOB'), ('approval_invalid', 'PROD', 'warning', 'BOB')])
        self.assertIn('level of an object', rows[1]['message'])



class TestScriptEvents(Object_Events_Test):


    def test_event_of_an_object_and_of_the_deployment(self):

        mf = self.create()
        stage = SimpleNamespace(name='PRE-CHECKS')

        object_events.add(mf, self.obj(mf, 'orders'), 'check_failed', stage=stage, level='error', message='Column ZIP gets shorter', details={'column': 'ZIP'})
        object_events.add(mf, None, 'check_passed', stage='PRE-CHECKS', message='Disk usage 71 %')

        rows = self.rows(meta_file_id=mf.id)[-2:]
        self.assertEqual([(r['event'], r['name'], r['stage'], r['level'], r['message']) for r in rows],
                         [('check_failed', 'orders', 'PRE-CHECKS', 'error', 'Column ZIP gets shorter'),
                          ('check_passed', None, 'PRE-CHECKS', 'info', 'Disk usage 71 %')])
        self.assertEqual(rows[0]['details'], '{"column": "ZIP"}')


    def test_the_running_stage_only_for_its_deployment(self):

        mf = self.create()
        other = self.create('ev_other')

        with object_events.running_step(mf.id, 'PROD', 'checks'):
            object_events.add(mf, None, 'check_passed')
            object_events.add(other, None, 'rollback_started')

        self.assertEqual([(r['stage'], r['step']) for r in self.rows(event='check_passed')], [('PROD', 'checks')])
        self.assertEqual([(r['stage'], r['step']) for r in self.rows(event='rollback_started')], [(None, None)])


    def test_invalid_events_are_refused(self):

        mf = self.create()

        for kwargs in [{'event': 'Check failed'}, {'event': 'x' * 41}, {'event': 'check', 'level': 'fatal'},
                       {'event': 'check', 'details': {'x': object()}}, {'event': 'check', 'details': {'x': 'y' * 20000}}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(object_events.Object_Event_Exception):
                object_events.add(mf, None, **kwargs)

        with self.assertRaisesRegex(object_events.Object_Event_Exception, 'has no id'):
            object_events.add(mf, do.Deploy_Object(prod_lib='prodlib', name='new', type='pgm', attribute='rpgle'), 'check')


    def test_a_long_message_is_cut(self):

        mf = self.create()
        object_events.add(mf, None, 'note', message='x' * 5000)

        self.assertEqual(len(self.rows(event='note')[0]['message']), object_events.MAX_MESSAGE)



class TestReading(Object_Events_Test):


    def setUp(self):
        super().setUp()

        self.first = self.run_stage(self.create(), 'START')
        self.other = self.create('ev_other', objects=[('otherlib', 'devlib', 'orders', 'file', 'pf'), ('otherlib', 'devlib', 'cust', 'file', 'pf')])
        object_events.add(self.first, None, 'check_passed', stage='START', message='Disk ok')


    def names(self, items: list[dict]) -> list[tuple]:
        return [(i['event'], i['name'], i['project']) for i in items]


    def test_newest_first_with_paging(self):

        items, cursor = events.list_events(limit=3)
        self.assertEqual(items[0]['event'], 'check_passed')
        self.assertIsNotNone(cursor)

        rest, last = events.list_events(limit=500, cursor=cursor)
        self.assertEqual(len(items) + len(rest), len(self.rows()))
        self.assertIsNone(last)
        self.assertGreater(items[-1]['id'], rest[0]['id'])


    def test_filter_by_object_also_finds_the_events_of_its_deployments(self):

        items, _ = events.list_events(limit=500, name='ORDSRV')

        self.assertEqual({i['name'] for i in items}, {'ordsrv', None})
        self.assertIn(('check_passed', None, 'ev'), self.names(items))

        items, _ = events.list_events(limit=500, name='ordsrv', event='status_changed,added')
        self.assertEqual({i['event'] for i in items}, {'status_changed', 'added'})


    def test_name_with_star_and_library(self):

        items, _ = events.list_events(limit=500, name='ord*', prod_lib='prodlib', event='added')
        self.assertEqual(sorted(i['name'] for i in items), ['ord001', 'orders'])

        items, _ = events.list_events(limit=500, name='orders', event='added')
        self.assertEqual(sorted(i['project'] for i in items), ['ev', 'ev_other'])

        # % and _ are no wildcards
        items, _ = events.list_events(limit=500, name='ord_*')
        self.assertEqual(items, [])


    def test_other_filters(self):

        items, _ = events.list_events(limit=500, project='ev_other')
        self.assertEqual({i['project'] for i in items}, {'ev_other'})

        items, _ = events.list_events(limit=500, deployment=self.first.id, stage='START', event='status_changed')
        self.assertEqual(len(items), 6)

        items, _ = events.list_events(limit=500, deployment=self.first.id, event='status_changed', intermediate=False)
        self.assertEqual({i['new_value'] for i in items}, {'restored'})

        items, _ = events.list_events(limit=500, time_from='2000-01-01', time_to='2000-01-02')
        self.assertEqual(items, [])

        items, _ = events.list_events(limit=500, time_from='2000-01-01T00:00:00+01:00')
        self.assertEqual(len(items), len(self.rows()))


    def test_only_readable_workflows(self):

        self.readable = ['ev_other']

        items, _ = events.list_events(limit=500)
        self.assertEqual({i['project'] for i in items}, {'ev_other'})

        self.readable = []
        self.assertEqual(events.list_events(limit=500)[0], [])


    def test_invalid_filters(self):

        for kwargs in [{'time_from': 'yesterday'}, {'event': 'x;drop'}, {'level': 'fatal'}, {'limit': 0}, {'limit': 501}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(errors.Invalid_Input_Error):
                events.list_events(**kwargs)


    def test_csv_export(self):

        object_events.add(self.first, None, 'note', message='=HYPERLINK("x")')

        rows = list(csv.DictReader(io.StringIO(events.export_csv(name='ordsrv'))))

        self.assertEqual(list(rows[0]), events.CSV_COLUMNS)
        self.assertEqual(len(rows), len(events.list_events(limit=500, name='ordsrv')[0]))

        note = list(csv.DictReader(io.StringIO(events.export_csv(event='note'))))
        self.assertEqual(note[0]['message'], '\'=HYPERLINK("x")')


    def test_event_names_for_the_filter(self):

        names = events.get_event_names()
        self.assertIn('check_passed', names)
        self.assertIn('approved', names)



class TestTimeline(Object_Events_Test):


    def setUp(self):
        super().setUp()

        self.original = self.run_stage(self.create(), 'START')
        object_events.add(self.original, None, 'check_passed', stage='START')

        # A rollback of the original with the same objects
        self.rollback = self.create('ev_rollback', objects=OBJECTS[:2])
        self.rollback.set_rollback_of(self.original)
        rb_obj = self.obj(self.rollback, 'orders')
        rb_obj.deploy_status = Obj_Status.RESTORED
        self.rollback.save()

        self.orders = self.obj(self.original, 'orders')


    def test_events_of_the_object_its_deployment_and_its_rollback(self):

        timeline = events.get_object_timeline(self.original.id, self.orders.id, intermediate=True)
        items = timeline['items']

        own = [(i['event'], i['new_value']) for i in items if not i['in_rollback']]
        self.assertEqual(own, [('check_passed', None), ('status_changed', 'restored'), ('status_changed', 'restoring'), ('added', 'new')])

        in_rollback = [(i['event'], i['new_value'], i['project']) for i in items if i['in_rollback']]
        self.assertEqual(in_rollback, [('status_changed', 'restored', 'ev_rb'), ('added', 'new', 'ev_rb')])

        # Not the events of other objects
        self.assertEqual({i['name'] for i in items}, {'orders', None})

        self.assertEqual(timeline['rollback_of'], None)
        self.assertEqual([r['id'] for r in timeline['rollbacks']], [self.rollback.id])


    def test_intermediate_statuses_are_hidden_by_default(self):

        items = events.get_object_timeline(self.original.id, self.orders.id)['items']
        self.assertNotIn('restoring', [i['new_value'] for i in items])


    def test_a_rollback_which_the_user_may_not_read(self):

        self.readable = ['ev_wf']

        timeline = events.get_object_timeline(self.original.id, self.orders.id)
        self.assertFalse([i for i in timeline['items'] if i['in_rollback']])
        self.assertEqual(timeline['rollbacks'], [])


    def test_links_of_the_rollback(self):

        links = events.get_rollback_links(self.rollback.id)
        self.assertEqual(links['rollback_of']['id'], self.original.id)
        self.assertEqual(links['rollback_of']['project'], 'ev')
        self.assertEqual(links['rollbacks'], [])


    def test_unknown_object_and_permission(self):

        with self.assertRaises(errors.Not_Found_Error):
            events.get_object_timeline(self.original.id, 999999)

        self.readable = ['ev_other']
        with self.assertRaises(errors.Permission_Denied_Error):
            events.get_object_timeline(self.original.id, self.orders.id)


    def test_a_deployment_cant_roll_back_itself(self):

        with self.assertRaises(ValueError):
            self.original.set_rollback_of(self.original)
