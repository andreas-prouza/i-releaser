"""The example script and workflow for the deployment of a VS Code build (scripts/examples/obi.py, docs/scripts.md#deployment-of-a-vs-code-build)"""
import copy, importlib.util, json, logging, os, stat, subprocess, sys, tempfile, unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT_DIR = os.path.realpath(f"{os.path.dirname(__file__)}/..")
sys.path.insert(0, ROOT_DIR)

import db_tools
# Before meta_file (circular import)
from modules import deploy_version  # noqa: F401
from modules import deploy_action, workflow
from modules.db import meta_file_data
from modules.db_deployment import objects as db_objects
from modules.cmd_status import Status as Cmd_Status
from modules.object_status import Status as Obj_Status


MAPPING = {'prodlib': '#prodlib', 'proddta': '#proddta'}


def load_example_script(name: str):
    spec = importlib.util.spec_from_file_location(f"example_{name}", os.path.join(ROOT_DIR, 'scripts', 'examples', f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(*path):
    with open(os.path.join(ROOT_DIR, *path)) as f:
        return json.load(f)



class TestVscodeBuildExample(unittest.TestCase):


    def setUp(self):

        db_tools.use_temp_db(self)

        build_dir = tempfile.TemporaryDirectory()
        self.addCleanup(build_dir.cleanup)
        self.build_dir = build_dir.name

        # The templates of a new installation
        self.workflow = read_json('etc', 'examples', 'workflows', 'deploy_vscode_build.json')
        self.commands = []
        self.fail_on = None

        def execute(_, stage, action, continue_run=True):
            if action.cmd.startswith('CHKOBJ'):  # The objects have been built
                action.status = Cmd_Status.FINISHED
                return
            self.commands.append(action.cmd)
            if self.fail_on and self.fail_on in action.cmd:
                raise RuntimeError('CPF3780')

        for p in [
            patch.object(workflow.Workflow, 'get_workflow_by_name', side_effect=lambda name: workflow.Workflow(dict=copy.deepcopy(self.workflow))),
            patch.object(workflow.Workflow, 'get_default_step_mapping', return_value=read_json('etc', 'examples', 'default_step_action.json')),
            patch('modules.ibm_i_commands.IBM_i_commands.execute_action', execute),
        ]:
            p.start()
            self.addCleanup(p.stop)

        logger = logging.getLogger()
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.CRITICAL)

        self.obi = load_example_script('obi')
        self.stage = SimpleNamespace(name='DEPLOY', lib_replacement_necessary=False, lib_mapping={}, clear_files=False, execute_remote=False, remote_dir=None, actions=[])


    def source(self, path: str, text: str='source', **changes) -> dict:
        """A source as in the compile list of OBI, with its file in the build directory"""

        absolute_path = os.path.join(self.build_dir, 'src', path)
        os.makedirs(os.path.dirname(absolute_path), exist_ok=True)
        with open(absolute_path, 'w') as f:
            f.write(text)

        prod_lib = path.split('/')[0]
        name, attribute, obj_type = os.path.basename(path).split('.')
        lib = MAPPING.get(prod_lib, prod_lib)

        return {
            'source': path, 'absolute_path': absolute_path, 'status': 'success', 'ignore': False,
            'cmds': [
                {'cmd': 'cl -v "CHGATR ..."', 'status': 'success', 'properties': {}},
                {'cmd': 'cl -v "CRT..."', 'status': 'success', 'properties': {'object_target_lib': lib, 'object_target_lib_mapped_back': prod_lib}},
            ],
            'variables': {'OBJ_NAME': name, 'SRC_ATTR': attribute, 'SRC_TYPE': obj_type, 'TARGET_LIB': lib, 'TARGET_LIB_MAPPING': MAPPING,
                          'TARGET_LIBS': [prod_lib], 'LIBL': [lib, 'proddta', '#proddta', 'QGPL'], 'JOB_CCSID': '273',
                          'SET_LIBL': 'touch /tmp/never'},
            **changes
        }


    def compile_list(self) -> list:
        return [
            {'level': 0, 'sources': [self.source('prodlib/qcpysrc/ord_h.rpgle.cpy')]},
            {'level': 1, 'sources': [
                self.source('proddta/qsqlsrc/orders.sqltable.file', 'CREATE OR REPLACE TABLE #PRODDTA/ORDERS (ID INT); -- not #proddta2'),
                self.source('proddta/qddssrc/$items.pf.file'),
                self.source('prodlib/qrpglesrc/ignored.rpgle.pgm', ignore=True, status='failed'),
            ]},
            {'level': 2, 'sources': [self.source('proddta/qddssrc/items1.lf.file')]},
            {'level': 3, 'sources': [self.source('prodlib/qrpglesrc/$ord001.sqlrpgle.pgm'), self.source('prodlib/qsqlsrc/ordfnc.sqlfunc.obj')]},
        ]


    def create(self, compiles: list|None):
        return meta_file_data.create_new_meta_file('deploy_vscode_build', compiles=compiles)


    def action(self, step: str='step'):
        return SimpleNamespace(processing_step=step, check_error=True, sub_actions=deploy_action.Deploy_Action_List_list())


    def load(self, compiles: list|None):
        meta_file = self.create(compiles)
        with patch('builtins.print'):
            self.obi.load_objects_from_compile_list(meta_file, self.stage, self.action())
        return meta_file


    def keys(self, meta_file) -> list:
        return [(o.level, o.lib, o.prod_lib, o.name, o.attribute, o.type, o.source_only) for o in meta_file.deploy_objects]


    def test_objects_of_the_compile_list(self):

        meta_file = self.load(self.compile_list())

        expected = [
            (1, '#proddta', 'proddta', 'orders', 'sqltable', 'file', True),
            (1, '#proddta', 'proddta', '$items', 'pf', 'file', True),
            (2, '#proddta', 'proddta', 'items1', 'lf', 'file', True),
            (3, '#prodlib', 'prodlib', '$ord001', 'sqlrpgle', 'pgm', False),
            (3, '#prodlib', 'prodlib', 'ordfnc', 'sqlfunc', 'obj', False),
        ]
        self.assertEqual(self.keys(meta_file), expected)
        for obj in meta_file.deploy_objects:
            self.assertTrue(os.path.isfile(os.path.join(meta_file.meta_dir, 'src', obj.source)), obj.source)

        # Again, with the deployment as it's stored
        loaded = meta_file_data.get_meta_file_by_id(meta_file.id)
        with patch('builtins.print'):
            self.obi.load_objects_from_compile_list(loaded, self.stage, self.action())
        self.assertCountEqual(self.keys(loaded), expected)


    def test_more_target_libraries(self):

        source = self.source('all_src/qrpglesrc/ord002.rpgle.pgm')
        source['variables']['TARGET_LIBS'] = ['prodlib', 'proddta']
        source['cmds'] = [{'cmd': 'CRT', 'status': 'success', 'properties': {'object_target_lib': lib, 'object_target_lib_mapped_back': prod_lib}}
                          for lib, prod_lib in [('#prodlib', 'prodlib'), ('#proddta', 'proddta'), ('#other', 'other')]]

        self.assertEqual([key[1:3] for key in self.keys(self.load([{'level': 1, 'sources': [source]}]))], [('#prodlib', 'prodlib'), ('#proddta', 'proddta')])


    def test_commands_without_properties(self):

        source = self.source('prodlib/qrpglesrc/ord001.rpgle.pgm', cmds=[{'cmd': 'CRT', 'status': 'success'}])
        self.assertEqual([key[1:3] for key in self.keys(self.load([{'level': 1, 'sources': [source]}]))], [('#prodlib', 'prodlib')])


    def extension_source(self, path: str, prod_lib: str, lib: str, **variables) -> dict:
        """As the OBI extension sends it: without the settings which are the same for all sources (TARGET_LIB_MAPPING, LIBL, ...)"""

        source = self.source(path, cmds=[{'cmd': 'CRT', 'status': 'success', 'properties': {}}])
        source['variables'] = {**{key: source['variables'][key] for key in ['OBJ_NAME', 'SRC_ATTR', 'SRC_TYPE']}, 'TARGET_LIB': lib, 'TARGET_LIB_ORIG': prod_lib,
                               'SET_LIBL': f"liblist -a {lib} 2> /dev/null; liblist -a #prodlib 2> /dev/null; liblist -a QGPL 2> /dev/null", **variables}
        return source


    def test_compile_list_of_the_extension(self):

        # Two libraries with the same build library: the one of the source counts
        meta_file = self.load([{'level': 1, 'sources': [
            self.extension_source('prodlib/qrpglesrc/ord001.rpgle.pgm', 'prodlib', '#prodlib'),
            self.extension_source('prodlib2/qrpglesrc/ord002.rpgle.pgm', 'prodlib2', '#prodlib'),
            self.extension_source('proddta/qsqlsrc/orders.sqltable.file', 'proddta', '#proddta')]}])
        self.assertEqual([key[1:3] for key in self.keys(meta_file)], [('#prodlib', 'prodlib'), ('#prodlib', 'prodlib2'), ('#proddta', 'proddta')])

        # Library list from the names in SET_LIBL, with the production libraries
        table = [obj for obj in meta_file.deploy_objects if obj.name == 'orders'][0]
        self.assertEqual(self.obi.get_job_cmd(self.stage, table),
                         "liblist -a proddta 2> /dev/null; liblist -a prodlib 2> /dev/null; liblist -a qgpl 2> /dev/null; ")

        # Nothing else of SET_LIBL gets into the command
        table.properties['SET_LIBL'] = 'touch /tmp/never; liblist -a $(touch /tmp/never)'
        with self.assertRaisesRegex(self.obi.Obi_Exception, 'Invalid value'):
            self.obi.get_job_cmd(self.stage, table)


    def test_extension_without_mapping_is_refused(self):

        with self.assertRaisesRegex(self.obi.Obi_Exception, 'built into its production library prodlib'):
            self.load([{'level': 1, 'sources': [self.extension_source('prodlib/qrpglesrc/ord001.rpgle.pgm', 'prodlib', 'prodlib')]}])


    def test_db_deployment_property_cant_be_sent(self):

        source = self.source('proddta/qddssrc/items.pf.file')
        source['variables'][db_objects.C_PROPERTY] = db_objects.C_DEPLOYED
        self.assertNotIn(db_objects.C_PROPERTY, self.load([{'level': 1, 'sources': [source]}]).deploy_objects[0].properties)


    def test_refused_compile_lists(self):

        path = 'prodlib/qrpglesrc/ord001.rpgle.pgm'

        def changed(**variables):
            source = self.source(path, cmds=[])
            source['variables'].update(variables)
            return source

        secret = os.path.join(self.build_dir, 'secret.json')
        with open(secret, 'w') as f:
            f.write('{}')

        # A link in the build directory to another file
        link = self.source('prodlib/qrpglesrc/link.rpgle.pgm')
        os.remove(link['absolute_path'])
        os.symlink(secret, link['absolute_path'])

        for source, message in [
            (self.source(path, status='failed'), "aren't built"),
            (self.source(path, status=None), "aren't built"),
            (self.source('prodlib/qcpysrc/ord_h.rpgle.cpy'), 'no object to deploy'),
            (changed(OBJ_NAME='ORD) CMD(X'), 'Invalid value'),
            (changed(SRC_TYPE='pgm)'), 'Invalid value'),
            (changed(TARGET_LIB="a'b", TARGET_LIBS=[]), 'Invalid value'),
            (changed(TARGET_LIB='prodlib'), 'built into its production library'),
            (self.source(path, absolute_path=secret), 'Invalid path'),
            (self.source(path, source='../' + path), 'Invalid path'),
            (link, 'Invalid path'),
        ]:
            with self.subTest(message=message, source=source['source']):
                meta_file = self.create([{'level': 1, 'sources': [source]}])
                with patch('builtins.print'), self.assertRaisesRegex(self.obi.Obi_Exception, message):
                    self.obi.load_objects_from_compile_list(meta_file, self.stage, self.action())
                self.assertEqual(len(meta_file.deploy_objects), 0)

        with self.assertRaisesRegex(self.obi.Obi_Exception, 'no compile list'):
            self.load(None)


    def test_deployment(self):

        meta_file = self.load(self.compile_list())
        self.obi.perform_deployment(meta_file, self.stage, self.action())

        lib = meta_file.remote_deploy_lib
        self.assertEqual(self.commands[:3], [
            f"CRTSAVF {lib}/#prodlib",
            f"CLRSAVF {lib}/#prodlib",
            f"CPYFRMSTMF FROMSTMF('{meta_file.meta_dir}/#prodlib.file') TOMBR('/qsys.lib/{lib}.lib/#prodlib.file') MBROPT(*REPLACE)",
        ])

        # In the order of the levels
        table, pf, lf, pgm, function = self.commands[3:]
        self.assertIn('RUNSQLSTM', table)
        self.assertIn('CHGPF FILE(proddta/$items)', pf)
        self.assertIn('CRTLF FILE(proddta/items1)', lf)
        self.assertEqual(pgm, f"RSTOBJ OBJ($ord001) SAVLIB(#prodlib) DEV(*SAVF) OBJTYPE(*pgm) SAVF({lib}/#prodlib) MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB(prodlib)")
        self.assertIn('OBJTYPE(*srvpgm)', function)

        # Build libraries are replaced, SET_LIBL isn't run
        self.assertTrue(table.startswith("liblist -a proddta 2> /dev/null; liblist -a qgpl 2> /dev/null; cl -v 'CHGJOB CCSID(273)'; "), table)
        self.assertFalse([cmd for cmd in self.commands if 'never' in cmd])

        # The original source stays
        for directory, lib_name in [('src', '#PRODDTA'), ('deploy', 'proddta')]:
            with open(os.path.join(meta_file.meta_dir, directory, 'proddta/qsqlsrc/orders.sqltable.file')) as f:
                self.assertEqual(f.read(), f"CREATE OR REPLACE TABLE {lib_name}/ORDERS (ID INT); -- not #proddta2")

        self.assertEqual({obj.deploy_status for obj in meta_file.deploy_objects}, {Obj_Status.FINISHED})


    def test_library_mapping_of_the_stage(self):

        self.stage.lib_replacement_necessary = True
        self.stage.lib_mapping = {'proddta': 'testdta'}

        meta_file = self.load(self.compile_list())
        self.obi.perform_deployment(meta_file, self.stage, self.action())

        self.assertIn('CHGPF FILE(testdta/$items)', self.commands[4])
        self.assertIn('liblist -a testdta ', self.commands[4])
        self.assertTrue(self.commands[6].endswith('RSTLIB(prodlib)'))


    def test_continue_after_an_error(self):

        meta_file = self.load(self.compile_list())
        self.fail_on = 'CRTLF'

        with self.assertRaises(RuntimeError):
            self.obi.perform_deployment(meta_file, self.stage, self.action())

        self.assertEqual([obj.deploy_status.value for obj in meta_file.deploy_objects], ['finished', 'finished', 'failed', 'new', 'new'])

        self.fail_on = None
        self.commands.clear()
        self.obi.perform_deployment(meta_file, self.stage, self.action())

        self.assertEqual(len(self.commands), 3 + 3)
        self.assertEqual({obj.deploy_status for obj in meta_file.deploy_objects}, {Obj_Status.FINISHED})


    def test_excluded_objects_and_changed_properties(self):

        meta_file = self.load(self.compile_list())
        for obj in meta_file.deploy_objects:
            obj.ready = obj.name == '$items'

        self.obi.perform_deployment(meta_file, self.stage, self.action())
        self.assertEqual(len(self.commands), 1)

        # Properties can be edited on the deployment page
        for name, value in [('LIBL', ["x'; rm -rf"]), ('JOB_CCSID', '273); X(')]:
            obj = next(obj for obj in meta_file.deploy_objects if obj.name == '$items')
            before = dict(obj.properties)
            obj.properties[name] = value
            obj.deploy_status = Obj_Status.NEW
            with self.subTest(name=name), self.assertRaises(self.obi.Obi_Exception):
                self.obi.perform_deployment(meta_file, self.stage, self.action())
            obj.properties = before


    def run_in_shell(self, cmd: str, fail_on: str='nothing') -> list:
        """Runs the PASE command with a `cl` which only writes down its parameters"""

        bin_dir = os.path.join(self.build_dir, 'bin')
        os.makedirs(bin_dir, exist_ok=True)
        log = os.path.join(self.build_dir, 'cl.log')
        for name, script in [('cl', f'#!/bin/bash\nprintf "%s\\n" "$2" >> "{log}"\n[[ "$2" != *{fail_on}* ]]\n'), ('liblist', '#!/bin/bash\n')]:
            with open(os.path.join(bin_dir, name), 'w') as f:
                f.write(script)
            os.chmod(os.path.join(bin_dir, name), stat.S_IRWXU)

        open(log, 'w').close()
        subprocess.run(['/bin/bash', '-c', cmd], env={'PATH': f"{bin_dir}:{os.environ['PATH']}"})
        with open(log) as f:
            return f.read().splitlines()


    def test_names_reach_cl_unchanged(self):

        meta_file = self.load(self.compile_list())
        self.obi.perform_deployment(meta_file, self.stage, self.action())
        source = os.path.realpath(os.path.join(meta_file.meta_dir, 'src/proddta/qddssrc/$items.pf.file'))

        self.assertEqual(self.run_in_shell(self.commands[4]), [
            'CHGJOB CCSID(273)',
            'CRTSRCPF FILE(QTEMP/QSRC) RCDLEN(112)',
            f"CPYFRMSTMF FROMSTMF('{source}') TOMBR('/QSYS.LIB/QTEMP.LIB/QSRC.FILE/$items.MBR') MBROPT(*REPLACE)",
            'CRTPF FILE(proddta/$items) SRCFILE(QTEMP/QSRC) OPTION(*EVENTF)',
            'CHGPF FILE(proddta/$items) SRCFILE(QTEMP/QSRC)',
        ])

        # The logical file isn't deleted if its source can't be copied
        self.assertFalse([cmd for cmd in self.run_in_shell(self.commands[5], fail_on='CPYFRMSTMF') if 'DLTF' in cmd])


    def test_steps_of_the_workflow(self):
        """All script steps in the order of the stages"""

        meta_file = self.create(self.compile_list())
        mapping = {step['processing_step']: step for step in read_json('etc', 'examples', 'default_step_action.json') + self.workflow['step_action']}

        with patch('builtins.print'):
            for stage in self.workflow['stages']:
                for step in stage.get('processing_steps', []):
                    if mapping[step]['environment'] != 'SCRIPT' or step == 'pre':
                        continue
                    script, function = mapping[step]['execute'].split('.')
                    getattr(load_example_script(script), function)(meta_file, self.stage, self.action(step))

        saved = [cmd for cmd in self.commands if cmd.startswith('SAVLIB')]
        self.assertIn('SAVLIB LIB(#prodlib)', saved[0])
        self.assertIn('SELECT( (*INCLUDE $ord001 *pgm) (*INCLUDE ordfnc *SRVPGM))', saved[0])
        self.assertEqual([cmd.split()[1] for cmd in saved[1:]], ['LIB(proddta)', 'LIB(prodlib)'])
        self.assertEqual({obj.deploy_status for obj in meta_file.deploy_objects}, {Obj_Status.FINISHED})
