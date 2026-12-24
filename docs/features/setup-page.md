# Setup page

- **Status:** finished (2026-12-24; tested with `tests/test_setup_page.py`, `tests/test_web_browser_setup.py` and on IBM i)
- **Type:** feature
- **Priority:** P3 (proposal)
- **Source:** question of the maintainer, 2026-12-24: a setup wizard for the first login?
- **Depends on:** [First administrator in the setup script](first-admin-in-setup.md)


## Situation before

Checked 2026-12-24 with a new installation:

* `setup3.13.sh` copies the scripts and all four example workflows. All four are shown as startable, but `deploy_2_test` and `rollback_deployment` have sample values (`test400`, `/home/deploy/target`), which fail only when their stages run.
* `parallel_example` runs to `finished` without any change (`echo`, `sleep`, `ls`).
* `etc/notifications.json` is copied with active rules. A finished deployment is sent to the sample address of the template.
* Nothing in the web app shows what is still missing. The steps are in [installation.md](../installation.md).


## Goal

An administrator sees in the web app what is set up, what is missing and where to change it. It's a checklist which can always be opened, not a wizard which runs once: it reads the real state, so it also helps after an update or a move to another system.


## Requirements

1. A tab `Setup` in the administration (`/settings/setup`), permission `admin`. Each item has a status (`ok`, `open`, `warning`, `not checked`), a reason and a link to the page or document where it's changed. The state isn't stored.
2. **Users**
   * Warning if the sample user `myuser` still exists.
   * Hint if there is only one administrator: if that login is blocked, only the command line helps.
