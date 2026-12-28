# The git steps of the build template always fail

- **Status:** finished (2026-12-28, tested with `tests/test_build_example.py` and `tests/test_configuration.py`, checked on IBM i 7.5)
- **Type:** bug
- **Priority:** P2
- **Found:** 2026-12-27, in a test of the example scripts on IBM i 7.5, reproduced


## Current situation (before)

`scripts/examples/build.py` used two constants which had been removed from `etc/constants.py`:

| Constant | Effect |
|---|---|
| `C_CONVERT_FROM` | Every git step ended with `AttributeError`: `clean_current_commit`, `create_compile_script`, `git_save_changes` (used by the template `deploy_2_test`) and the function `merge_results` |
| `C_COMPILED_OBJECT_LIST` | The function `update_compiled_object_status` failed. It also read the list character by character instead of line by line |

The step stopped after its first git command, because the output couldn't be read.


## Solution

* The output is read as UTF-8, like the output of all other commands. Other characters are replaced and don't fail the step.
* `C_COMPILED_OBJECT_LIST` is back in `etc/constants.py` with its old value (`build-output/compiled.txt` in `build_dir`).
* `update_compiled_object_status` reads lines. An object which isn't in the deployment is a warning.


## Acceptance criteria

- [x] Test with a real git repository: changes are committed and pushed, nothing to commit isn't an error, the repository is reset, the release is merged (`tests/test_build_example.py`).
- [x] Test: output which isn't UTF-8, and a failed git command.
- [x] Test: the status of the compiled objects (`test_status_of_compiled_objects`).
- [x] Test: every constant which the code and the example scripts use exists (`test_used_constants_exist`).
- [x] The same tests of `test_build_example.py` pass on IBM i 7.5.


## Non-goals

* `create_compile_script` stays deprecated. It isn't covered by a test, as it needs the build scripts of the repository (`make/scripts/`).
