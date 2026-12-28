# `clear_files` and `lib_replacement_necessary` of a stage are stored as text

- **Status:** finished (2026-12-27, tested with `tests/test_stage_flow.py`)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, in the check of the example deployment on IBM i, reproduced


## Current situation (before)

`stage_data._add_stage` stored both flags as JSON text, and nothing converted them back when the stage was loaded. So the scripts got the text `'true'`, `'false'` or `'null'`:

| Value in the workflow | Value in the script | `is True` | `if value:` |
|---|---|---|---|
| `true` | `'true'` | no | yes |
| `false` | `'false'` | no | **yes** |
| not set | `'null'` | no | **yes** |

* `clear_files` never worked: `save_objects.py` checks `clear_files is True`.
* `lib_replacement_necessary: false` didn't turn off `lib_mapping`: the objects went into the mapped library.


## Solution

* The flags are stored as boolean, and loaded as `True`, `False` or `None`. The text in existing databases is converted when it's read, so no database update is necessary.
* A `lib_mapping` without `lib_replacement_necessary` is used, as before. Only `false` turns it off.
* A workflow with another value than `true`, `false` or `null` for `lib_replacement_necessary` is refused, as for `clear_files`.


## Acceptance criteria

- [x] Test: the flags of a stage which is loaded from the database are booleans (`test_flags_are_booleans`).
- [x] Test: the same for stages which an older version has stored (`test_flags_of_older_versions`).
- [x] Test: a text in the workflow is refused (`test_text_in_the_workflow_is_refused`).


## Decisions

* **A mapping without the flag stays active:** it only worked because of this defect. But if it was ignored now, the objects of a test stage would go into the production library without a warning.
