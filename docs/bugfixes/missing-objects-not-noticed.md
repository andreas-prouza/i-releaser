# An object which is missing in the build library isn't noticed

- **Status:** finished (2026-12-27, tested with `tests/test_example_deployment.py` and `tests/test_parallel_steps.py`, checked on IBM i 7.5)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, in the check of the example scripts on IBM i 7.5, reproduced


## Current situation (before)

If an object of the deployment doesn't exist in the build library (e.g. a typing error in the object list, or it was never built), nobody notices it:

| Command, one of the objects in `SELECT` doesn't exist | Result on IBM i 7.5 |
|---|---|
| `SAVLIB` | Saves the others, ends without an error |
| `SAVLIB`, none of them exists | Ends without an error |
| `RSTLIB` | Restores the others, ends without an error |

The object gets the status `restored` and the deployment is `finished`, but production still has the old object or none.


## Solution

```mermaid
flowchart LR
    A["save"] --> B["CHKOBJ for each object<br/>(in parallel)"]
    B -- "all there" --> C["CLRPFM, SAVLIB"]
    B -- "missing" --> D["Error with all missing objects,<br/>nothing cleared or saved"]
    B -- "check failed" --> D
```

* `save_objects.py` checks all objects with their type before it clears or saves the first one. If some are missing, the step fails and names all of them.
* Not checked, as they aren't saved: objects which aren't ready, objects with `source_only` and tables of the DB deployment.
* The checks are sub-steps which run in parallel (`C_MAX_PARALLEL_STEPS`, default 4). 22 checks took less than 5 seconds on the build system. With `ssh`, one check takes about a second, so 200 objects take about a minute.
* The check is a function for all scripts: `IBM_i_commands.get_missing_objects`. An error of the check (e.g. no authority to the library) ends the step.


## Acceptance criteria

- [x] Test: all missing objects are named, nothing is cleared or saved (`test_missing_objects_are_named_before_anything_is_saved`).
- [x] Test: an object with the same name but another type doesn't count (`test_same_name_with_another_type_is_missing`).
- [x] Test: a check which fails for another reason ends the step (`test_failed_check_of_the_built_objects`, `test_failed_check_is_an_error`).
- [x] Test: objects which aren't saved aren't checked (`test_excluded_and_source_only_objects_are_not_checked`).
- [x] Test: the checks run in parallel, and a missing object isn't an error of its sub-step (`test_checks_run_at_the_same_time`, `test_missing_objects`).
- [x] The message of `CHKOBJ` on IBM i 7.5 is `CPF9801` for programs, service programs, data areas, files, modules and commands.
- [x] Check on IBM i, see below.


## Decisions

* **The step fails**, it doesn't leave the missing objects out: a deployment without one of its objects can break the programs which use it. Exclude the object if it should be left out.
* The backup isn't checked: an object which doesn't exist in production is new.
* The sub-step of a missing object is shown as `failed`, because `CHKOBJ` ends with an error.


## Checked on IBM i (2026-12-27, 7.5)

The template workflow with 22 objects. One had a typing error, and one was missing as a program but existed as a data area with the same name:

* `save` failed and named these two. The physical file in the build library wasn't cleared, nothing was saved, and production was unchanged.
* After the program had been built and the typing error had been excluded, the same deployment continued at `save` and finished. All new objects were in production, the excluded one wasn't.
* The checks of [the deployment](example-deployment-replaces-table-data.md) and [the rollback](rollback-restores-old-table-data.md) ran again with this version, with the same results.

As there, the target system was the same machine (`ssh`), and the restore ran with `ALWOBJDIF(*NONE)`.
