# Objects are missing if a build library has more than one production library

- **Status:** finished (2026-12-27, tested with `tests/test_example_deployment.py`, checked on IBM i 7.5)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, reproduced with the commands of the scripts


## Current situation (before)

`save_objects.py` and `target_deployment.py` go through the build libraries, but take only the **first** production library of each one:

| Object list | Saved and restored |
|---|---|
| `devlib` → `prodlib`: `prog`, `devlib` → `prodsrv`: `ordsrv` | Only `prog` |

`ordsrv` isn't deployed, but gets the status `restored`, and the deployment is `finished`.

With two build libraries for one production library, the `SELECT` of each build library also had the objects of the other one.


## Solution

* `save_objects.py` saves all objects of a build library into its save file, each one once.
* `target_deployment.py` copies this save file once and restores it with one `RSTLIB` per production library, each with its own objects.
* `Deploy_Object_List.get_lib_list_with_prod_lib` isn't changed, because scripts of installations can use it. It returns each build library once, with its first production library.


## Acceptance criteria

- [x] Test: one build library, two production libraries, one object in both (`test_build_library_for_two_production_libraries`).
- [x] Test: two build libraries, one production library: only the objects of a build library are saved from it (`test_two_build_libraries_for_a_production_library`).
- [x] Test: a table which the DB deployment replaces in one library is still deployed into the other one (`test_table_of_the_db_deployment_doesnt_hide_the_same_object`).
- [x] Check on IBM i (2026-12-27, 7.5): the objects of both production libraries are deployed and rolled back.
