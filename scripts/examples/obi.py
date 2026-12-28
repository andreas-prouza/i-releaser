"""
Deployment of a VS Code build, started from VS Code (OBI extension: `Start i-Releaser workflow` of the build summary).

Workflow: etc/examples/workflows/deploy_vscode_build.json, described in docs/scripts.md#deployment-of-a-vs-code-build.

The extension sends the compile list of the build. `load_objects_from_compile_list` creates the deploy objects from it,
`perform_deployment` deploys them level by level:
  * Programs, display files, ...: restored from the save files of save_objects.py
  * Files which must keep their data or depend on them (SOURCE_ONLY): created or changed from their source

What it expects:
  * i-Releaser runs on the system where OBI has built the objects, and this is also the target system.
  * The build libraries aren't the production libraries (TARGET_LIB_MAPPING of the OBI configuration).

The compile list comes from the user who starts the deployment, and its values go into commands and paths.
So they are checked, and shell commands of the list (e.g. SET_LIBL) are never run.
"""
from __future__ import annotations
import os
import re
import shlex
import shutil

from modules import ibm_i_commands, meta_file as mf, stages as s
from modules import deploy_action as da
from modules import deploy_object as do
from modules.db_deployment import objects as db_objects
from modules.object_status import Status as Obj_Status


# Not saved and restored, but created from their source: {attribute}.{type}
SOURCE_ONLY = ['pf.file', 'lf.file', 'sqltable.file', 'sqlview.file', 'sqlindex.file']

# As in save_objects.py
OBJECT_TYPE_MAP = {
    'sqlfunc.obj': 'srvpgm'
}

NAME = re.compile(r'[a-z$#@][a-z0-9$#@_.]{0,9}', re.IGNORECASE)
WORD = re.compile(r'[a-z0-9]+', re.IGNORECASE)
# A library in SET_LIBL (`global.cmds.add-lible` of the OBI configuration)
LIBLIST = re.compile(r'\bliblist\s+-a\s+([^\s;]+)')
SOURCE_PATH = re.compile(r'[\w$#@.\-]+(/[\w$#@.\-]+)*')



class Obi_Exception(Exception):
    pass



# ---------------------------------------------------------------------------
# Compile list -> deploy objects
# ---------------------------------------------------------------------------


