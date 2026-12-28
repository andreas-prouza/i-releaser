# The parallel stages of the example workflow don't run at the same time

- **Status:** finished (2026-12-28, tested with `tests/test_configuration.py` and `tests/test_setup_page.py`)
- **Type:** bug
- **Priority:** P3
- **Found:** 2026-12-27, in a test of the web app on IBM i 7.5, reproduced


## Current situation (before)

The template `parallel_example` shows two parallel branches, `STAGE 2.1` and `STAGE 2.2`. But while one of them was running, starting the other one was refused with `409`: the workflow didn't set [`parallel_deployment_execution_allowed`](../workflow.md).


## Solution

The template sets `"parallel_deployment_execution_allowed": true`.

The flag also means that deployments of this workflow don't wait for older ones. So the button for a test deployment on the [setup page](../features/setup-page.md) can be used again while the last test deployment is still open.
Existing installations keep their file: add the line to `etc/workflows/parallel_example.json` there.


## Acceptance criteria

- [x] Test: both stages are started one right after the other and finish (`test_new_installation_runs_a_template_workflow`).
- [x] Test: a second test deployment is possible with the new template, and still refused with the old one (`test_test_deployment_runs_its_first_stage`, `test_open_test_deployment_blocks_the_next_one`).
