# The rollback leaves out objects created from their source without a message

- **Status:** finished (2026-12-28, tested with `tests/test_rollback_example.py`)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, in a test of the VS Code template on IBM i 7.5, reproduced


## Current situation (before)

[The deployment of a VS Code build](../scripts.md#deployment-of-a-vs-code-build) creates tables, views, indexes and logical files from their source (`source_only`), directly in the production library.
`rollback.py` left them out without a message. The rollback was `finished`, but production still had e.g. the new view with the old programs.

If the deployment had failed after these objects, the rollback said "has no deployed objects to roll back", although production had been changed.


## Solution

* `rollback-get-objects` writes a warning for each of these objects, with the save file which has the old version.
* The history and the event `rollback_finished` of the original deployment name them. The event has the level `warning`, so it's found on the page `Events`.
* If there is nothing else to roll back, the error names them.


## Acceptance criteria

- [x] Test: a warning for each object, with the save file (`test_objects_created_from_source_are_named`).
- [x] Test: history and event of the original name them (`test_history_of_the_original`, `test_link_and_events_of_the_original`), without such objects there is no note (`test_finished_without_a_note_if_nothing_is_left_out`).
- [x] Test: the error if there are only such objects (`test_only_objects_created_from_source`).


## Decisions

* **They still aren't restored.** Tables would lose their current data ([details](rollback-restores-old-table-data.md)). Views, indexes and logical files depend on these tables, which keep their new definition: whether the old version fits has to be decided for each case.
  To get the old version, deploy the old source again, or restore it from the save file in the backup library.
