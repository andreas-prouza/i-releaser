# [Unreleased]

* Example script `target_deployment.py`, **data loss**: the restore replaced physical files and SQL tables together with their data. Now they are only restored if they don't exist yet. Otherwise the step fails before anything is restored; use the [DB deployment](docs/db-deployment.md) for them ([details](docs/bugfixes/example-deployment-replaces-table-data.md))
* Example script `rollback.py`, **data loss**: the rollback restored everything in the backup, also objects which the original deployment hasn't deployed, and replaced physical files together with their current data. Now it only restores deployed objects and leaves out existing physical files, with a warning ([details](docs/bugfixes/rollback-restores-old-table-data.md))
* Example scripts `save_objects.py` and `target_deployment.py`: if a build library has objects for more than one production library, only the ones of the first library were deployed, but all had the status `restored` ([details](docs/bugfixes/example-deployment-two-production-libraries.md))
* Example script `save_objects.py`: an object which doesn't exist in the build library wasn't noticed, and had the status `restored`. Now `save` fails and names all missing objects before anything is saved ([details](docs/bugfixes/missing-objects-not-noticed.md))
* Scripts: `IBM_i_commands.object_exists` and `get_missing_objects` check if objects exist on the system of the stage ([how](docs/scripts.md#run-commands-from-a-script))
* Workflow: `clear_files: true` and `lib_replacement_necessary: false` of a stage had no effect, because scripts got them as text ([details](docs/bugfixes/stage-flags-stored-as-text.md))
* Workflow template `deploy_2_test`: it couldn't deploy, because the restore didn't find the save files. The transfer copied all deployments of the day, and the backup could replace the save file with the new objects ([details](docs/bugfixes/example-deployment-save-files.md))
* Example script `target_deployment.py`: SQL functions are restored as `*SRVPGM` ([details](docs/bugfixes/sql-functions-not-restored.md))
* A misspelled permission in `etc/user_permissions.json` stopped the start of the web app and made requests fail. Now the permissions loaded before stay valid, the log names the user and the value, and changes are refused until the file is corrected ([details](docs/bugfixes/invalid-permission-stops-web-app.md))
* Security: the CSV of the audit log can't contain formulas anymore, e.g. from the user name of a failed login ([details](docs/bugfixes/audit-csv-formulas.md))
* `/show_details/{project}/{version}` and the rollback of a deleted deployment say that it has been deleted, instead of an internal error ([details](docs/bugfixes/page-of-deleted-deployment.md))
* Processing service: if a job hangs and is ended, its running command is ended too. Before, e.g. a restore went on although the stage was `failed` and could be started again ([details](docs/bugfixes/hanging-job-leaves-command-running.md))
* Example script `rollback.py`: objects which the original deployment created from their source (tables, views, indexes, logical files of a VS Code build) were left out without a message. Now there are warnings, and the history and the event of the original name them ([details](docs/bugfixes/rollback-skips-source-objects-silently.md))
* Example script `build.py`: all git steps failed, because a constant was missing ([details](docs/bugfixes/build-template-git-steps-fail.md))
* Permissions page: a role written with other capital letters in `etc/user_permissions.json` blocked every change ([details](docs/bugfixes/role-names-case.md))
* `setup3.13.sh --admin` in the update of an installation older than 4.1.0: the audit entry of the administrator got lost, with an SQL error in the output ([details](docs/bugfixes/first-admin-audit-entry-lost.md))
* Workflow template `parallel_example`: its parallel stages can run at the same time ([details](docs/bugfixes/parallel-example-not-parallel.md))
* Docs: how to write the source of an SQL index, `CREATE OR REPLACE` doesn't exist for it ([details](docs/bugfixes/sql-index-create-or-replace.md))

## Before you update

* If you use the example scripts `save_objects.py`, `transfer.py`, `backup_old_objects.py`, `target_deployment.py`, `rollback.py` or `build.py` in `scripts/`: copy them again from `scripts/examples/`, all of them together. With `execute_remote`, they expect the files of the deployment in `remote_dir`, an absolute path of an existing directory
* **Copy `save_objects.py` before you run a deployment with `clear_files: true`:** the flag works now, and `save` empties the physical files in the build library. The old script also does this if the build library is the production library
* `save_objects.py` stops at objects which don't exist in the build library. Workflows which ran until now with such objects in their list fail: correct the list or exclude the objects
* `lib_replacement_necessary: false` works now: the objects of this stage go into the production library, also if it has a `lib_mapping`
* Own scripts: `stage_obj.clear_files` and `stage_obj.lib_replacement_necessary` are `True`, `False` or `None`, not the text `'true'`, `'false'` or `'null'`

# 4.3.0

* [Events of objects](docs/features/object-events.md): what happened to an object and when. Each saved status change (also `saving`, `restoring`, ...), `ready`, level and properties of an object are recorded with stage, step, user and time; approvals of the four-eyes check too. Scripts record their own events with `object_events.add` (e.g. a finding of a check for one object, [how](docs/scripts.md#events-of-objects)). The object dialog of the deployment page shows the timeline of the object, the new page `Events` all events with filters (object, `ORD*`, event, level, stage, user, time) and an export as CSV
* Web API v2: `GET /api/v2/object-events` and `GET /api/v2/deployments/{id}/objects/{object_id}/events` ([details](docs/webapi.md#events-of-objects)); MCP server: tool `list_object_events`
* Rollback: a rollback knows its original deployment (`meta_file.set_rollback_of`). The deployment page shows `Rolled back by …` and `Rollback of …`, the timeline of an object in the original shows its events in the rollback
* Template for a rollback: `scripts/examples/rollback.py` and the workflow `etc/examples/workflows/rollback_deployment.json` with the steps `rollback-get-objects` and `rollback-restore`. They restore the objects from the backup of the original deployment with `RSTLIB` ([how](docs/scripts.md#rollback), [details](docs/bugfixes/rollback-example-changes-original.md))
* Example scripts `save_objects.py` and `backup_old_objects.py`: an object with `$` in its name was saved and backed up as `\$NAME`, so it was missing in the save file ([details](docs/bugfixes/example-scripts-escape-dollar.md))
* Template for the deployment of a VS Code build (OBI): `scripts/examples/obi.py` and the workflow `etc/examples/workflows/deploy_vscode_build.json`. The objects come from the compile list which the OBI extension sends ([how](docs/scripts.md#deployment-of-a-vs-code-build))
* Data retention: the events of a removed deployment are removed with it; the archive contains them (`events.json`)
* [Cancel and delete in the deployment list](docs/features/web-ui-list-actions.md): select deployments and cancel or delete them together. Only finished or canceled deployments without a change for 6 months (`C_DELETE_MIN_AGE_MONTHS`, also in `Administration` → `Settings`) can be deleted, with the new permission `delete workflow`; the newest finished one of a project stays. Web API v2: `DELETE /api/v2/deployments/{id}`
* New installation: `setup3.13.sh` asks for the [first administrator](docs/permissions.md#first-administrator) (or `--admin USER`), so no file has to be edited before the first login. The templates have no sample user anymore. Without an administrator, the login page shows the command to add one
* [Setup page](docs/installation.md#setup-page) (`Administration` → `Setup`): what is set up, what is missing and where to change it; checks of directories, scripts and target systems (`ssh`); a new workflow from a template; a test deployment. New installations get only the workflow `parallel_example`, the others are templates there ([details](docs/features/setup-page.md))
* `setup3.13.sh` also runs in QSH: it didn't find Python there
* Notifications: installations which never set them up sent finished deployments and failed stages to the sample Teams address of the template, because `setup3.13.sh` copied it with its active rules. It isn't copied anymore, and nothing is sent to a sample address ([details](docs/bugfixes/sample-notifications-are-sent.md))
* Audit log: the unblock of a login on the command line records the user who runs the command, not `LOGNAME` (in QSH it can be another user)

## Before you update to 4.3.0

* Open `Administration` → `Setup` after the update: it warns if you still have the sample user `myuser` (with `admin`), sample values in a workflow or sample addresses in `etc/notifications.json`. If you don't use the notifications, delete this file: it doesn't come back with the next update
* Nobody has the new permission `delete workflow`, also not admins: grant it in `Administration` → `Permissions`
* The database update adds the table `object_events` and the column `meta_files.rollback_of`. Deployments made before keep their history, but have no events
* If you use the example scripts `save_objects.py` or `backup_old_objects.py` in `scripts/`: copy them again from `scripts/examples/` (objects with `$` in their name)
* An old `scripts/rollback.py` (the template until July 2026) changes the objects of the original deployment: they get the status of the rollback, and the rollback has no objects of its own. Replace it with `scripts/examples/rollback.py`, add the two steps of `etc/examples/default_step_action.json` to `etc/default_step_action.json` and adapt the workflow. Your own rollback script: call `meta_file.set_rollback_of(original)` to get the links and events

# 4.2.1

* DB deployment, **data loss**: a row could get the ID of a deleted row. Affected are tables with an identity column `GENERATED ALWAYS` which reuse deleted records, if rows were deleted and inserted between `db-prepare` and `db-cutover` ([details](docs/bugfixes/db-deployment-wrong-ids.md))
* DB deployment: `db-copy` failed with `Journal entry F/IT` if rows were inserted into a table with an identity column
* DB deployment: the old table stayed locked after the cut-over if a view depends on it, and jobs waited about 30 seconds for it
* DB deployment: the new table continues with the counter of the old table's identity column. Until now it continued after the highest existing ID, so IDs of deleted rows could be assigned a second time, and descending IDs or an increment other than 1 were restarted wrongly. Some IDs can be skipped, up to the `CACHE` size of the old table ([how it works](docs/db-deployment.md#identity-columns), [details](docs/bugfixes/db-deployment-identity-restart.md))
* DB deployment: `db-prepare` fails, before any data is copied, if an identity column of the new table is defined with `CYCLE`, changes the direction of its increment or doesn't allow the counter of the old table (`MINVALUE`/`MAXVALUE`). The cut-over checks the range again before the swap
* `docs/db-deployment-spike.py` also checks the counter of identity columns
* Template `etc/examples/db_deployment.json`: `*CURRENT` without a password, as the ODBC driver can reject `*CURRENT` as password

## Before you update to 4.2.1

* DB deployments which are between `db-prepare` and `db-cutover`, with a table with an identity column: prepare and copy the table again after the update. Wrong IDs which have been applied already aren't corrected
* DB deployment: if the new table has a higher `START WITH` than the old one, define `MINVALUE` too, otherwise `db-prepare` fails
* If `etc/db_deployment.json` contains `"password": "*CURRENT"` and the connection fails with `Password for user *CURRENT ... is not correct`, remove the password

# 4.2.0

* [MCP server](docs/mcp.md) for AI agents (Claude Code, VS Code) at `/mcp`: they read projects, deployments, logs of steps, objects and sources with an API token, and find a deployment by its ticket. Only reading tools. Off by default: `C_MCP_ENABLED = True` in `etc/settings.py` ([feature](docs/features/mcp-server.md))
* Web API v2: `GET /api/v2/deployments?search=` finds deployments by any value of their custom data (ticket, build package, branch), the commit, the project or the workflow ([details](docs/mcp.md#find-a-deployment-by-ticket)). The database update fills the search text of existing deployments
* Deployment page: objects which a deployment gets while its page is open (e.g. by a `SCRIPT` step) are shown with the live updates, not only after loading the page again ([details](docs/bugfixes/objects-added-later-not-shown.md))
* [Properties of objects](docs/features/object-properties-in-web-app.md) on the deployment page: the new column `Properties` shows them in a dialog. With the new permission `edit-current-workflow` (and a code of the two-factor authentication) they can be edited; `db_deployment` stays as the DB deployment has set it. A change makes an approval of the four-eyes check invalid
* The column `Target library` of the objects is now `Source library`: it's the library the object comes from
* [Details of objects](docs/features/object-details-in-web-app.md) in the dialog of an object: its library in each stage (`lib_mapping`), its source and the changes since its previous deployment, the steps which name it with their logs. The level of an object can be changed (`edit-current-workflow`)
* Deployment page: the sub-steps of every step can be [collapsed](docs/features/web-ui-collapse-sub-steps.md). They are collapsed by default, only the sub-steps where the stage is now (running or stopped) are open. The live updates keep what you opened or closed
* The deployment page shows the compile list (section `Compile list`, loaded when it's opened) and, in an opened step, its timeout, whether output on stderr fails it, new job and directory
* `fail_on_stderr: false` works also for steps run by the processing service: it was lost when a step was loaded from the database ([details](docs/bugfixes/fail-on-stderr-lost-when-loaded.md))
* Example scripts `save_objects.py` and `backup_old_objects.py`: SQL functions (`sqlfunc`) are saved as `*SRVPGM`. The objects of the DB deployment are left out again, and the backup selects only the objects of its library
* Security: an API token with the scope `read` could run a stage, cancel or create a deployment with `GET` on the actions of the Web API v1. Each route now declares whether it reads or writes; the scope `read` and the check of the origin go by that, not by the HTTP method. A read token can read with `POST` too (e.g. `/show_details/...`). An action with `GET` and a session answers `403` instead of `405` ([details](docs/bugfixes/token-scope-by-http-method.md))

## Before you update

* Custom routes (`webapp/custom/routes/`): declare whether each route reads or writes with `@route_kind.read` or `@route_kind.write` ([how](docs/scripts.md#read-or-write)). Without it the HTTP method decides for now, with a warning on the settings page; with the next major version such a route counts as `write`. A custom route which changes data with `GET` must be declared `@route_kind.write`: until then a read token can call it

* Nobody has the new permission `edit-current-workflow`. Properties go into commands (e.g. `SET_LIBL`): give it only to people who may run commands as the user of the steps
* Approvals of the four-eyes check for deployments whose objects have properties become invalid once and need to be given again

# 4.1.1

* Login over plain HTTP to another host with `C_COOKIE_SECURE = True`: the login page says why the login can't work, instead of showing the login page again without a message ([details](docs/bugfixes/secure-cookie-over-http-without-message.md))
* A session which had to set up the two-factor authentication stays on the setup page only as long as the policy requires it: a loosened `C_2FA_POLICY` counts after the restart, without a new login ([details](docs/bugfixes/2fa-setup-flag-outlives-policy.md))
* The template `etc/examples/settings.py` no longer turns on `C_2FA_POLICY = 'admins'`: `setup3.13.sh` copied it during the update to 4.1.0 into installations without `etc/settings.py` ([details](docs/bugfixes/2fa-policy-set-by-update.md))
* Unblock a login on the command line, if no admin can log in: `.venv/bin/python -m modules.db.login_failure_data unblock <user>` ([details](docs/bugfixes/blocked-admin-locked-out.md))

## Before you update to 4.1.1

* If you updated to 4.1.0 and the login asks for two-factor authentication: `etc/settings.py` may have been created from the template with `C_2FA_POLICY = 'admins'`. Keep it (recommended) or change it

# 4.1.0

* [Scheduled runs](docs/processing-service.md#scheduled-runs): `Run at…` runs a stage at a later date and time (also `run_at` of the Web API), only in mode `service`. A run which would start more than `C_SCHEDULE_MAX_DELAY_MINUTES` late isn't run
* [Two-factor authentication](docs/permissions.md#two-factor-authentication) with an authenticator app (`C_2FA_POLICY`); actions like creating a token or changing permissions ask for a code
* [Four-eyes check](docs/permissions.md#four-eyes-check): stages with `four_eyes_check` run only after a second person has approved them; the permission `deploy` is gone
* [Web API v2](docs/webapi.md): resources under `/api/v2/` (e.g. `POST /api/v2/deployments/{id}/stages/{stage_id}/runs`), pages of deployments, the same error format everywhere, OpenAPI at `/docs`. v1 works as before, with the header `Deprecation: true`; it's removed in the next major version
* API tokens: several per user, each with a name, a scope (`read` or `write`) and an expiry (`C_TOKEN_MAX_DAYS`); admins can revoke them, removing a user deletes them; tokens of the format before 2026-10 show a warning. The tokens of `webapp/etc/keys.json` are taken over into the database at the start
* [Notifications](docs/features/notifications.md) by e-mail, Teams and Slack for the events of the deployments (`etc/notifications.json`, template in `etc/examples/`), with a test button in the administration. New hook event `approval_requested`
* [Audit log](docs/permissions.md#audit-log) of security events with its page `Administration` → `Audit`
* [Data retention](docs/features/data-retention.md): old deployments are removed (`C_RETENTION_DAYS`, off by default), log files are rotated at the start
* [Health check](docs/features/health-check.md) `GET /healthz` for monitoring
* [Start times](docs/features/start-times.md) of the web app and the processing service in the administration
* [Settings in the web app](docs/features/settings-in-web-app.md): `Administration` → `Settings` changes data retention, timeouts, parallel steps and jobs and the git branch names without restart (stored in `etc/app.json`, with a code of the two-factor authentication and in the audit log); the other settings are shown, those of the security on `Security`
* [JSON schemas](docs/workflow.md#check-the-files-in-the-editor) of the configuration files for the editor
* `Settings` is now `Administration` with the tabs `System` (was `General`), `Settings` (new, see above), `Processing`, `Permissions`, `Security` (new: API tokens, two-factor authentication, blocked logins) and `Audit`. `Permissions` is no longer an entry of the navigation (see [admin pages](docs/features/web-ui-admin-pages.md#decisions-2026-11-24)). The addresses stay `/settings/...`
* Fixes of the [review of 2026-11-23](docs/bugfixes/README.md#review-of-2026-11-23):
  * Login: a user is blocked after 2 wrong passwords in a row (`C_LOGIN_MAX_FAILURES`) until an admin unblocks it, so the IBM i doesn't disable the profile. Client addresses: `C_LOGIN_CLIENT_MAX_FAILURES`
  * Login doesn't block other requests; timeout `C_LOGIN_TIMEOUT_SECONDS`
  * Login only on the login page (`POST /login`); a login form of another site is refused
  * Logout only with the button (POST); a logout can't be undone by a running request; the session cookie ends with the browser
  * A queued or scheduled run checks the permission of its user when it starts
  * A finished deployment can't be canceled
  * A parallel sub-step of a script could stay `in process` although it had finished ([details](docs/bugfixes/sub-step-status-lost.md))
  * Deployment page: a step opened (or a stage selected) while the live updates refreshed the steps could be closed (or replaced) by the refresh ([details](docs/bugfixes/steps-panel-refresh-race.md))
* Core: a status only changes by an allowed transition, a deployment is loaded with a few queries, stages with `run_immediate` run after the run, `SCRIPT` steps only call functions of `scripts/` (loaded when used), invalid settings stop the start (see [core redesign](docs/features/core-redesign.md#progress))
* Removed: `itsdangerous`, `jsonschema` (not used), the example route `/custom_test` (now [docs/examples](docs/examples/custom-routes/test.py))
* [Glossary](docs/glossar.md) of the abbreviations and technical terms
* Development: the tests run in parallel (about 2 minutes), lint with `ruff` in CI, indentation 4 spaces (see [tests](docs/technik.md#tests))

## Before you update to 4.1.0

* `pip install -r requirements.txt`: new package `qrcode` (two-factor authentication), the versions are pinned now (except `pyodbc` of the IBM i packages)
* Login: a user is now blocked after 2 wrong passwords in a row (before: blocked for 15 minutes after 5) until an admin unblocks it (`Administration` → `Security` → `Blocked logins`). If you set `C_LOGIN_MAX_FAILURES`, keep it below `QMAXSIGN` of the IBM i
* Two-factor authentication is `optional` by default. Recommended: `C_2FA_POLICY = 'admins'` in `etc/settings.py`; each admin then sets it up at the next login (keep the recovery codes)
* **Plain HTTP: you can't log in without a change.** The default of `C_COOKIE_SECURE` (`webapp/etc/global_cfg.py`) is now `True`: the browser keeps the session cookie only over HTTPS and for `http://localhost` (SSH tunnel). If the web app is reached with plain HTTP from another host and `global_cfg.py` doesn't set it, set `C_COOKIE_SECURE = False` (better: use HTTPS). Since 4.1.1 the login page says so; with 4.1.0 it only shows the login page again
* `etc/logger_config.py` and `webapp/etc/logger_config.py`: copy the block with `log_rotation.rotate_at_start` from the files in `etc/examples/` and `webapp/etc/examples/`. Without it the log files aren't rotated
* An invalid value in `etc/settings.py` stops the start with a message (an unknown name is a warning in the log)
* Custom routes: a route with a path of the web app (e.g. `/login`) stops the start. Custom templates: logout only with `POST`, a link to `/logout` shows a page with the button
* API tokens of `webapp/etc/keys.json` keep working (also the OBI extension) and expire `C_TOKEN_MAX_DAYS` (365) days after their first use with 4.1.0
* Start the web app first, it updates the database (see [update](docs/installation.md#update))

# 4.0.0

* Store source file name in deploy-objects
* Add support to run sql scripts as deployment
* Add properties for deploy-objects
* Styles
* Bugfixes
* Store logs in meta_file dir to shrink db size
* Option to automatically run next stage
* Define editable fields in custom-data
* Auto refresh of the deployment page and the stage steps window
* Finish permission maintenance
* Workflow hooks: run scripts when a deployment or stage changes its status
* Jira integration: show deployments in Jira (Cloud: development panel, Data Center: issue links)
* Faster processing steps: no more piling up log handlers, less logging and fewer DB queries per step, DB indexes
* Log the duration (prepare, execute, save) of each processing step
* Database uses WAL mode: back up `var/app.sqlite-wal` and `var/app.sqlite-shm` together with `var/app.sqlite`
* Deployment history logs are stored again
* [Processing service](docs/processing-service.md): stages keep running if the web server ends
* Processing mode and processing service in the web app (see [processing service](docs/processing-service.md#set-up))
* [Start the processing service automatically](docs/processing-service.md#start-automatically) with the web app, and again after a crash. Only one service can run at the same time. `etc/web_settings.json` is renamed to `etc/app.json`
* [Reset the last finished stage](docs/workflow.md#reset-the-last-finished-stage)
* [DB deployment](docs/db-deployment.md): deploy changes of large tables with minimal downtime
* [Documentation](README.md#documentation) restructured
* Security hardening: sessions, API tokens, CSRF, CORS, permission checks, login limit (see [production checklist](docs/installation.md#production-checklist))
* Parallel stages don't overwrite each other, a stage can only be started once, stages without steps finish automatically (see [concepts](docs/concepts.md#running-a-stage))
* Steps: `fail_on_stderr`, `timeout_seconds`, correct exit code of `QSYS` steps, object commands are run (see [step actions](docs/workflow.md#step-actions))
* [Parallel steps](docs/workflow.md#parallel-steps)
* Workflows: [`create_fields`](docs/workflow.md#create-fields), one invalid workflow file doesn't stop the others
* [Compile list](docs/webapi.md#create-a-deployment): `compiles` of the OBI build list is stored beside the custom data, so large builds aren't rejected by its 64 KB limit. Scripts read it with [`meta_file.get_compile_list()`](docs/scripts.md#compile-list)
* [Backup of the database before updates](docs/installation.md#backups-before-updates)
* Web API: [consistent status codes and errors](docs/webapi.md#responses-and-errors)
* Local settings in `etc/settings.py` (see [configuration files](docs/installation.md#configuration-files))
* Web app: requests don't block each other
* [Tests](docs/technik.md#tests) in `tests/`, run on GitHub; browser tests with Playwright (development only)
* FastAPI 0.125, `starlette` 0.50 (see [FastAPI and pydantic](docs/technik.md#fastapi-and-pydantic))
* Web pages load no files from other servers any more; `/docs` uses a local Swagger UI, `/redoc` is turned off
* Web pages: names of objects, stages, users and commands with special characters (`'`, `<`, `->`, spaces, `.`, `#`) are shown as text and don't break pages. The permissions page saves them correctly
* Deployment page, objects: one row per object (the level is a column), `All ready` / `None ready` for the objects which match the filters in one request ([`set_objects_ready`](docs/webapi.md#steps-and-objects-v1)), switches which can't be used are disabled, no sideways scrolling
* `/api/save_permissions` keeps users and roles which are not sent; delete with `deleted_users` / `deleted_roles` (see [Web API](docs/webapi.md#users-and-permissions))
* Static files of the web app cleaned up (35 MB → 3 MB): Font Awesome, unused fonts, stylesheets and scripts removed; Bootstrap 5.3.9, bootstrap-table 1.28, SweetAlert2 11.26 (see [libraries](docs/technik.md#libraries-of-the-web-pages))
* New layout of the web app (see [layout](docs/features/web-ui-layout.md)): navigation which can be collapsed to its icons, dark mode (follows the browser, switch in the navigation), page headers with breadcrumb and status, new login and error page. `Configuration` is now `Settings`, `Object list` is `Objects`; the projects are only above the deployment list. Settings and logs are only in the navigation of administrators. After the login the page opens which was asked for
* New deployment page (see [deployment page](docs/features/web-ui-deployment-page.md)): a bar which says what the deployment waits for, the stages as flow with parallel branches, the steps of the selected stage on the page (closed, opened by itself at the latest error; filter, groups of parallel steps), logs in one dialog with Output and Errors, activity with actions and run logs. Buttons without permission are disabled with the reason
* Deployment page: [live updates](docs/features/web-ui-live-updates.md) without loading the page again (filters, open steps and dialogs stay); after a lost connection it connects again and shows `Reconnecting …`. `watch_state` has `parts`
* [Lists](docs/features/web-ui-lists.md): projects as tabs with their open deployments, `/project/{project}` can be shared, a column `Stage`, a click on a row opens the deployment. The object list finds every object (page by page from [`/api/deploy_objects`](docs/webapi.md#other-endpoints)), not only the newest 1,000. `Start workflow` with the fields of [`create_fields`](docs/workflow.md#create-fields)
* [Permissions page](docs/features/web-ui-permissions-page.md) of its own: a table per user and role, permissions from roles and higher levels shown, roles with permissions for workflows and stages, description and mail. A change of another session isn't overwritten (`version`, `409`), the last administrator can't be removed
* [Admin pages](docs/features/web-ui-admin-pages.md): settings as `General` and `Processing` (updated without loading the page, jobs with stage and duration), logs with filter by level and text and download, workflows with their stages as flow, `My account` with roles and permissions
* [Content-Security-Policy](docs/technik.md#content-security-policy) and security headers: the browser runs only script files of the web app
* Scripts of the web pages are files; helpers for custom templates: `app/api.js`, `app/dialogs.js`, `app/dom.js` (see [scripts of custom templates](docs/scripts.md#scripts-of-custom-templates)). An ended session is shown as such. Starting a workflow on the workflows page asks once
* A step is `in process` while it runs (the Web API showed it `new` until it had ended), also each step of a group of [parallel steps](docs/workflow.md#parallel-steps)
* A stage with `after_stages_finished` stays `new` until those stages are finished (it was `ready`, but couldn't be run). The Web API lists them in `waiting_for` (see [parallel branches](docs/concepts.md#parallel-branches))
* Removed: `deployment.py`, `stage_commands.json`, `flask_config.py`, `gen_commands.py`

## Before you update to 4.0.0

* Move your changes of `etc/constants.py` to `etc/settings.py`, then `git checkout etc/constants.py` and `git pull`
* Scripts: remove workarounds for `$` (e.g. `replace('$', '\\$')`), [commands](docs/workflow.md#commands) reach `cl` unchanged now
* Own clients: `POST`, `Authorization: Bearer` and the new [error format](docs/webapi.md#responses-and-errors)
* Generate new [API tokens](docs/permissions.md#api-tokens)
* Check the [production checklist](docs/installation.md#production-checklist) (log level, `C_COOKIE_SECURE`) and the [reverse proxy](docs/installation.md#reverse-proxy) (`ProxyPreserveHost On`)
* Custom templates: actions need `POST`; a `GET` like `http_getData('/api/start_workflow/...?...')` is rejected with `405`. Put their JavaScript into `webapp/static/custom/` (example and how to move an old template: [scripts of custom templates](docs/scripts.md#scripts-of-custom-templates))
* Custom templates: Font Awesome icons (`fa-...`) are gone, use [Bootstrap Icons](https://icons.getbootstrap.com) (`bi bi-...`). Don't load `sweetalert2.all.min.js` or `popper.min.js` yourself, `base.html` provides `Swal` and Bootstrap
* Own pages of custom routes (templates which extend `base.html`): `content` is not inside a `<form>` any more, `sidebar['projects']` and `sidebar['active']` are gone, set the entry of the navigation with the block `nav_active` (see [own pages](docs/scripts.md#own-pages)). Links don't need `?sidebar_active=` any more
* **Custom templates with inline scripts or `onclick` stop working** (Content-Security-Policy). Move their JavaScript into a file in `webapp/static/custom/`, and use `post_json` / `get_json` of `app/api.js` (or `fetch`) instead of `postData`, `http_post`, `http_get`, `http_getData`, which are removed with `web.deploy.js` (example and table: [scripts of custom templates](docs/scripts.md#scripts-of-custom-templates)). For the transition: `C_CSP_REPORT_ONLY = True` in `etc/settings.py`
* `etc/logger_config.py` and `webapp/etc/logger_config.py`: replace `if not Path.exists(LOG_DIR): os.makedirs(LOG_DIR)` by `os.makedirs(LOG_DIR, exist_ok=True)` (see [log directory](docs/bugfixes/log-dir-race.md))
* Start the web app first, it updates the database (see [update](docs/installation.md#update))
