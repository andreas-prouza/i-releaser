# The example deployment doesn't find its save files

- **Status:** finished (2026-12-27)
- **Type:** bug (regression)
- **Priority:** P1
- **Found:** 2026-12-27, code review, reproduced with the commands of the scripts


## Current situation (before)

The workflow template `deploy_2_test` can't deploy anything, on the same system or on another one:

* `save_objects.py` writes the save files into the directory of the deployment (`meta/erp/2026-12-27/42/devlib.file`). `target_deployment.py` reads them from the directory above (`meta/erp/2026-12-27/devlib.file`), so `CPYFRMSTMF` fails. The cause is the commit `24d006c`: `os.path.dirname(...)` was right for the name of the meta file, but not for `meta_dir`.
* `transfer.py` copies the same parent directory: all deployments of the project of that day, with their logs.
* With `execute_remote` the `QSYS` commands run on the target system, but the restore and the backup use the path of the i-Releaser system. The transfer has copied the files into `remote_dir`.
* `backup_old_objects.py` copies the backup to `{production library}.file`, `save_objects.py` the new objects to `{build library}.file`. If both libraries have the same name (usual if they are on different systems), the backup replaces the new objects. With only the path corrected, the deployment would restore **the old objects without an error**.
* A library which only has tables of the DB deployment: `save_objects.py` writes no save file, `target_deployment.py` reads it anyway.
* `build.save_build_output` writes to the parent directory too.

The tests checked each script alone, so nobody noticed that they don't fit together. Installations with own scripts are only affected if they have these templates.


## Solution

```mermaid
flowchart LR
    S["save<br/>42/devlib.file"] -- "scp of 42" --> T["remote_dir/42/devlib.file"] --> R["perform-deployment<br/>RSTLIB"]
    B["backup-old-objects"] --> BF["remote_dir/42/backup-prodlib.file"]
```

* `IBM_i_commands.get_deployment_dir(stage, meta_dir)`: where the `QSYS` commands of a stage find the files of the deployment. `meta_dir`, or its copy `{remote_dir}/{version}` if the stage has `execute_remote` and `remote_dir`.
* `target_deployment.py` and `backup_old_objects.py` use it. `transfer.py` copies only `meta_dir`.
* The stream file of the backup is `backup-{library}.file`. The save file in the backup library keeps its name: the [rollback](rollback-example-changes-original.md) uses that one.
* `target_deployment.py` skips a library without objects to restore before its first command.


## Acceptance criteria

- [x] Test: the scripts of the template workflow run one after the other, with the files of both systems simulated: the new objects are restored, on the same and on another system, also if build and production library have the same name (`test_new_objects_are_restored`).
- [x] Test: the backup has its own file in the directory of the deployment (`test_backup_is_in_the_directory_of_the_deployment`).
- [x] Test: only the directory of the deployment is transferred (`test_only_the_directory_of_the_deployment_is_transferred`).
- [x] Test: a library which only has tables of the DB deployment (`test_library_with_tables_of_the_db_deployment_only`).
- [x] Check on IBM i: the workflow `deploy_2_test` with a target system (`execute_remote: true`), see below.


## Decisions

* `remote_dir` has to be an absolute path of an existing directory, because `CPYFRMSTMF` gets it too. Use one directory per project: the copy has the name of the version, which other projects can have too.
* `setup3.13.sh` doesn't overwrite scripts: installations which use the templates copy the four scripts by hand (see the changelog).


## Checked on IBM i (2026-12-27, 7.5)

The stages `START` to `DEPLOY` of the template, with a data area (`$` in the name), a program and an SQL function. The production library had old objects, the build library new ones:

| Case | Result |
|---|---|
| `execute_remote: true`, `scp` into `remote_dir` | New objects in the production library |
| The same, build and production library have the same name | New objects in the production library. The stream file of the backup contains the old ones. |
| `execute_remote: false` | New objects in the production library |

Different from the template:

* The target system was the same machine (`ssh` and `scp` to `localhost`, own `remote_dir`). Two separate systems haven't been checked.
* The restore ran with `ALWOBJDIF(*NONE)`. The scripts use `ALWOBJDIF(*ALL)`, which needs the special authority `*ALLOBJ` (otherwise `CPF370C`). The test user doesn't have it.
* The steps of the stage `BUILD` which need a git repository were left out, the object list was written by hand.
