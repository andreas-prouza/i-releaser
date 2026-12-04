# Collapse sub-steps on the deployment page

- **Status:** finished (2026-12-04; tested with `tests/test_deployment_page.py`, `tests/test_web_browser_deployment.py`, not on IBM i)
- **Type:** improvement
- **Priority:** P2


## Current situation

Sub-steps (e.g. one per object, added by a `SCRIPT` step) are rows below their step.
They can only be collapsed if a step has more than 10 of them and none failed ([deployment page](web-ui-deployment-page.md)).
A stage with a few steps, each with some sub-steps, is long and can't be made shorter.


## Requirements

1. The sub-steps of every step can be collapsed and opened: a row `{n} sub-steps` (`1 sub-step`), as the folded runs of finished steps.
2. By default all sub-steps are collapsed. Only the sub-steps of the step where the stage is now are open: the last step whose sub-steps have started (a sub-step is not `new`, or the step is running), if they aren't all finished (one is running, failed or not run yet, or the step is still running).
3. Nested sub-steps: the steps around the open sub-steps are open too.
4. The auto refresh (live updates) keeps the open or collapsed sub-steps which the user changed. Sub-steps the user didn't touch follow the rule of 2. (when the stage goes on, the sub-steps before are collapsed, the next ones open). Loading the page again starts with the default.
5. A failed sub-step is still shown when the steps panel opens for a problem (it scrolls to the latest error and opens what is around it), also if its sub-steps are collapsed by rule 2.


## Acceptance criteria

- [x] Test: a finished stage with 12 sub-steps: collapsed, `12 sub-steps`.
- [x] Test: the rule of 2. and 3.: running, failed, all finished, not started, nested, two steps with sub-steps.
- [x] Test: in the browser: the user collapses the open sub-steps, the auto refresh keeps them collapsed.
- [x] `docs/features/web-ui-deployment-page.md` and `CHANGELOG.md` updated.


## Non-goals

* Keep the state across page loads (`localStorage`).
* A summary of the states in the collapsed row (e.g. `12 sub-steps · 1 failed`).


## Decisions

* Collapsed by default, only the current sub-steps open (decided by the user, 2026-12-04).
* State only for the auto refresh, not across page loads (decided by the user, 2026-12-04).
* "The last one, if it's not finished or failed" is read as: the last step whose sub-steps have started, open as long as they aren't all finished (so also when one failed).
* The rule is in `web_modules/sub_steps.py` (without the modules of the app, so the tests load it alone), the template renders every block of sub-steps as `<details data-fold-id="sub-{step id}" data-default-open>`. The folded runs of finished steps got `data-fold-id="run-{first step id}"`.
* The refresh saves only the folds whose state differs from `data-default-open`. Before, it saved the open folds only: a fold opened by the server and closed by the user was open again after the refresh.
* The constant `COLLAPSE_SUB_STEPS` (more than 10 sub-steps) is removed.
* The row counts the sub-steps, also those in a parallel group (before: a group counted as one).
