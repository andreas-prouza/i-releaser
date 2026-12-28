"""
The example scripts of a deployment, run one after the other as in the template workflow deploy_2_test
(docs/bugfixes/example-deployment-save-files.md, docs/bugfixes/sql-functions-not-restored.md,
docs/bugfixes/example-deployment-replaces-table-data.md, docs/bugfixes/example-deployment-two-production-libraries.md,
docs/bugfixes/missing-objects-not-noticed.md).

The commands aren't run: `Systems` keeps the save files and the directories of the build and the target system.
"""
import importlib.util, json, os, posixpath, re
from types import SimpleNamespace

import pytest

# Before meta_file (circular import)
from modules import deploy_version  # noqa: F401
from modules import deploy_action as da, deploy_object as do, ibm_i_commands, run_history, stages as s
from modules.cmd_status import Status as Cmd_Status


ROOT_DIR = os.path.realpath(f"{os.path.dirname(__file__)}/..")

META_DIR = '/i-releaser/meta/test/2026-12-27/42'
SCRIPTS = ['save_objects', 'transfer', 'target_prepare', 'backup_old_objects', 'target_deployment']
OBJECT_TYPES = {'pgm', 'srvpgm', 'file', 'dtaara'}


def read_json(*path):
    with open(os.path.join(ROOT_DIR, *path)) as f:
        return json.load(f)


