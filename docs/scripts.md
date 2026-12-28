# Scripts and extensions

* [Your own steps (SCRIPT)](#your-own-steps-script)
* [Run commands from a script](#run-commands-from-a-script)
  * [Run commands in parallel](#run-commands-in-parallel)
* [Example scripts](#example-scripts)
  * [Deployment of a VS Code build](#deployment-of-a-vs-code-build)
  * [Rollback](#rollback)
* [Hooks](#hooks)
* [Web app extensions](#web-app-extensions)


## Your own steps (SCRIPT)

A `SCRIPT` step calls a Python function of a file in `scripts/`:

```python
# scripts/notify.py
import logging

from modules.meta_file import Meta_File
from modules.stages import Stage
from modules.deploy_action import Deploy_Action


def ticket_check(meta_file: Meta_File, stage_obj: Stage, action: Deploy_Action) -> None:

    ticket = (meta_file.custom_data or {}).get('ticket')
    if not ticket:
        raise Exception("No ticket in the custom data of the deployment")

    logging.info(f"Deployment {meta_file.project} {meta_file.deploy_version} for ticket {ticket}")
```

Map it to a processing step (`etc/default_step_action.json` or `step_action` of the workflow) and use the step in a stage:

```json
{"processing_step": "ticket_check", "environment": "SCRIPT", "execute": "notify.ticket_check", "check_error": true}
```

* The step fails if the function raises an exception.
* Its output (`print`, `logging`) and errors are stored with the step. `logging` entries below the log level of `etc/logger_config.py` and `webapp/etc/logger_config.py` are not stored.
* A file of `scripts/` is loaded when a step or hook uses it the first time (the processing service loads all at its start).
  **Restart the web app and the processing service after a change.** A file which can't be loaded only fails the steps and hooks which use it (the error is in the step and in the log).
* Only functions of files in `scripts/` can be called: `filename.function_name`, no other modules, no names starting with `_`.
* `scripts/` is not tracked by git: your scripts stay when you update i-Releaser.

Useful attributes:

| Object | Attributes |
|---|---|
| `meta_file` (the deployment) | `id`, `project`, `deploy_version`, `status`, `commit`, `release_branch`, `custom_data`, `meta_dir` (directory for files of this deployment), `main_deploy_lib`, `backup_deploy_lib`, `remote_deploy_lib`, `deploy_objects`, `workflow`, `save()`, `get_compile_list()` |
| `stage_obj` | `name`, `host`, `build_dir`, `remote_dir`, `execute_remote`, `processing_steps`, `lib_mapping` |
| `action` (the step) | `processing_step`, `check_error`, `sub_actions` |

### Compile list

`meta_file.get_compile_list()` returns the compile list the deployment was [created](webapi.md#create-a-deployment) with (`compiles` of an OBI build list), or `None`.

```python
for level in meta_file.get_compile_list() or []:
    for source in level['sources']:
        ...
```

* It's stored in `compile-list.json` in `meta_dir`. Deployments created before have it in `custom_data['compiles']`, `get_compile_list()` returns that too.
* Its values come from the user who created the deployment. Check them like custom data before you use them in commands or paths.


## Run commands from a script

A script can add sub-steps and run them. Each sub-step is shown with its own status and log on the deployment page.
This is how the example scripts work, e.g. one `CRTSAVF` per library:

```python
from modules import deploy_action as da
from modules import ibm_i_commands


def create_savfs(meta_file, stage_obj, action) -> None:

    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    for lib in meta_file.deploy_objects.get_lib_list_from_prod():

        sub_step = action.sub_actions.add_action(da.Deploy_Action(
            cmd=f"CRTSAVF {meta_file.main_deploy_lib}/{lib}",
            environment=da.Command_Type.QSYS,
            processing_step=action.processing_step,
            stage=stage_obj.name,
            check_error=action.check_error
        ))
        # Raises an exception if the sub-step fails and has the error check on
        cmd.execute_action(stage=stage_obj, action=sub_step)
```

The commands of sub-steps can use [placeholders](workflow.md#placeholders) too. If a script builds a command from custom data itself, it has to check or quote the values.

`QSYS` commands reach `cl` unchanged. Don't escape anything for the shell, e.g. `$` in object names.

`cmd.object_exists(stage_obj, action, 'PRODLIB/ORDERS', '*FILE')` checks with a sub-step if an object exists, on the system the `QSYS` commands of the stage run on. It raises an exception if that can't be found out (e.g. no connection).
`cmd.get_missing_objects(stage_obj, action, [('PRODLIB/ORDERS', '*FILE'), ...])` checks many objects in parallel and returns the ones which don't exist.

### Run commands in parallel

Sub-steps with `parallel` run at the same time as the sub-steps before them with the same `parallel_group`. The rules are the same as for [parallel steps](workflow.md#parallel-steps) of a stage.
E.g. all objects of a level at once, and the next level after that:

```python
from itertools import groupby

from modules import deploy_action as da
from modules import ibm_i_commands
from modules.object_status import Status as Obj_Status


def restore_objects(meta_file, stage_obj, action) -> None:

    cmd = ibm_i_commands.IBM_i_commands(meta_file)

    for level, objects in groupby(meta_file.deploy_objects.get_obj_list_sorted_by_level(), key=lambda obj: obj.level):

        objects = list(objects)

        for obj in objects:

            sub_step = action.sub_actions.add_action(da.Deploy_Action(
                cmd=f"RSTOBJ OBJ({obj.name}) SAVLIB({obj.lib}) DEV(*SAVF) SAVF({meta_file.remote_deploy_lib}/{obj.lib}) RSTLIB({obj.prod_lib})",
                environment=da.Command_Type.QSYS,
                processing_step=action.processing_step,
                stage=stage_obj.name,
                check_error=action.check_error,
                parallel_group=f"level-{level}",
                parallel=True
            ))
            cmd.execute_action(stage=stage_obj, action=sub_step)

        # Raises an exception if a sub-step failed and has the error check on
        cmd.wait_for_parallel_actions()

        for obj in objects:
            obj.deploy_status = Obj_Status.FINISHED

        meta_file.save()
```

* `execute_action` returns while the sub-step is still running. Everything which depends on its result has to come after `wait_for_parallel_actions()`.
* The failure of a sub-step isn't raised by its own `execute_action`. It's raised by the next one which has to wait, by `wait_for_parallel_actions()`, or at the end of the script: the script step fails in all three cases.
* The script step has ended when all of its sub-steps have ended, even if the script fails before.
* The sub-steps of a script don't affect the group of the stage, also if a script step itself runs in parallel. All parts of a script share the same group, no matter how many `IBM_i_commands` objects it creates.


### Events of objects

i-Releaser records when an object gets a status, is included or excluded, or gets another level or properties ([events of objects](features/object-events.md)). A script adds its own, e.g. what a check found:

```python
from modules import object_events

def check_file_changes(meta_file, stage_obj, action):
    for obj in meta_file.deploy_objects:
        ...
        if shorter:
            object_events.add(meta_file, obj, 'check_failed', stage=stage_obj, level='error', message=f"Column {column} gets shorter")
    # An event of the whole deployment: without an object
    object_events.add(meta_file, None, 'check_passed', stage=stage_obj, message='No column is removed or gets shorter')
```

| Parameter | |
|---|---|
| `obj` | An object of the deployment (with id: after `meta_file.add_deploy_object`), `None` for the deployment |
| `event` | Name: lower case letters, digits and `_`, at most 40 characters. Your own names appear in the filter of the page `Events` once they have been recorded |
| `stage` | The stage or its name; without it the stage which runs now (if it's a stage of this deployment) |
| `level` | `info` (default), `warning` or `error` |
| `message` | Text of the timeline, at most 2,000 characters (longer ones are cut) |
| `details` | Any JSON, at most 16 KB. No passwords or other secrets: every user who may read the deployment sees them |

The event is written at once, not with the next save of the deployment. An invalid name, level or details raise `object_events.Object_Event_Exception`: the step fails.


## Example scripts

`setup3.13.sh` copies them from `scripts/examples/` to `scripts/`. Their step actions are in `etc/examples/default_step_action.json`.
The workflows which use them are templates in `etc/examples/workflows/`: `Administration` → `Setup` creates your own [from them](installation.md#setup-page).
They are examples: check and adapt them to your system before you use them.

| Processing step | Function | What it does |
|---|---|---|
| `pre` | `pre.pre_cmd` | Only writes a log entry. Template for your own function. |
| `post` | Shell command | Only prints a text. Replace it with your own step. |
| `clean_current_commit` | `build.clean_current_commit` | Resets the repository in `build_dir` to the release branch of the deployment (`origin/{release branch}`) |
| `create_compile_script` | `build.create_compile_script` | Creates the release branch from the commit of the deployment and runs the build scripts `cleanup.sh`, `reset.sh` and `create_build_script.sh`, which your repository has to have in `make/scripts/` |
| `git_save_changes` | `build.git_save_changes` | Commits and pushes the build result |
| `load_object_list` | `build.load_object_list` | Imports the [object list](workflow.md#object-list) |
| `save-prepare` | `save_objects.init_save` | Creates the main deployment library and a save file per library |
| `save` | `save_objects.save_objects_to_savf` | Checks that all objects exist, saves them into the save files and copies these to the IFS. If an object is missing, the step fails before anything is saved ([details](bugfixes/missing-objects-not-noticed.md)). With `clear_files`, physical files are emptied in the build library before. Leaves out the tables of a [DB deployment](db-deployment.md). |
| `transfer` | `transfer.transfer_to_target` | Copies the directory of the deployment with `scp` into `remote_dir` on `host` (`{remote_dir}/{version}`) |
| `target-prepare` | `target_prepare.init_deployment` | Creates the backup and remote deployment libraries and save files on the target |
| `backup-old-objects` | `backup_old_objects.backup_objects_on_target` | Saves the objects which are going to be replaced into the backup library, with a copy `backup-{library}.file` in the directory of the deployment |
| `perform-deployment` | `target_deployment.restore_objects_on_target` | Restores the objects with `RSTLIB` from the save files in the directory of the deployment; with `execute_remote` from its copy in `remote_dir`. Leaves out the tables which have been replaced by a [DB deployment](db-deployment.md), and fails if its cut-over hasn't been done yet. `ALWOBJDIF(*ALL)` needs the special authority `*ALLOBJ`. Physical files (`pf`, `sqltable`) are only restored if they don't exist yet: the restore would replace their data. If one exists, nothing is restored and the step fails; use the DB deployment for it ([details](bugfixes/example-deployment-replaces-table-data.md)). |
| `rollback-get-objects` | `rollback.get_objects_from_origin` | [Rollback](#rollback): adds the deployed objects of the deployment in the custom data (`project`, `version`) as new objects of the rollback. The original isn't changed. |
| `rollback-restore` | `rollback.restore_objects` | [Rollback](#rollback): restores the objects which are ready from the backup save files of the original (`RSTLIB`). Existing physical files are left out |
| `db-prepare`, `db-copy`, `db-cutover`, `db-cleanup` | `db_deployment.*` | [DB deployment](db-deployment.md) |
| `load-objects-from-vscode` | `obi.load_objects_from_compile_list` | [VS Code build](#deployment-of-a-vs-code-build): creates the objects from the compile list which VS Code has sent. Step action in the workflow template |
| `perform-vscode-deployment` | `obi.perform_deployment` | [VS Code build](#deployment-of-a-vs-code-build): restores the objects or creates them from their source, level by level. Step action in the workflow template |
| `jira_successful` (optional) | `jira.report_stage` | [Jira integration](jira.md#as-a-processing-step) |

`jira.on_event` is a [hook](#hooks) for the Jira integration.

### Deployment of a VS Code build

The workflow `deploy_vscode_build` ([template](../etc/examples/workflows/deploy_vscode_build.json)) deploys what you have built with OBI in VS Code. The script is [`obi.py`](../scripts/examples/obi.py).

```mermaid
flowchart LR
    VS[VS Code: OBI build] -- compile list --> START[START<br/>create objects] --> SAVE[SAVE<br/>build libraries] --> BACKUP[BACKUP<br/>production libraries] --> DEPLOY[DEPLOY<br/>level by level] --> END
```

Set it up:

1. Copy `scripts/examples/obi.py` to `scripts/` (a new installation has it), and create the workflow from the template `deploy_vscode_build` in `Administration` → `Setup`, or copy `etc/examples/workflows/deploy_vscode_build.json` to `etc/workflows/`. If you give it another name, use it in step 2 too. Restart the web app and the processing service.
2. Enter i-Releaser in `.obi/etc/deployment.toml` of your source repository:

   ```toml
   [i-releaser]
   url = "https://my-ibmi:8080/"
   default-workflow = "deploy_vscode_build"
   workflows = ["deploy_vscode_build"]
   ```
3. Store your [API token](permissions.md#api-tokens) (scope `write`) in the deployment configuration of the OBI extension.
4. Build in VS Code and start the workflow in the build summary. Then run the stages `START`, `SAVE` (`BACKUP` follows by itself) and `DEPLOY` on the deployment page.

What becomes an object:

* Each source of the compile list which isn't ignored, except copybooks (`.cpy`). With extended source processing one object per library in `TARGET_LIBS`.
* The library comes from the build (`#prodlib`), the production library is the one before `TARGET_LIB_MAPPING` of the OBI configuration (`TARGET_LIB_ORIG` in the compile list, `prodlib`).
* `START` fails if a source isn't built successfully, or if it was built directly into its production library.

How `DEPLOY` deploys an object:

| Source | |
|---|---|
| `.pf.file` | `CRTPF` if the file is new, then `CHGPF`: the data stays |
| `.lf.file` | `DLTF` and `CRTLF` |
| `.sqltable.file`, `.sqlview.file`, `.sqlindex.file` | `RUNSQLSTM` with the target library instead of the build library. An existing object is an error, so write `CREATE OR REPLACE`. An index has no `OR REPLACE`: write `DROP INDEX IF EXISTS …;` before its `CREATE INDEX` ([example](bugfixes/sql-index-create-or-replace.md)) |
| All others | `RSTOBJ` from the save file |

* If an object fails, the step stops. `Continue` goes on with this object.
* i-Releaser, the build libraries and the production libraries are on the **same system**.
* The compile list comes from the user, so names and paths are checked, and its shell commands aren't run: the library list is made from `LIBL`, or from the names of the libraries in `SET_LIBL` (`liblist -a ...`).
* The extension leaves settings out of the compile list which are the same for all sources. `JOB_CCSID` is only used if it's set for a source type or a source.
* `BACKUP` fails if a production library doesn't exist yet. New objects in an existing library are no problem: `SAVLIB` saves the others (checked on IBM i 7.5).
* Large tables: use the [DB deployment](db-deployment.md) for them.

### Rollback

The workflow `rollback_deployment` ([template](../etc/examples/workflows/rollback_deployment.json)) undoes a deployment with the backup which `backup-old-objects` made before the objects were replaced. Create it from its template in `Administration` → `Setup`, or copy the file. The [button on the deployment page](#scripts-of-custom-templates) starts it with `project` and `version` of the deployment.

1. `START` (`rollback-get-objects`): the rollback gets the objects of the original which were deployed (`restored`, `finished`) as its own objects. Exclude the ones which should stay.
2. `ROLLBACK` (`rollback-restore`): restores these objects of each production library from the save file in the backup library of the original (`b` + id of the deployment). It runs on the system where the backup is (`host`, `execute_remote`).

* Objects which were new in the original deployment aren't in the backup: they stay.
* Physical files (`pf`, `sqltable`) which exist aren't rolled back (warning): the restore would replace their current data with the data of the backup ([details](bugfixes/rollback-restores-old-table-data.md)). They keep their new definition, so check if the old programs can work with it.
* Objects which the original created from their source (`source_only`: tables, views, indexes and logical files of a [VS Code build](#deployment-of-a-vs-code-build)) aren't rolled back (warning, also in the history of the original). The old version is in the save file of the backup library ([details](bugfixes/rollback-skips-source-objects-silently.md)).
* Tables of the [DB deployment](db-deployment.md) aren't rolled back (warning): the old table is in the backup library of the original.
* Refused: a running deployment, a rollback, a deployment without deployed objects.
* The history and the [events](features/object-events.md) of the original show when the rollback started and finished (or failed). `meta_file.set_rollback_of(original)` links the two deployments: their pages link each other, and the timeline of an object of the original shows its events in the rollback.
* A rollback replaces objects in production: give `run` of `ROLLBACK` only to the people who may do this, or add the [four-eyes check](permissions.md#four-eyes-check) (`"four_eyes_check": true`).

An old `scripts/rollback.py` of an installation (the template until July 2026) changes the objects of the original deployment ([details](bugfixes/rollback-example-changes-original.md)): replace it with `scripts/examples/rollback.py`.


## Hooks

Hooks are functions in `scripts/` too, but they are called on events of a deployment (created, stage finished, ...) instead of as a step.
See [workflow configuration](workflow.md#hooks).


## Web app extensions

| Extension | How |
|---|---|
| Own routes (pages or API endpoints) | Python files in `webapp/custom/routes/`. They are loaded when the web app starts, after the routes of the web app: a path of the web app can't be used (the start stops with a message). A file with an error is left out and shown on the settings page. Example: [`docs/examples/custom-routes/test.py`](examples/custom-routes/test.py) adds `/custom_test/{test}` when it is copied to `webapp/custom/routes/`. |
| Own HTML on the deployment page | `webapp/templates/custom_templates/deployment_status.html` is included in the deployment page, if it exists. E.g. a button which starts a rollback workflow for this deployment, see [below](#scripts-of-custom-templates). |
| Own scripts and files for the pages | `webapp/static/custom/`, served as `/static/custom/...` |

A custom route:

```python
# webapp/custom/routes/hello.py
from fastapi import Request
from index import app
from web_modules import route_kind


@route_kind.read
async def hello(request: Request, name: str):
    return {"message": f"Hello {name}"}


app.add_api_route('/custom/hello/{name}', hello, methods=['GET'])
```

Custom routes need a login like all other routes, but they don't check [permissions](permissions.md) by themselves.
Use `permission_config.check_user_permission(...)` like the routes in `webapp/routes/routes.py`.

#### Read or write

Each route declares whether it reads or writes, with a decorator on its function, whatever its HTTP method:

* `@route_kind.read`: the route changes no data (a page, a list, a report), also when it is called with `POST`.
* `@route_kind.write`: the route changes something (starts a workflow, writes a file, calls a program), also when it is called with `GET`.

The web app decides by it:

* An [API token](permissions.md#api-tokens) with the scope `read` may only call `read` routes (`403` for the others).
* With a login session, a `write` route needs the `Origin` or `Referer` header of the own host, also with `GET`: a link on another web site can't call it (CSRF). The pages of the web app send it with `fetch` and forms. Requests with another method than `GET`, `HEAD`, `OPTIONS` need it always.

**Without a declaration** (custom routes of older versions) the HTTP method decides for now: `GET`, `HEAD`, `OPTIONS` read, all others write. The web app logs a warning at the start, and the settings page lists these routes. **With the next major version a route without a declaration counts as `write`**: add the decorator now.

These directories are not tracked by git.

### Own pages

A custom route can show a page in the layout of the web app: a template which extends `base.html`, rendered with the navigation data.

```python
# webapp/custom/routes/releases.py
from fastapi import Request
from index import app
from routes import routes
from web_modules import http_functions, route_kind


@route_kind.read
def releases(request: Request):
    return http_functions.get_html_response(request, 'custom_templates/releases.html',
                                            sidebar=routes.get_sidebar_data(request), releases=['6', '7'])


app.add_api_route('/custom/releases', releases, methods=['GET'])
```

```html
<!-- webapp/templates/custom_templates/releases.html -->
{% extends 'base.html' %}
{% from 'components/ui.html' import page_header, empty_state %}

{% block title %}Releases{% endblock %}
{% block nav_active %}deployments{% endblock %}
{% block page_header %}{{ page_header('Releases', breadcrumb=[('Deployments', '/'), ('Releases', None)]) }}{% endblock %}

{% block content %}
  {% for release in releases %}<p>{{ release }}</p>{% else %}{{ empty_state('No releases') }}{% endfor %}
{% endblock %}

{% block scripts %}<script type="module" src="{{ url_for('static', path='custom/releases.js') }}"></script>{% endblock %}
```

| Block of `base.html` | Content |
|---|---|
| `title` | Name of the page in the browser tab (`<title> · i-Releaser`) |
| `nav_active` | Entry of the navigation which is marked: `deployments`, `objects`, `workflows`, `settings` (the menu `Administration`), `permissions`, `logs`, `user`. Empty: none |
| `page_header` | Breadcrumb, the one `<h1>` of the page and its actions: macro `page_header(title, breadcrumb, meta, status)` |
| `css` | More stylesheets |
| `content`, `no_form_content` | The content. Neither is inside a `<form>` |
| `scripts` | Scripts at the end of the page. `Swal`, jQuery and Bootstrap are already loaded |

* `sidebar=routes.get_sidebar_data(request)` shows the navigation, `sidebar=None` a page without it.
* The macros of [`templates/components/ui.html`](../webapp/templates/components/ui.html): `page_header`, `status_pill`, `icon_button`, `kv_list`, `section`, `empty_state`, `code_block`. Filters: `datetime`, `duration`, `or_dash`.
* Colours from the tokens of `static/assets/css/app.css` (`var(--ir-text)`, `var(--ir-success)`, ...), so the page works in the dark mode too.

### Scripts of custom templates

Put JavaScript of a custom template into a file in `webapp/static/custom/`, not into the template:

* No `<script>` with code and no `onclick="..."` in the template. Values for the script go into `data-*` attributes; the script finds its elements by them.
* The template loads the file with `<script type="module" src="{{ url_for('static', path='custom/<name>.js') }}"></script>`.
* Actions use `POST`, and their route is declared `@route_kind.write` (see [Read or write](#read-or-write)).
* `Swal` (SweetAlert2), jQuery and Bootstrap are available on every page. The helpers of the web app are ES modules, see below.

The web app sends a [Content-Security-Policy](technik.md#content-security-policy): the browser doesn't run inline scripts and `onclick` of a template. `C_CSP_REPORT_ONLY = True` in `etc/settings.py` only reports them in the console of the browser, for the time you move your templates.

Helpers (`webapp/static/assets/js/app/`). A script in `webapp/static/custom/` imports them with a relative path:

```js
import { post_json } from '../assets/js/app/api.js';
```

| Module | Function | |
|---|---|---|
| `api.js` | `get_json(url)`, `post_json(url, data)` | Request with JSON. A response with an error status throws an `Api_Error` with the `message` of the server (and `status`). An ended session (`401`) shows `Your session has ended` with a button to log in again |
| `dialogs.js` | `confirm_action({title, text, confirm, cancel, danger, action})` | One dialog for an action which can't be undone. `action` (async) runs when it's confirmed; the dialog waits and shows its error. Returns the result of `action`, `null` if canceled |
| | `choose({title, text, options})` | One of two ways (`options: [{value, label}, {value, label}]`), `null` if canceled |
| | `toast(message)`, `reload_with_toast(message)` | The result of an action: a short message which disappears (after a reload) |
| | `show_error(error)` | An error which stays until it's closed |
| `dom.js` | `on_action(name, handler)`, `on_change(name, handler)` | Click or change of elements with `data-action="<name>"`, also of elements added later |
| | `read_json(id)` | The data of `<script type="application/json" id="...">` |
| | `element(tag, text)`, `escape_html(text)` | Elements with text; HTML only where the DOM can't be used |

The old global functions `postData`, `async_postData`, `http_post`, `http_get` and `http_getData` (`web.deploy.js`) are removed. Use `post_json` and `get_json`.

Example: a button which starts the workflow `rollback_deployment` for a finished deployment. [`docs/examples/rollback/`](examples/rollback/) has both files, tested in `tests/test_web_browser.py`.

```html
<!-- webapp/templates/custom_templates/deployment_status.html -->
{% if deployment_dict['general']['status'] == 'finished' %}
  <button type="button" class="btn btn-sm btn-outline-secondary" data-rollback
          data-project="{{ deployment_dict['general']['project'] }}"
          data-version="{{ deployment_dict['general']['deploy_version'] }}">Roll back</button>
  <script type="module" src="{{ url_for('static', path='custom/rollback.js') }}"></script>
{% endif %}
```

```js
// webapp/static/custom/rollback.js
import { post_json } from '../assets/js/app/api.js';
import { confirm_action } from '../assets/js/app/dialogs.js';

document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-rollback]');
    if (!button) {
        return;
    }
    const {project, version} = button.dataset;
    const data = await confirm_action({
        title: 'Roll back this deployment?',
        text: `Starts the workflow rollback_deployment for ${project}, version ${version}.`,
        confirm: 'Roll back', cancel: 'Keep it', danger: true,
        action: () => post_json('/api/start_workflow/rollback_deployment', {project, version}),
    });
    if (data) {
        location.href = `/show_details/${data.meta_file.general.id}`;
    }
});
```

`deployment_status.html` is shown in the header of the deployment page, before its actions (`Edit custom data`, `Cancel deployment`, ...). Its context: `deployment_dict` (the data of [`/api/get_meta_file_json`](webapi.md): `general`, `custom_data`, `deploy_libs`, ...).

Moving an old custom template:

| Before | After |
|---|---|
| `<img onclick="rollback_deployment('{{ project }}', {{ version }})">` | `<button data-rollback data-project="{{ project }}" data-version="{{ version }}">` |
| `<script> function rollback_deployment(...) {...} </script>` in the template | The function in `webapp/static/custom/rollback.js`, started by a `click` listener |
| `http_getData('/api/start_workflow/...?project=...')` (`GET`) | `post_json('/api/start_workflow/...', {...})` of `app/api.js` (or `fetch` with `method: 'POST'`) |
| `Rollback started!` before the server has answered | `confirm_action` waits for the answer and shows its error |

If the workflow has [`create_fields`](workflow.md#create-fields), they have to contain the fields the button sends (`$.project`, `$.version`).
