"""The git steps of the example script of the build (scripts/examples/build.py, docs/bugfixes/build-template-git-steps-fail.md)"""
import os, subprocess
from types import SimpleNamespace

import pytest

from etc import constants
# Before meta_file (circular import)
from modules import deploy_version  # noqa: F401
from modules import deploy_object as do
from modules.object_status import Status as Obj_Status
from test_rollback_example import load_example_script


RELEASE = 'release-1'


@pytest.fixture
def build():
    return load_example_script('build')


@pytest.fixture
def repository(tmp_path, monkeypatch):
    """A clone with the production branch and a release branch, both pushed. Without the git configuration of the user."""

    for name, value in {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
                        'GIT_COMMITTER_NAME': 'Test', 'GIT_COMMITTER_EMAIL': 'test@example.invalid'}.items():
        monkeypatch.setenv(name, value)

    production = constants.C_GIT_BRANCH_PRODUCTION
    directory = tmp_path / 'clone'
    git(tmp_path, 'init', '-q', '--bare', 'origin.git')
    git(tmp_path, 'clone', '-q', 'origin.git', 'clone')
    git(directory, 'checkout', '-q', '-b', production)
    (directory / 'source.txt').write_text('old\n')
    git(directory, 'add', '-A')
    git(directory, 'commit', '-q', '-m', 'first')
    git(directory, 'push', '-q', '-u', 'origin', production)
    git(directory, 'checkout', '-q', '-b', RELEASE)
    git(directory, 'push', '-q', '-u', 'origin', RELEASE)

    return directory


def git(directory, *args: str) -> str:
    result = subprocess.run(['git', *args], cwd=directory, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def parameters(directory) -> tuple:
    return SimpleNamespace(release_branch=RELEASE), SimpleNamespace(name='BUILD', build_dir=str(directory)), None


def test_changes_are_committed_and_pushed(build, repository):

    (repository / 'object.txt').write_text('built\n')

    build.git_save_changes(*parameters(repository))

    assert git(repository, 'log', '-1', '--format=%s', f'origin/{RELEASE}') == 'Save deployment changes'
    assert 'object.txt' in git(repository, 'ls-tree', '--name-only', f'origin/{RELEASE}')

    # Nothing has changed: no error and no empty commit
    build.git_save_changes(*parameters(repository))
    assert git(repository, 'rev-list', '--count', f'origin/{RELEASE}') == '2'


def test_repository_is_reset_to_the_release(build, repository):

    (repository / 'source.txt').write_text('changed\n')
    (repository / 'left.txt').write_text('left over\n')

    build.clean_current_commit(*parameters(repository))

    assert (repository / 'source.txt').read_text() == 'old\n'
    assert not (repository / 'left.txt').exists()
    assert git(repository, 'rev-parse', '--abbrev-ref', 'HEAD') == RELEASE


def test_release_is_merged_into_production(build, repository):

    (repository / 'object.txt').write_text('built\n')
    build.git_save_changes(*parameters(repository))

    build.merge_results(*parameters(repository))

    assert 'object.txt' in git(repository, 'ls-tree', '--name-only', f'origin/{constants.C_GIT_BRANCH_PRODUCTION}')


def test_output_which_is_not_utf_8(build, tmp_path):
    assert build.run_sys_cmd(['printf', r'M\374ller'], str(tmp_path)) == 'M\ufffdller'


def test_failed_command_is_an_error(build, tmp_path):
    with pytest.raises(Exception, match='not a git repository'):
        build.run_sys_cmd(['git', '-C', str(tmp_path), 'status'], str(tmp_path))


def test_status_of_compiled_objects(build, tmp_path, capsys):

    os.makedirs(tmp_path / 'build-output')
    (tmp_path / constants.C_COMPILED_OBJECT_LIST).write_text(
        'PRODLIB/ORD001.RPGLE.PGM|2026-12-27 10:00\r\n\nprodlib/other.rpgle.pgm|2026-12-27 10:00\nprodlib/invalid|x\n')

    objects = do.Deploy_Object_List()
    for name in ['ord001', 'ord002']:
        objects.append(do.Deploy_Object(level=1, prod_lib='prodlib', lib='devlib', name=name, type='pgm', attribute='rpgle', properties={}))
    saved = []

    build.update_compiled_object_status(SimpleNamespace(deploy_objects=objects, save=lambda: saved.append(True)), SimpleNamespace(build_dir=str(tmp_path)), None)

    assert {obj.name: obj.deploy_status == Obj_Status.FINISHED for obj in objects} == {'ord001': True, 'ord002': False}
    assert 'prodlib/other.rpgle.pgm has been built' in capsys.readouterr().out
    assert saved == [True]
