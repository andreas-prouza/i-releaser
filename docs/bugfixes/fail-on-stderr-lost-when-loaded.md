# `fail_on_stderr: false` is lost when a step is loaded from the database

- **Status:** finished (2026-12-04; tested with `tests/test_commands.py::TestStepResult::test_options_are_stored`, not checked on IBM i)
- **Type:** bug
- **Priority:** P2
- **Found:** 2026-12-04, code review (while showing the settings of a step on the deployment page)


## Current situation (before)

* A step with `fail_on_stderr: false` ([workflow](../workflow.md#step-actions)) should fail only by its exit code.
* The column `actions.fail_on_stderr` is `BOOLEAN`; SQLite returns `0` and `1`. `Deploy_Action` took the value as it is.
* The check of the command is `stderr != '' and action.fail_on_stderr is not False` ([ibm_i_commands.py](../../modules/ibm_i_commands.py)). `0 is not False` is true.
* So a step which was loaded from the database (the processing service and every run after the deployment was loaded again) failed with output on stderr, although `fail_on_stderr` was `false`. The test `test_options_are_stored` accepted `0`, and the other tests ran the step without loading it.


## Fix

`Deploy_Action` turns a stored `fail_on_stderr` into a bool when it's loaded (`None` stays `None`: the default, fail).


## Acceptance criteria

- [x] Test: a stored step has `fail_on_stderr` `False` (not `0`) after loading; a step without it has `None`.