def load_objects_from_compile_list(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    Creates the deploy objects from the compile list and copies their sources into the deployment (`src` in meta_dir).
    Running it again adds nothing twice.

    Raises:
        Obi_Exception: No compile list, a source which isn't built, an invalid value or no object to deploy
    """

    compiles = meta_file.get_compile_list()
    if not compiles:
        raise Obi_Exception("The deployment has no compile list. Start it from the build summary of the OBI extension.")

    sources = [(level['level'], source) for level in compiles for source in level['sources'] if not source.get('ignore')]

    # Objects which depend on them would be deployed without them
    not_built = [source['source'] for _, source in sources if source.get('status') != 'success']
    if not_built:
        raise Obi_Exception(f"{len(not_built)} sources aren't built successfully: {', '.join(not_built)}")

    # The extension leaves settings out which are the same for all sources, e.g. TARGET_LIB_MAPPING
    lib_mapping = {source['variables']['TARGET_LIB_ORIG']: source['variables']['TARGET_LIB'] for _, source in sources
                   if source['variables'].get('TARGET_LIB_ORIG')}

    # Everything is checked before the first object is added
    objects = []
    for level, source in sources:
        if source['source'].endswith('.cpy'):
            continue
        objects += [(obj, source) for obj in get_objects_of_source(level, source, lib_mapping)]

    if not objects:
        raise Obi_Exception("The compile list contains no object to deploy")

    existing = {_key(obj) for obj in meta_file.deploy_objects}

    for obj, source in objects:

        if _key(obj) in existing:
            continue
        existing.add(_key(obj))

        copy_source(meta_file, source)
        meta_file.add_deploy_object(obj)
        print(f"Level {obj.level}: {obj.lib}/{obj.name} ({obj.attribute}.{obj.type}) -> {obj.prod_lib}")

    meta_file.save()



def get_objects_of_source(level: int, source: dict, lib_mapping: dict) -> list[do.Deploy_Object]:
    """
    The objects of a source: one per library it has been built into (extended source processing), usually one

    Args:
        lib_mapping: Production library -> build library, used if the compile list has no TARGET_LIB_MAPPING
    """

    variables = source['variables']

    # The variables of the source can differ from the ones of its build commands. Only build commands have properties,
    # the others (e.g. CHGATR, CPYFRMSTMF) don't. Without any properties the variables of the source are used.
    cmds = [cmd for cmd in source.get('cmds', []) if not cmd.get('ignore') and cmd.get('status') == 'success']
    builds = [cmd['properties'] for cmd in cmds if cmd.get('properties')] or [{}]

    objects = []

    for build in builds:

        properties = {'TARGET_LIB_MAPPING': lib_mapping, **variables, **build}
        # Only the DB deployment sets it
        properties.pop(db_objects.C_PROPERTY, None)

        lib = properties.get('object_target_lib') or properties['TARGET_LIB']
        prod_lib = properties.get('object_target_lib_mapped_back')
        # The library of the source before the mapping. More exact than the mapping: two libraries can have the same build library
        if not prod_lib and lib == variables.get('TARGET_LIB'):
            prod_lib = variables.get('TARGET_LIB_ORIG')
        prod_lib = prod_lib or get_prod_lib(lib, properties)

        # A source can be built into more libraries than the ones it belongs to
        target_libs = properties.get('TARGET_LIBS')
        if isinstance(target_libs, str):
            target_libs = [target_libs]
        if target_libs and prod_lib.lower() not in [target_lib.lower() for target_lib in target_libs]:
            print(f"{source['source']}: {prod_lib} is not in TARGET_LIBS {target_libs}, skipped")
            continue

        name, attribute, obj_type = variables['OBJ_NAME'], variables['SRC_ATTR'], variables['SRC_TYPE']

        _check(NAME, lib, prod_lib, name)
        _check(WORD, attribute, obj_type)
        if type(level) is not int:
            raise Obi_Exception(f"Invalid level in the compile list: {level!r}")

        # The new objects are in production already: there is nothing to deploy, and the backup would save the new ones
        if lib.lower() == prod_lib.lower():
            raise Obi_Exception(f"{source['source']} is built into its production library {prod_lib}. Set TARGET_LIB_MAPPING in the OBI configuration.")

        objects.append(do.Deploy_Object(
            level=level, prod_lib=prod_lib, lib=lib, name=name, type=obj_type, attribute=attribute,
            source=source['source'],
            source_only=f"{attribute}.{obj_type}".lower() in SOURCE_ONLY,
            properties=properties
        ))

    return objects



def get_prod_lib(lib: str, properties: dict) -> str:
    """Production library of a build library, e.g. #prodlib -> prodlib. A library without mapping stays."""

    for prod_lib, build_lib in (properties.get('TARGET_LIB_MAPPING') or {}).items():
        if build_lib.lower() == lib.lower():
            return prod_lib

    return lib



def copy_source(meta_file: mf.Meta_File, source: dict) -> None:
    """
    Copies the source into the deployment: the build directory can change after the deployment has been started.
    Only files which are what they should be: `absolute_path` has to end with the name of the source (lib/file/name.attribute.type).
    """

    path = os.path.realpath(source['absolute_path'])
    file_name = f"{source['variables']['OBJ_NAME']}.{source['variables']['SRC_ATTR']}.{source['variables']['SRC_TYPE']}"

    _check(SOURCE_PATH, source['source'])
    if '..' in source['source'].split('/') \
            or not path.endswith(f"/{source['source']}") \
            or os.path.basename(path).lower() != file_name.lower():
        raise Obi_Exception(f"Invalid path of source {source['source']}: {source['absolute_path']}")

    destination = os.path.join(meta_file.meta_dir, 'src', source['source'])
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    shutil.copy2(path, destination)



def _key(obj: do.Deploy_Object) -> tuple:
    return (obj.prod_lib, obj.lib, obj.name, obj.type)



def _check(pattern: re.Pattern, *values) -> None:
    for value in values:
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise Obi_Exception(f"Invalid value in the compile list: {value!r}")



# ---------------------------------------------------------------------------
# Deployment
# ---------------------------------------------------------------------------


def perform_deployment(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """
    Deploys the objects in the order of their level. If one fails, the step fails: `Continue` goes on with this object.
    """

    create_from_source = {
        'pf.file': get_pf_cmd,
        'lf.file': get_lf_cmd,
        'sqltable.file': get_sql_cmd,
        'sqlview.file': get_sql_cmd,
        'sqlindex.file': get_sql_cmd
    }

    copy_save_files(meta_file, stage_obj, action)

    for obj in meta_file.deploy_objects.get_obj_list_sorted_by_level(ready=True):

        if obj.deploy_status == Obj_Status.FINISHED:
            continue

        # Replaced by the cut-over of the DB deployment (raises if that hasn't been done yet)
        if db_objects.check_deploy_object(meta_file, obj):
            obj.deploy_status = Obj_Status.FINISHED
            continue

        obj.deploy_status = Obj_Status.IN_RESTORE

        try:
            if obj.source_only:
                cmd = create_from_source[f"{obj.attribute}.{obj.type}"](meta_file, stage_obj, obj)
                run(meta_file, stage_obj, action, cmd, environment=da.Command_Type.PASE)
            else:
                run(meta_file, stage_obj, action, get_restore_cmd(meta_file, stage_obj, obj), run_in_new_job=True)

        except Exception:
            obj.deploy_status = Obj_Status.FAILED
            meta_file.save()
            raise

        obj.deploy_status = Obj_Status.FINISHED
        meta_file.save()

    meta_file.save()



def copy_save_files(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action) -> None:
    """Copies the save files of save_objects.py from the IFS into the remote deployment library"""

    libs = {obj.lib for obj in meta_file.deploy_objects
            if obj.ready and not obj.source_only and not db_objects.is_db_deployment_object(meta_file, obj)}

    for lib in sorted(libs):
        savf = f"{meta_file.remote_deploy_lib}/{lib}"
        run(meta_file, stage_obj, action, f"CRTSAVF {savf}", check_error=False)
        run(meta_file, stage_obj, action, f"CLRSAVF {savf}")
        run(meta_file, stage_obj, action, f"CPYFRMSTMF FROMSTMF('{meta_file.meta_dir}/{lib}.file') "
            f"TOMBR('/qsys.lib/{meta_file.remote_deploy_lib}.lib/{lib}.file') MBROPT(*REPLACE)", run_in_new_job=True)



def get_restore_cmd(meta_file: mf.Meta_File, stage_obj: s.Stage, obj: do.Deploy_Object) -> str:

    obj_type = OBJECT_TYPE_MAP.get(f"{obj.attribute}.{obj.type}", obj.type)
    if obj_type == 'obj':
        obj_type = obj.attribute

    return f"RSTOBJ OBJ({obj.name}) SAVLIB({obj.lib}) DEV(*SAVF) OBJTYPE(*{obj_type}) SAVF({meta_file.remote_deploy_lib}/{obj.lib}) " \
           f"MBROPT(*ALL) ALWOBJDIF(*ALL) RSTLIB({get_target_lib(stage_obj, obj.prod_lib)})"



def get_pf_cmd(meta_file: mf.Meta_File, stage_obj: s.Stage, obj: do.Deploy_Object) -> str:
    """Creates the file if it doesn't exist. CHGPF changes an existing one and keeps its data."""

    file = f"{get_target_lib(stage_obj, obj.prod_lib)}/{obj.name}"

    return get_dds_source_cmd(meta_file, stage_obj, obj) \
        + f"{cl(f'CRTPF FILE({file}) SRCFILE(QTEMP/QSRC) OPTION(*EVENTF)')} 2> /dev/null; " \
        + cl(f"CHGPF FILE({file}) SRCFILE(QTEMP/QSRC)")



def get_lf_cmd(meta_file: mf.Meta_File, stage_obj: s.Stage, obj: do.Deploy_Object) -> str:

    file = f"{get_target_lib(stage_obj, obj.prod_lib)}/{obj.name}"

    return get_dds_source_cmd(meta_file, stage_obj, obj) \
        + f"{cl(f'DLTF FILE({file})')} 2> /dev/null; " \
        + cl(f"CRTLF FILE({file}) SRCFILE(QTEMP/QSRC) OPTION(*EVENTF)")



def get_dds_source_cmd(meta_file: mf.Meta_File, stage_obj: s.Stage, obj: do.Deploy_Object) -> str:
    """
    Copies the DDS source into QTEMP/QSRC, as DDS can't be compiled from the IFS.
    All commands of an object run in one shell: QTEMP and the library list belong to its job.
    """

    source = db_objects.get_source_path(meta_file, obj)

    return get_job_cmd(stage_obj, obj) \
        + f"{cl('CRTSRCPF FILE(QTEMP/QSRC) RCDLEN(112)')} || exit 1; " \
        + cl(f"CPYFRMSTMF FROMSTMF('{source}') TOMBR('/QSYS.LIB/QTEMP.LIB/QSRC.FILE/{obj.name}.MBR') MBROPT(*REPLACE)") \
        + " || exit 1; "



def get_sql_cmd(meta_file: mf.Meta_File, stage_obj: s.Stage, obj: do.Deploy_Object) -> str:
    """
    Runs the SQL source, with the target library instead of the build library.
    The changed source is written to `deploy` in meta_dir: `src` keeps the original.
    """

    source = db_objects.get_source_path(meta_file, obj)
    target_lib = get_target_lib(stage_obj, obj.prod_lib)

    # Bytes, as the encoding of the source isn't known. Only the whole name: not #PRODLIB in #PRODLIB2
    lib_name = rb'(?<![\w$#@])' + re.escape(obj.lib.encode()) + rb'(?![\w$#@])'
    with open(source, 'rb') as f:
        content = re.sub(lib_name, lambda _: target_lib.encode(), f.read(), flags=re.IGNORECASE)

    destination = os.path.join(meta_file.meta_dir, 'deploy', obj.source)
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    # With the CCSID of the source
    shutil.copy2(source, destination)
    with open(destination, 'wb') as f:
        f.write(content)

    return get_job_cmd(stage_obj, obj) + cl(f"RUNSQLSTM SRCSTMF('{destination}') COMMIT(*NONE) ERRLVL(21)")



def get_job_cmd(stage_obj: s.Stage, obj: do.Deploy_Object) -> str:
    """
    Library list and CCSID of the build. The build libraries are replaced by the libraries of the target.
    SET_LIBL is a shell command written by the client: it's never run. Only the names of its libraries are used if the
    compile list has no LIBL (the extension leaves it out if it's the same for all sources).
    """

    properties = obj.properties or {}

    libl = properties.get('LIBL') or LIBLIST.findall(str(properties.get('SET_LIBL') or ''))
    if isinstance(libl, str):
        libl = [libl]

    libs = []
    for lib in libl:
        lib = str(lib).replace('$(TARGET_LIB)', obj.lib)
        _check(NAME, lib)
        lib = get_target_lib(stage_obj, get_prod_lib(lib, properties).lower())
        _check(NAME, lib)
        if lib not in libs:
            libs.append(lib)

    cmd = ''.join(f"liblist -a {shlex.quote(lib)} 2> /dev/null; " for lib in libs)

    ccsid = properties.get('JOB_CCSID')
    if ccsid:
        if not str(ccsid).isdecimal():
            raise Obi_Exception(f"Invalid JOB_CCSID of {obj.name}: {ccsid!r}")
        cmd += f"{cl(f'CHGJOB CCSID({ccsid})')}; "

    return cmd



def get_target_lib(stage_obj: s.Stage, prod_lib: str) -> str:
    """The production library or its replacement in this stage (`lib_mapping`)"""

    if stage_obj.lib_replacement_necessary:
        return stage_obj.lib_mapping.get(prod_lib, prod_lib)

    return prod_lib



def cl(cmd: str) -> str:
    """CL command for the PASE shell. Quoted, so $ and # in names stay as they are."""
    return f"cl -v {shlex.quote(cmd)}"



def run(meta_file: mf.Meta_File, stage_obj: s.Stage, action: da.Deploy_Action, cmd: str,
        environment: da.Command_Type=da.Command_Type.QSYS, check_error: bool|None=None, run_in_new_job: bool=False) -> None:
    """Runs a command as sub-step. Raises an exception if it fails and has the error check on."""

    sub_step = action.sub_actions.add_action(da.Deploy_Action(
        cmd=cmd,
        environment=environment,
        processing_step=action.processing_step,
        stage=stage_obj.name,
        run_in_new_job=run_in_new_job,
        check_error=action.check_error if check_error is None else check_error
    ))
    ibm_i_commands.IBM_i_commands(meta_file).execute_action(stage=stage_obj, action=sub_step)
