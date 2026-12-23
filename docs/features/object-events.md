# Events of objects

- **Status:** finished (2026-12-23; tested with `tests/test_object_events.py`, `tests/test_rollback_example.py`, `tests/test_data_retention.py`, `tests/test_mcp.py`, `tests/test_deployment_page.py::test_object_events`, `tests/test_web_browser_deployment.py::test_object_events_in_the_dialog_and_on_the_page`; on IBM i 7.5 on 2026-12-23: the tests without web server, and a backup and rollback with real commands, whose events had the right stage and step)
- **Type:** feature
- **Priority:** P2
- **Source:** request of 2026-12-23


## Current situation

A user who wants to know what happened to an object (e.g. `ORDERS.*FILE` in `PRODLIB`) and when, can't find out:

* `deploy_objects.deploy_status` only holds the **current** status of the object in a deployment. Each step overwrites it (`saving` → `saved` → `in transfer` → `transferred` → `restoring` → `restored` → `finished`, [object_status.py](../../modules/object_status.py)). When it was saved, in which stage it was restored, or when it failed is lost.
* The object list shows per object the deployments it was in (`/list-objects/history`, [object-history.html](../../webapp/templates/overview/object-history.html)): deployment, workflow, current status, time of the **creation** of the deployment.
* User actions on objects are in the history of the deployment (`processing_users`) as text without a link to the object: `Set object LIB/NAME(TYPE) ready=False`, `Changed object NAME: ...`; a bulk change only says `Set 12 objects ready=True`. They can't be filtered by object.
* Steps aren't linked to objects ([object details](object-details-in-web-app.md#implementation-2026-12-04)): which step ran for an object is only guessed from the name in the command.
* Checks are steps, e.g. the pre-deployment checks of a customer installation (`pre_checks.check_build_complete`, `check_file_changes`, `check_object_locks`, ...). They raise an exception with all findings (`LIB/NAME: ...`) in their output; the result is only the status of the step. Some check the whole deployment (disk, system values, branch), some each object.
* An approval of the [four-eyes check](four-eyes-check.md) is per stage (`approve_stage`, `approval_invalid` in the history of the deployment).
* A rollback is a deployment of its own (workflow `rollback_deployment`, [example](../examples/rollback/)). It knows the original deployment only from its custom data (`project`, `version`); the scripts write `Rollback of deployment started/completed` as `custom_action` into the history of the original deployment.


## Proposal: one global store, two views

The events are stored in one table, independent of where they are shown. A view of one object is the same list with a fixed filter.

An event belongs either to an **object** (status change, ready, level, a finding of a check about this object) or to a **deployment** (a check of the whole deployment, an approval of a stage, a rollback). The timeline of an object shows both: its own events and those of its deployments. So a check of the disk isn't written 500 times for 500 objects.

```mermaid
flowchart LR
    S[Save of an object<br/>status, ready, level, properties] --> E[(object_events)]
    A[Approval of a stage<br/>four-eyes check] --> E
    C[Script<br/>object_events.add] --> E
    R[Rollback deployment<br/>rollback_of = original] --> E
    E --> O[Object dialog:<br/>events of the object + of its deployment + of its rollbacks]
    E --> G[Page Events:<br/>filter object, event, level, stage, user, time]
    H[Object history of the object list] -->|link| G
```

Why not one store per object: the questions "what happened last night in PROD?" or "which objects failed this week?" go over all objects. Why not only a global page: the most common question starts at one object, so its timeline belongs where the object is shown.

Why not the [audit log](audit-log.md): it is for security events, only for admins, with a hash chain over every row. Object events are many more, and reading them follows the permission `read` of the workflow, like the deployment.


## Requirements

1. New table `object_events`: time (UTC), deployment (`meta_file_id`), object (`deploy_object_id`, `prod_lib`, `name`, `type`, `attribute`; empty for an event of the deployment), stage, step, event, level (`info`, `warning`, `error`), old and new value, user (empty for the processing service), message, details (JSON).
2. Events of i-Releaser for an object, recorded where the object is saved (`deploy_object_data._save_deploy_object`, in the transaction of the change), so every script is covered without changes:
   * `status_changed`: each change of `deploy_status` which is saved, also the intermediate ones (`saving`, `in transfer`, `restoring`). `failed` is an `error`. The timeline hides the intermediate ones by default (a switch shows them).
   * `ready_changed`, `level_changed`, `properties_changed` (the names of the changed properties, not their values): one event per object, also for a bulk change.
   * `added`: the object is part of a deployment.