3. **Workflows**
   * Invalid files with their error.
   * Workflows which still have the sample values of their template (`host`, `build_dir`, `remote_dir`).
   * `C_DEFAULT_PROJECT` is the `default_project` of a workflow.
   * Create a [workflow from a template](#workflow-from-a-template).
4. **Checks**, only with the button `Run checks`:
   * `build_dir` of the stages exists and can be read.
   * The functions of the `SCRIPT` steps can be loaded.
   * SSH to each target host works, and `remote_dir` exists there.
5. **Operation:** the processing mode and state of the processing service, data retention, two-factor authentication of the administrator, and sample values in `etc/notifications.json`. Each with a link to its page or document; nothing is changed here.
6. **Test deployment:** a button creates a deployment of `parallel_example`, runs its first stage and opens the deployment page. It needs `start workflow` and `run`, and is only offered if the workflow exists.
7. As long as there is no deployment at all, the empty deployment list links to this page for administrators.
8. In a new installation, `setup3.13.sh` copies only `parallel_example` to `etc/workflows/`. The other examples are created on this page. Existing installations keep their workflows.


## Workflow from a template

1. The administrator chooses a template of `etc/examples/workflows/` and enters name, project, target host, `build_dir` and `remote_dir`. Only the fields which the template uses are shown. Each value counts for all stages which have the sample value in the template; `localhost` stays.
2. The page shows the resulting JSON. Stages, steps and commands are those of the template and can't be changed here.
3. The server builds the workflow again from the template and the values, checks it with `Workflow.validate_workflow` and writes `etc/workflows/{name}.json`. An existing file or workflow name is refused (`409`), never overwritten.
4. Warning if another workflow already uses the project: deployments of a project run in the order of their version, so an open test deployment would block the real ones. `parallel_example` and `deploy_2_test` both use `test`.

```mermaid
flowchart TD
    A[Choose a template, enter the values] --> B[Preview of the JSON]
    B --> C[POST with template name and values]
    C --> D{admin, and recent 2FA code if set up?}
    D -- no --> X[403]
    D -- yes --> E{Values valid,<br/>validate_workflow ok?}
    E -- no --> Y[422 with the reason]
    E -- yes --> F{Name or file exists?}
    F -- yes --> Z[409]
    F -- no --> G[Write etc/workflows/name.json]
    G --> H[Audit log: workflow_created]
```


## Security

* A stolen admin session must not get more than it has today. So the form takes neither commands nor steps nor scripts, only checked values.
* The values go into commands and paths, so they are checked strictly:
  * Host: a host name or an IP address, never starting with `-`. `ssh` would read it as an option (e.g. `-oProxyCommand=...`), and quoting doesn't prevent that.
  * Directories: absolute, only letters, digits and `. _ - /`, without `..`. `scripts/examples/transfer.py` puts `remote_dir` into the `scp` command without quoting.
  * Workflow name and project: letters, digits, `_` and `-`. The project is part of the path in `meta/`.
* The template is chosen by its name from the list of files, not by a path.
* A wrong target host would send the objects to another system. That's why creating needs a recent code of the two-factor authentication ([step-up](two-factor-authentication.md#step-up)), only works with a session (not with an API token) and is recorded in the audit log with all values.
* `Run checks` takes no host from the request, only those of the workflow files. The SSH check uses `BatchMode` and a short timeout.
* Loading a script runs its code outside of functions, as in a stage. So this happens only with the button, not when the page is opened.


## Acceptance criteria

- [x] Test: the page needs `admin`. (`test_only_for_administrators`)
- [x] Test: a new installation shows its open points; after they are corrected, the page shows `ok` without a restart (for files which are read again automatically). (`test_new_installation_shows_its_open_points_and_later_ok`)
- [x] Test: a workflow with the sample values of its template is reported, an adapted one isn't. (`test_problems_of_the_configuration`, `test_new_installation_shows_its_open_points_and_later_ok`, `test_sample_directories_alone_are_no_problem_if_they_exist`)
- [x] Test: opening the page starts no command and loads no script. (`test_checks_only_with_the_button_and_with_the_reason`)
- [x] Test: `Run checks` reports a missing directory, a missing function and a host which can't be reached, each with the reason. A host which doesn't answer doesn't block the page. (`test_checks_only_with_the_button_and_with_the_reason`, `test_a_host_without_answer_does_not_block_the_page`)
- [x] Test: a workflow from each template is valid and startable, and only differs from the template in the entered values. (`test_workflow_of_each_template_differs_only_in_the_values`)
- [x] Test: a new installation has only `parallel_example` in `etc/workflows/`; an update doesn't change the directory. (`test_new_installation_has_only_the_workflow_which_runs_without_changes`)
- [x] Test: invalid values (`-oProxyCommand=x`, `../x`, `a;b`) are refused and nothing is written; an existing file stays unchanged. (`test_invalid_values_are_refused`, `test_an_existing_workflow_is_never_changed`)
- [x] Test: creating a workflow without a recent code is refused; with it, the entry is in the audit log. (`test_creating_needs_a_recent_code_and_is_in_the_audit_log`)
- [x] Browser test: create a workflow from a template, start the test deployment. (`test_from_the_empty_list_to_the_test_deployment`)
- [x] Checked on IBM i (2026-12-24): the SSH check (login works, directory missing, unknown host, no answer), and the test deployment. The functions of the routes were called directly, not with a browser.
- [x] `README.md` (quick start), `docs/installation.md`, `docs/scripts.md` (says that a new installation has `deploy_vscode_build`), `docs/webapi.md` and `docs/permissions.md` (audit log) are updated.


## Non-goals

* A wizard with fixed steps which has to be finished
* Changing or deleting workflow files, their stages, steps and commands in the web app
* Editing or copying scripts in the web app: `setup3.13.sh` copies them
* Security settings in the web app ([decision of 2026-11-24](settings-in-web-app.md#decisions-2026-11-24))
* Editing `notifications.json`, `jira.json` and `db_deployment.json` in the web app
* The first administrator: [setup script](first-admin-in-setup.md)


## Notes for the implementation

* Reuse: `get_invalid_workflow_files`, `validate_workflow`, `scripts_loader.resolve`, the checks of [health.py](../../webapp/web_modules/health.py), `files.writeJson` with a lock (gunicorn runs several processes).
* The checks run as the user of the web app. If the processing service runs as another user, its access can be different; the page should say so.
* The web app keeps a script it has loaded: after a change of the script, the check needs a restart, like the stages.


## Decisions (2026-12-24)

1. The web app may write a new workflow file, but only from a template and only with the values of the form. This is an exception to the non-goal "Editing workflows in the web app" of [workflow file error isolation](workflow-file-error-isolation.md#non-goals), [admin pages](web-ui-admin-pages.md#non-goals) and [JSON schema](workflow-json-schema.md#non-goals), which stays for existing files.
2. A new installation gets only `parallel_example`, so no workflow with sample values can be started.
3. One value per field is enough, for all stages of the template: the templates have one target system. More of them are added in the file.


## Decisions of the implementation

* **Status:** `open` = something can't work (red), `warning` = it works, but should be changed, `not checked` = needs `Run checks`. A hint without need for action is `ok` with a text, e.g. data retention turned off or only one administrator. No two-factor authentication is a `warning`.
* **Sample values:** the sample target system of a template (`test400`) is a clear sign, then the sample directories are reported too. Without it, only a sample `build_dir` which doesn't exist is reported: `/home/deploy/target` is a usual name and may really be used.
* **Checks:** the functions of [hooks](../workflow.md#hooks) are checked too. Hosts are checked in parallel, each at most 12 seconds, and only one check runs at a time per process of the web app (`409`). `localhost` isn't checked with `ssh`. The results aren't stored.
* **Host in a workflow file:** `user@host` is checked too. A name which isn't valid (e.g. starts with `-`) is reported and never called.
* **File of a new workflow:** written under the lock `etc/workflows.lock` (two requests at the same time create one workflow), with the file permissions of the template.
* **Notifications:** the setup script doesn't copy the template anymore, and nothing is sent to its sample addresses ([bugfix](../bugfixes/sample-notifications-are-sent.md)). The page still shows a `warning` for a copy of an older version.
