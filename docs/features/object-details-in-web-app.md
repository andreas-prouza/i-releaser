# Details of objects and the compile list in the web app

- **Status:** finished (2026-12-04; tested with `tests/test_deployment_page.py`, `tests/test_four_eyes_check.py`, `tests/test_commands.py`, `tests/test_web_browser_deployment.py`, not on IBM i)
- **Type:** feature
- **Priority:** P2
- **Source:** request of 2026-12-04 (suggestions after [properties of objects](object-properties-in-web-app.md))
- **Depends on:** [Properties of objects](object-properties-in-web-app.md)


## Current situation

A developer who wants to know what happens to an object of a deployment has to look into the database, the meta directory or the workflow:

* where the object goes in a stage (`lib_mapping` of the stage),
* which source was deployed and what changed since the last deployment,
* which steps worked with the object, and their logs,
* the compile list the deployment was created with (a [non-goal](web-ui-deployment-page.md#non-goals) of the deployment page until now),
* how a step runs: timeout, whether output on stderr fails it, new job, directory.

The level (order of the deployment) of an object can't be changed.


## Feature

The dialog of an object (button in the column `Properties` of the objects table) shows, below the details and properties:

```
quick.file (pf)
  Production library  prodlib       Source library  devlib    Level 1 ...
  Library in each stage   START  testlib (mapped, lib_mapping of the stage)
                          PROD   prodlib
  Properties              { "SET_LIBL": ... }
  Source                  [Show source] [Compare with version 5]
                          --- Version 5 / +++ This deployment, added lines green, removed red
  Steps which name this object
                          START  1 quick  finished  echo quick  [Log]
                                                          [Edit level and properties]
```

1. **Library in each stage:** for each stage with steps, the production library, or its mapping when the stage has `lib_replacement_necessary` and `lib_mapping` has the production library as key ([workflow](../workflow.md#stage-attributes), as `scripts/examples/target_deployment.py`).
2. **Source:** the copy of the source in the deployment, `{meta_dir}/src/{source}` (made by the step which loads the objects, e.g. `scripts/obi.py`). `Compare with version n`: the changes since the newest earlier deployment of the same project in which the object was deployed (object status `finished`), as a unified diff.
3. **Steps which name this object:** steps and sub-steps whose command contains the name of the object as a whole word (letters, digits, `$#@_` around it end the name), with stage, step, status, command and `Log` / `Errors` of the last run.
4. **Compile list:** a section below the objects, closed. Opened: one row per source (level, source, commands with status and `ignored`), 50 at a time (`Show more`), a filter over source, command and status.
5. **Step settings:** in an opened step: `Timeout` (with `(default)` from `C_COMMAND_TIMEOUT_SECONDS`), `Output on stderr` (fails the step or not), `New job`, `Directory` (only if set). Timeout and stderr only for `PASE` and `QSYS`.
6. **Level:** `Edit level and properties` has a field `Level` (0 to 999). Same rules as the properties: permission `edit-current-workflow`, not in finished or canceled deployments, not for finished objects, a code of the two-factor authentication, history entry `edit_object`.

```mermaid
sequenceDiagram
    actor U as User
    participant P as Deployment page
    participant S as Web app
    U->>P: Properties button of a row
    P->>U: Dialog: details and properties (row of the table)
    P->>S: GET /api/v2/deployments/{id}/objects/{object_id}
    S->>P: libraries per stage, source available, previous deployment, steps
    U->>P: Compare with version n
    P->>S: GET .../objects/{object_id}/source?compare=true
    S->>P: source, unified diff
    U->>P: Log of a step
    P->>U: object dialog closed, log dialog
```

### Rules

* Reading: permission `read` of the workflow. The previous deployment only of a workflow the user may read.
* Source: only files inside `{meta_dir}/src` (no `..`, no link out of it); not the build directory, whose source may have changed since. At most 512 KB are shown (`truncated`); a file with a NUL byte is `binary` and not shown. Read as UTF-8, other bytes replaced.
* The source of the previous deployment may be gone (retention, or the step didn't copy it): the dialog says so.
* Compile list: its values come from the user who created the deployment; an entry of another form is shown as JSON (at most 2,000 characters). Up to 200 rows per request.
* Level: a whole number from 0 to 999 (`"2"`, `2.5` and `true` are refused, `422`). Level and properties can be changed in one request: one history entry. A change of the level makes an approval of the four-eyes check invalid.


## Acceptance criteria

- [x] Test: libraries per stage with and without `lib_mapping`; stages without steps left out (`test_object_details`).
- [x] Test: steps which name the object, the last run with output; a name which is part of another word isn't found; `404` for an unknown object (`test_object_details`).
- [x] Test: source, diff against the previous deployment, binary, no copy (`404`), a path out of `src` (`404`), not logged in `401` (`test_object_source_and_changes`).
- [x] Test: compile list: pages, rows of another form, filter over values (not the names of the fields), `limit` out of range `422`, without compile list `404` and no section (`test_compile_list`).
- [x] Test: step settings with values and defaults, `SCRIPT` only `New job` (`test_step_settings`).
- [x] Test: level: change, level and properties in one history entry, invalid values `422`, without permission `403` (`test_edit_object_level`); an approval becomes invalid (`test_change_of_the_level_of_an_object_after_the_approval_needs_a_new_one`).
- [x] Browser test: the dialog with libraries, steps, source and diff (no HTML from values), `Log` of a step opens the log dialog, edit the level (out of range: message), the compile list loads when it's opened, `Show more`, filter (`test_object_dialog_and_edit`, `test_compile_list`).
- [x] Docs: [Web API](../webapi.md), [deployment page](web-ui-deployment-page.md), [glossary](../glossar.md).


## Implementation (2026-12-04)

* Reading: `modules/application/object_details.py` (details, source and diff with `difflib`, compile list). Web API v2: `GET /api/v2/deployments/{id}/objects/{object_id}`, `GET .../objects/{object_id}/source?compare=true`, `GET /api/v2/deployments/{id}/compile-list?search=&limit=&cursor=`.
* Level: `deployments.change_object` (was `set_object_properties`), `PATCH /api/v2/deployments/{id}/objects/{object_id}` with `level` and/or `properties` (replaces `PUT .../properties`, which was never released).
* Four-eyes: the level isn't part of the content hash of an approval: in it, approvals of all deployments would become invalid with the update. `four_eyes.invalidate_if_changed(..., always=True)` makes the approvals invalid after a change of the level.
* Steps aren't linked to objects: `actions.deploy_object_id` is only set for the [object commands](../workflow.md) of an object, and their copies in the stages, which run, have none (`Meta_File.copy_object_actions_2_open_stages`). The sub-steps of `scripts/obi.py` have no link either. So the steps are found by the name in their command; a short name (e.g. `date`) can find steps which mean something else.
* The compile list file is read for each page (up to `C_MAX_COMPILE_LIST_SIZE`, 32 MB).
* Page: `pages/object-dialog.js` (the dialog, moved out of `pages/deployment-objects.js`), `pages/compile-list.js`; `pages/deployment.js` passes its log dialog (`open_log`) to the objects. A Bootstrap dialog can't be opened over another one: the object dialog is closed before the log opens.
* Live updates: the hash of the objects table contains level and properties, so other pages show a change.
* Found on the way: [`fail_on_stderr: false` was lost when a step was loaded](../bugfixes/fail-on-stderr-lost-when-loaded.md) (fixed).


## Non-goals

* A link between steps and objects in the database (the scripts would have to set it).
* Syntax colours for RPG, CL and DDS sources.
* Comparing with any other version than the previous deployment.
* Downloading the compile list.


## Open questions

None.