3. Events of i-Releaser for a deployment: `approved`, `approval_invalid` ([four-eyes check](four-eyes-check.md) of a stage, with the user).
4. **Events of scripts** (decided 2026-12-23): `object_events.add(meta_file, obj, event, stage=, level=, message=, details=)` for an object or (`obj=None`) the deployment, with any name (e.g. `check_failed`, `check_passed`). So a check like `check_file_changes` shows `Column ZIP gets shorter` in the timeline of `ORDERS`, not only in the log of the step ([scripts](../scripts.md#events-of-objects)).
5. **Rollback:** column `meta_files.rollback_of` (id of the original), set by `meta_file.set_rollback_of(mf_orig)` in `rollback.get_objects_from_origin` ([template](../../scripts/examples/rollback.py), own scripts). Then:
   * the object dialog of the original shows the events of the object in the rollback (same `prod_lib`, `name`, `type`, `attribute`), marked `Rollback` with a link,
   * the deployment page of the original shows `Rolled back by …` (with the status of the rollback), the rollback shows `Rollback of …`,
   * the template records `rollback_started`, `rollback_finished`, `rollback_failed` on the original (besides its history entries).
6. Object dialog (deployment page): the timeline of the object, newest first, page by page. The object history of the object list links to the page `Events` filtered by the object, over all its deployments.
7. Page `Events` (navigation, after `Objects`): filters for object (name, `ORD*`, library, type), project, event, level, stage, user, time; the filters are in the URL; page by page; export as CSV (at most 10,000). A filter by object also finds the events of its deployments.
8. Web API v2: `GET /api/v2/object-events` and `GET /api/v2/deployments/{id}/objects/{object_id}/events` ([Web API](../webapi.md#events-of-objects)).
9. Only events of workflows the user may read. The events of a rollback in the original only if the user may read the rollback workflow too.
10. The [data retention](data-retention.md) removes the events with their deployment (decided 2026-12-23); the archive of a deployment contains them (`events.json`).
11. [MCP server](../mcp.md): tool `list_object_events` with the filters of the page `Events` (decided 2026-12-23).


## Acceptance criteria

- [x] Test: a stage run records each saved status change of each ready object with stage, step and time, intermediate ones included; objects which aren't ready get none (`test_status_changes_of_a_stage_run`).
- [x] Test: a status which is written again unchanged records nothing (`test_a_status_written_again_records_nothing`).
- [x] Test: a bulk change of `ready` records one event per object, with the user (`test_bulk_change_of_ready_is_one_event_per_object`); level and properties (`test_level_and_properties`).
- [x] Test: events of scripts for an object and the deployment; invalid names, levels, details refused; the running stage only for its own deployment (`TestScriptEvents`).
- [x] Test: an approval and an invalid approval are recorded with the user (`test_approval_and_invalid_approval`).
- [x] Test: a rollback with `set_rollback_of`: the timeline of an object of the original contains its events in the rollback; `rollback_started`/`rollback_finished`/`rollback_failed` on the original; a rollback of a workflow the user may not read is left out (`TestTimeline`, `test_link_and_events_of_the_original`, `test_failed_restore`).
- [x] Test: filters of the API (also by object for events of the deployment), paging, a workflow the user may not read is left out, invalid filters `422`, CSV (`TestReading`, `test_object_events`).
- [x] Test: the retention removes the events with the deployment, the archive contains them (`test_old_deployments_are_removed`).
- [x] Test: MCP tool `list_object_events` with filters, a user who may read nothing gets nothing, an invalid time is an error (`tests/test_mcp.py`).
- [x] Browser test: timeline in the object dialog (switch for intermediate statuses, rollback marked, messages as text), page `Events` with filter and export (`test_object_events_in_the_dialog_and_on_the_page`).
- [x] Docs: [Web API](../webapi.md), [scripts](../scripts.md) (`object_events.add`, `set_rollback_of`), [glossary](../glossar.md).


## Implementation (2026-12-23)

* Recording: `modules/object_events.py` (also the functions for scripts). `deploy_object_data` calls `record_added` and `record_changes` with the cursor of the insert or update: an event is written exactly when its change is. An event which can't be written is logged and doesn't stop the change. After a failed save the snapshot of an object is gone (`saved_values = None`): its next save records nothing, as the change isn't known.
* Stage and step: `IBM_i_commands._run_action` sets them in a `ContextVar` (with the id of the deployment) while a step runs; a parallel step gets a copy of the context. An event of another deployment (e.g. `rollback_started` on the original) gets no stage. Changes in the web app have none.
* What a job wrote is recorded (open question 6): two jobs which change the same object each record their change.
* Only statuses which are saved are recorded: a script which sets `restoring` and then `restored` before the next save records only `restored`.
* Reading: `modules/db/object_event_data.py`, `modules/application/events.py`, routes in `webapp/routes/api_v2.py` and `routes.py` (`/events`, `/events.csv`). Page: `templates/overview/list-events.html`, `pages/events.js`; the table of both views: `app/object-events.js` (text only, no HTML from values).
* `meta_files.rollback_of`: database update 10 (`modules/db/updates/v_4_3_0.py`). No index: `create_tables` runs before the updates, and `meta_files` is small.
* The CSV export puts a `'` before values which start with `=`, `+`, `-`, `@` (formulas of spreadsheets).
* `rollback_started` etc. go into the history of the original too: the history is what the deployment page shows today.
* Retention: `object_events` is in the list of tables of `modules/retention.py`; the archive gets `events.json` (all events of the deployment, also those of other deployments about it, e.g. `rollback_started`, stay with their own deployment).
* MCP: `list_object_events` in `webapp/web_modules/mcp_tools.py` (kind `read`, at most 100 per page) calls `application.events.list_events`, like the Web API.
* Version 4.3.0 (database update 10).


## Non-goals

* Events for steps which "name" an object: there is no link between steps and objects (see current situation).
* Filling in events for deployments made before this feature: only the creation and the current status are known. The object history keeps showing them as today.
* Changing the scripts of customer installations in this repository: they can use `object_events.add` and `set_rollback_of`. (Done in the repository of the customer scripts on 2026-12-23 on request: `lib_mapping`, `set_rollback_of`, events of `pre_checks.py`.)
* A step attribute which records the result of a check step (`object_check`): scripts record their own events (decided 2026-12-23).
* The duration between two statuses: the times of the timeline show it.


## Found on the way (possible bugs, to be confirmed)

* **The rollback script changed the objects of the original deployment:** fixed with the new template [scripts/examples/rollback.py](../../scripts/examples/rollback.py) ([details](../bugfixes/rollback-example-changes-original.md), 2026-12-23). Requirement 5 adds `set_rollback_of` there.
* **`$` escaped in the example scripts:** [backup_old_objects.py](../../scripts/examples/backup_old_objects.py) and [save_objects.py](../../scripts/examples/save_objects.py) write `\$` into the name of an object (`obj.name.replace('$', '\\$')`), but `QSYS` commands reach `cl` unchanged through `shlex.quote` ([scripts](../scripts.md), `generate_qsys_cmd`). So an object `$PROG` was saved and backed up as `\$PROG`, which isn't its name. Fixed ([details](../bugfixes/example-scripts-escape-dollar.md), 2026-12-23).
* **`lib_mapping` checked with one key, read with another** in the scripts of the customer installation (`obi.py`, `rollback.py`, `target_deployment.py`): `if obj.prod_lib in stage_obj.lib_mapping` but `stage_obj.lib_mapping[obj.lib]`. If `lib` and `prod_lib` differ, this is a `KeyError` or the mapping of the wrong library. The template [target_deployment.py](../../scripts/examples/target_deployment.py) was fixed with [example scripts](../bugfixes/example-scripts-and-configs.md) (`lib_mapping.get(prod_lib)`).


## Open questions

1. ~~What does "passed checks" mean?~~ Answered 2026-12-23: the four-eyes approval and checks like the pre-deployment checks of a customer installation.
2. ~~Intermediate statuses?~~ Answered 2026-12-23: yes, recorded (requirement 2).
3. ~~Marking a check step?~~ Answered 2026-12-23: each script records its own events (requirement 4).
4. ~~Stage of a status change?~~ Answered 2026-12-23: not important, scripts set their stage. Implemented: the stage and step which run, if they are known (see implementation).
5. ~~Retention?~~ Answered 2026-12-23: removed with their deployment (requirement 10).
6. ~~Saving the same objects in parallel?~~ Answered 2026-12-23: what the job wrote.
7. ~~MCP server?~~ Answered 2026-12-23: tool `list_object_events` (requirement 11).