def load_example_script(name: str):
    spec = importlib.util.spec_from_file_location(f"example_{name}", os.path.join(ROOT_DIR, 'scripts', 'examples', f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module



class Systems:
    """What the commands do with the save files, on `local` and on the host of the stage"""


    def __init__(self, existing_files: tuple=(), check_error: str|None=None, not_built: tuple=(), build_error: str|None=None):
        self.not_built = not_built            # ('lib/name', type) which SAVE doesn't find
        self.build_error = build_error        # stderr of a check of SAVE which couldn't be done
        self.existing_files = existing_files  # (system, 'lib/file')
        self.check_error = check_error        # stderr of a check which couldn't be done
        self.cleared = []        # (system, 'lib/file')
        self.directories = {('local', META_DIR), ('test400', '/home/deploy/target')}
        self.stream_files = {}   # (system, path): content of a save file
        self.save_files = {}     # (system, 'lib/savf'): (kind, library, [(name, type)])
        self.restored = {}       # library: (kind, [(name, type)])
        self.commands = []


    def run(self, stage, action) -> None:

        cmd = action.cmd
        remote = action.environment == da.Command_Type.QSYS and ibm_i_commands.IBM_i_commands.is_execute_remote(stage, action)
        system = stage.host if remote else 'local'
        self.commands.append(cmd)

        if cmd.startswith('CHKOBJ'):
            file, obj_type = re.fullmatch(r"CHKOBJ OBJ\((\S+)\) OBJTYPE\(\*(\S+)\)", cmd).groups()
            assert not action.check_error, 'a missing object must not end the step'
            assert obj_type.lower() in OBJECT_TYPES
            if stage.name == 'SAVE':  # The objects which have been built
                error = self.build_error
                exists = error is None and (file, obj_type.lower()) not in self.not_built
            else:
                error = self.check_error
                exists = error is None and (system, file) in self.existing_files
            not_found = f"CPF9801: Object {file.split('/')[1]} in library {file.split('/')[0]} not found.\n"
            stderr = '' if exists else not_found if error is None else error
            action.status = Cmd_Status.FINISHED if exists else Cmd_Status.FAILED
            action.run_history.append(run_history.Run_History(status=action.status, stdout='', stderr=stderr))

        elif cmd.startswith('CLRPFM'):
            file = cmd.split()[1]
            assert not any(c.startswith(f"SAVLIB LIB({file.split('/')[0]})") for c in self.commands), 'cleared after it has been saved'
            self.cleared.append((system, file))

        elif cmd.startswith('SAVLIB'):
            assert lib_of(cmd) not in [lib_of(c) for c in self.commands[:-1] if c.startswith('SAVLIB') and stage.name == 'SAVE'], 'the save file is overwritten'
            lib, savf, select = re.fullmatch(r"SAVLIB LIB\((\S+)\) DEV\(\*SAVF\) SAVF\((\S+)\) CLEAR\(\*ALL\) SELECT\((.*)\) DTACPR\(\*HIGH\)", cmd).groups()
            self.save_files[system, savf] = ('old' if stage.name == 'BACKUP' else 'new', lib, self.get_objects(select))

        elif cmd.startswith('CPYTOSTMF'):
            savf, path = re.search(r"FROMMBR\('/qsys\.lib/(\S+)\.file'\) TOSTMF\('(\S+)'\)", cmd).groups()
            assert (system, posixpath.dirname(path)) in self.directories, f"{path} on {system}: the directory doesn't exist"
            self.stream_files[system, path] = self.save_files[system, savf.replace('.lib/', '/')]

        elif cmd.startswith('CPYFRMSTMF'):
            path, savf = re.search(r"FROMSTMF\('(\S+)'\) TOMBR\('/qsys\.lib/(\S+)\.file'\)", cmd).groups()
            assert (system, path) in self.stream_files, f"{path} doesn't exist on {system}"
            self.save_files[system, savf.replace('.lib/', '/')] = self.stream_files[system, path]

        elif cmd.startswith('scp'):
            source, host, target = re.fullmatch(r"scp -o BatchMode=yes -rp (\S+) (\S+):(\S+)", cmd).groups()
            assert (host, target) in self.directories
            copy = posixpath.join(target, posixpath.basename(source))
            self.directories.add((host, copy))
            for (file_system, path), content in list(self.stream_files.items()):
                if file_system == 'local' and path.startswith(f"{source}/"):
                    self.stream_files[host, copy + path[len(source):]] = content

        elif cmd.startswith('RSTLIB'):
            lib, savf, select, to_lib = re.fullmatch(r"RSTLIB SAVLIB\((\S+)\) DEV\(\*SAVF\) SAVF\((\S+)\) SELECT\((.*)\) MBROPT\(\*ALL\) ALWOBJDIF\(\*ALL\) RSTLIB\((\S+)\)", cmd).groups()
            kind, saved_lib, saved = self.save_files[system, savf]
            objects = self.get_objects(select)
            assert lib == saved_lib
            assert set(objects) <= set(saved), 'not in the save file'
            self.restored[to_lib] = (kind, self.restored.get(to_lib, (kind, []))[1] + objects)


    @staticmethod
    def get_objects(select: str) -> list[tuple[str, str]]:
        objects = [(name, obj_type.lower()) for name, obj_type in re.findall(r"\(\*INCLUDE (\S+) \*(\S+)\)", select)]
        assert len(objects) == len(set(objects)), select
        assert objects and {obj_type for _, obj_type in objects} <= OBJECT_TYPES, select
        return objects



def lib_of(cmd: str) -> str:
    return re.search(r'LIB\((\S+)\)', cmd).group(1)



def deploy(monkeypatch, objects: list[tuple], systems: Systems|None=None, **stage_values) -> Systems:
    """
    Runs the scripts of the stages SAVE to DEPLOY of the template workflow.

    Args:
        objects: (library, production library, name, attribute, type)
        stage_values: instead of the values of the template
    """

    systems = systems or Systems()
    monkeypatch.setattr(ibm_i_commands.IBM_i_commands, 'execute_action', lambda _, stage, action, continue_run=True: systems.run(stage, action))

    deploy_objects = do.Deploy_Object_List()
    for lib, prod_lib, name, attribute, obj_type in objects:
        deploy_objects.add_object(do.Deploy_Object(level=1, lib=lib, prod_lib=prod_lib, name=name, attribute=attribute, type=obj_type, properties={}))

    meta_file = SimpleNamespace(id=42, custom_data={}, meta_dir=META_DIR, deploy_objects=deploy_objects, save=lambda: None,
                                main_deploy_lib='d42', backup_deploy_lib='b42', remote_deploy_lib='r42')

    scripts = {name: load_example_script(name) for name in SCRIPTS}
    functions = {step['processing_step']: step['execute'].split('.') for step in read_json('etc', 'examples', 'default_step_action.json') if step['environment'] == 'SCRIPT'}

    for values in read_json('etc', 'examples', 'workflows', 'deploy_2_test.json')['stages']:
        if values['name'] not in ('SAVE', 'TRANSFER', 'BACKUP', 'DEPLOY'):
            continue
        values = {**values, 'lib_replacement_necessary': False, 'lib_mapping': {}, 'actions': None, **stage_values}
        stage = SimpleNamespace(**values)
        for step in values['processing_steps']:
            script, function = functions.get(step, (None, None))
            if script in scripts:
                action = SimpleNamespace(processing_step=step, check_error=True, run_in_new_job=False, sub_actions=da.Deploy_Action_List_list())
                getattr(scripts[script], function)(meta_file, stage, action)

    return systems



OBJECTS = [('prog', 'rpgle', 'pgm'), ('ordfnc', 'sqlfunc', 'obj'), ('ordnbr', 'dtaara', 'obj')]
RESTORED = [('prog', 'pgm'), ('ordfnc', 'srvpgm'), ('ordnbr', 'dtaara')]


@pytest.mark.parametrize('lib', ['devlib', 'prodlib'])
@pytest.mark.parametrize('remote', [True, False])
def test_new_objects_are_restored(monkeypatch, lib, remote):
    """
    From the target system and on the same system. The build library can have the name of the production library
    (on another system): the backup must not replace the new objects.
    """

    values = {} if remote else {'execute_remote': False}
    systems = deploy(monkeypatch, [(lib, 'prodlib', *obj) for obj in OBJECTS], **values)

    assert systems.restored == {'prodlib': ('new', RESTORED)}


def test_backup_is_in_the_directory_of_the_deployment(monkeypatch):

    systems = deploy(monkeypatch, [('devlib', 'prodlib', *OBJECTS[0])])

    assert systems.stream_files['test400', '/home/deploy/target/42/backup-prodlib.file'][0] == 'old'
    assert systems.stream_files['test400', '/home/deploy/target/42/devlib.file'][0] == 'new'


def test_only_the_directory_of_the_deployment_is_transferred(monkeypatch):

    systems = deploy(monkeypatch, [('devlib', 'prodlib', *OBJECTS[0])])

    assert [cmd for cmd in systems.commands if cmd.startswith('scp')] == [f"scp -o BatchMode=yes -rp {META_DIR} test400:/home/deploy/target"]


def test_build_library_for_two_production_libraries(monkeypatch):
    """One save file, each object goes into its production library, one object into both"""

    systems = deploy(monkeypatch, [
        ('devlib', 'prodlib', *OBJECTS[0]),
        ('devlib', 'prodsrv', *OBJECTS[1]),
        ('devlib', 'prodlib', *OBJECTS[2]),
        ('devlib', 'prodsrv', *OBJECTS[2]),
    ])

    assert systems.restored == {'prodlib': ('new', [RESTORED[0], RESTORED[2]]), 'prodsrv': ('new', [RESTORED[1], RESTORED[2]])}


def test_two_build_libraries_for_a_production_library(monkeypatch):
    """Only the objects of a build library are saved from it"""

    systems = deploy(monkeypatch, [('devlib', 'prodlib', *OBJECTS[0]), ('devsrv', 'prodlib', *OBJECTS[1])])

    assert systems.restored == {'prodlib': ('new', RESTORED[:2])}
    assert [cmd for cmd in systems.commands if cmd.startswith('SAVLIB LIB(devlib)')][0].count('*INCLUDE') == 1


def test_table_of_the_db_deployment_doesnt_hide_the_same_object(monkeypatch):
    """The DB deployment replaces the table in one production library, the other library gets it from the save file"""

    from modules.db_deployment import objects as db_objects
    for name in ('is_db_deployment_object', 'check_deploy_object'):
        monkeypatch.setattr(db_objects, name, lambda meta_file, obj: obj.prod_lib == 'proddta')

    systems = deploy(monkeypatch, [('devlib', 'proddta', 'orders', 'pf', 'file'), ('devlib', 'testdta', 'orders', 'pf', 'file')])

    assert systems.restored == {'testdta': ('new', [('orders', 'file')])}


def test_library_with_tables_of_the_db_deployment_only(monkeypatch):
    """No save file is written for it, so none is read"""

    from modules.db_deployment import objects as db_objects
    monkeypatch.setattr(db_objects, 'is_db_deployment_object', lambda meta_file, obj: obj.name == 'orders')
    monkeypatch.setattr(db_objects, 'check_deploy_object', lambda meta_file, obj: obj.name == 'orders')

    systems = deploy(monkeypatch, [('devdta', 'proddta', 'orders', 'sqltable', 'file'), ('devlib', 'prodlib', *OBJECTS[0])])

    assert systems.restored == {'prodlib': ('new', RESTORED[:1])}


def test_missing_objects_are_named_before_anything_is_saved(monkeypatch):
    """SAVLIB and RSTLIB end without an error if an object doesn't exist"""

    systems = Systems(not_built=(('devlib/ordfnc', 'srvpgm'), ('devsrv/ordnbr', 'dtaara')))
    objects = [('devlib', 'prodlib', 'orders', 'pf', 'file'), *[('devlib', 'prodlib', *obj) for obj in OBJECTS[:2]], ('devsrv', 'prodsrv', *OBJECTS[2])]

    with pytest.raises(Exception, match=re.escape("don't exist: devlib/ordfnc (*SRVPGM), devsrv/ordnbr (*dtaara). ")):
        deploy(monkeypatch, objects, systems)

    assert systems.cleared == []
    assert systems.save_files == {}


def test_same_name_with_another_type_is_missing(monkeypatch):

    with pytest.raises(Exception, match=re.escape('devlib/prog (*pgm)')):
        deploy(monkeypatch, [('devlib', 'prodlib', *OBJECTS[0]), ('devlib', 'prodlib', 'prog', 'dtaara', 'obj')], Systems(not_built=(('devlib/prog', 'pgm'),)))


def test_failed_check_of_the_built_objects(monkeypatch):

    systems = Systems(build_error='CPF9820: Not authorized to use library DEVLIB.')

    with pytest.raises(Exception, match='The check if devlib/prog exists has failed: CPF9820'):
        deploy(monkeypatch, [('devlib', 'prodlib', *OBJECTS[0])], systems)

    assert systems.save_files == {}


def test_excluded_and_source_only_objects_are_not_checked(monkeypatch):

    init = do.Deploy_Object.__init__

    def new_init(self, *args, **kwargs):
        init(self, *args, **kwargs)
        self.ready = self.name != 'ordfnc'
        self.source_only = self.name == 'ordnbr'

    monkeypatch.setattr(do.Deploy_Object, '__init__', new_init)

    systems = deploy(monkeypatch, [('devlib', 'prodlib', *obj) for obj in OBJECTS], Systems(not_built=(('devlib/ordfnc', 'srvpgm'), ('devlib/ordnbr', 'dtaara'))))

    assert systems.restored == {'prodlib': ('new', RESTORED[:1])}


TABLES = [('devlib', 'prodlib', 'orders', 'pf', 'file'), ('devlib', 'prodlib', 'items', 'sqltable', 'file'), ('devlib', 'prodlib', *OBJECTS[0])]


@pytest.mark.parametrize('remote', [True, False])
def test_existing_physical_file_is_not_replaced(monkeypatch, remote):
    """RSTLIB would replace the rows of the production file. Nothing is restored, also not the other objects."""

    system = 'test400' if remote else 'local'
    systems = Systems(existing_files=((system, 'prodlib/orders'), (system, 'prodlib/items')))

    with pytest.raises(Exception, match='prodlib/orders, prodlib/items.*DB deployment'):
        deploy(monkeypatch, TABLES, systems, **({} if remote else {'execute_remote': False}))

    assert systems.restored == {}
    assert not any(cmd.startswith(('CPYFRMSTMF', 'RSTLIB')) for cmd in systems.commands)


def test_new_physical_file_is_restored_without_rows(monkeypatch):
    """The file exists on the build system, but not on the target system"""

    systems = deploy(monkeypatch, TABLES, Systems(existing_files=(('local', 'prodlib/orders'),)))

    assert systems.restored == {'prodlib': ('new', [('orders', 'file'), ('items', 'file'), ('prog', 'pgm')])}
    assert systems.cleared == [('local', 'devlib/orders'), ('local', 'devlib/items')]


def test_files_are_not_cleared_in_a_production_library(monkeypatch, capsys):
    """Build and production library have the same name: it can be the production file"""

    systems = deploy(monkeypatch, [('prodlib', 'prodlib', 'orders', 'pf', 'file'), ('devdta', 'proddta', 'items', 'pf', 'file')])

    assert systems.cleared == [('local', 'devdta/items')]
    assert 'prodlib/orders is NOT cleared' in capsys.readouterr().out


def test_files_are_only_cleared_with_clear_files(monkeypatch):
    assert deploy(monkeypatch, TABLES, clear_files=False).cleared == []


def test_library_mapping_is_checked(monkeypatch):
    """The library the file is restored into counts"""

    mapping = {'lib_replacement_necessary': True, 'lib_mapping': {'prodlib': 'testlib'}}

    systems = deploy(monkeypatch, TABLES, Systems(existing_files=(('test400', 'prodlib/orders'),)), **mapping)
    assert list(systems.restored) == ['testlib']

    with pytest.raises(Exception, match='testlib/orders'):
        deploy(monkeypatch, TABLES, Systems(existing_files=(('test400', 'testlib/orders'),)), **mapping)


def test_missing_library_has_no_file(monkeypatch):
    systems = deploy(monkeypatch, TABLES, Systems(check_error='CPF9810: Library PRODLIB not found.\n'))
    assert 'prodlib' in systems.restored


@pytest.mark.parametrize('error', ['ssh: connect to host test400 port 22: Connection refused', 'CPF9802: Not authorized to object ORDERS in PRODLIB.', ''])
def test_failed_check_is_not_a_missing_file(monkeypatch, error):

    systems = Systems(check_error=error)

    with pytest.raises(Exception, match=f"The check if prodlib/orders exists has failed: {re.escape(error)}"):
        deploy(monkeypatch, TABLES, systems)

    assert systems.restored == {}


def test_error_of_the_check_is_read_from_its_log_file(monkeypatch, tmp_path):
    """Saved output is stored in a file, the step only knows its address"""

    log = tmp_path / '1_stderr.log'
    log.write_text('CPF9801: Object ORDERS in library PRODLIB not found.')

    assert 'prodlib' in deploy(monkeypatch, TABLES, Systems(check_error=f"file://{log}")).restored


def test_excluded_physical_file_is_not_checked(monkeypatch):
    """Objects which aren't ready aren't restored"""

    monkeypatch.setattr(do.Deploy_Object, '__init__', _not_ready(do.Deploy_Object.__init__))

    systems = deploy(monkeypatch, TABLES, Systems(existing_files=(('test400', 'prodlib/orders'), ('test400', 'prodlib/items'))))

    assert systems.restored == {'prodlib': ('new', [('prog', 'pgm')])}


def _not_ready(init):

    def new_init(self, *args, **kwargs):
        init(self, *args, **kwargs)
        self.ready = self.type != 'file'

    return new_init


@pytest.mark.parametrize('execute_remote, remote_dir, expected', [
    (True, '/home/deploy/erp', '/home/deploy/erp/42'),
    (True, '/home/deploy/erp/', '/home/deploy/erp/42'),
    (True, None, META_DIR),
    (False, '/home/deploy/erp', META_DIR),
])
def test_directory_of_the_deployment(execute_remote, remote_dir, expected):

    stage = s.Stage(dict={'name': 'DEPLOY', 'execute_remote': execute_remote, 'remote_dir': remote_dir})
    assert ibm_i_commands.IBM_i_commands.get_deployment_dir(stage, META_DIR) == expected
