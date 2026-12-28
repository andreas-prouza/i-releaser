# Example: deployment of a VS Code build (OBI)

- **Status:** finished (2026-12-24; tested with `tests/test_vscode_build_example.py`; on IBM i 7.5 on 2026-12-27, except the command `RSTOBJ` of `DEPLOY`: the test user had no authority to it, `RSTLIB` was used instead)
- **Type:** feature
- **Priority:** P3
- **Source:** request of 2026-12-24


## Goal

A template workflow and script which take the objects of a deployment from the compile list of the OBI extension. Until now only customer installations had such a script.


## Acceptance criteria

- [x] `scripts/examples/obi.py` creates the objects from the compile list and deploys them in the order of their level
- [x] `etc/examples/workflows/deploy_vscode_build.json` works with the default steps and brings its two own step actions
- [x] The values of the compile list are checked before they are used in commands or paths
- [x] [Documentation](../scripts.md#deployment-of-a-vs-code-build)


## Decisions

| Decision | Why |
|---|---|
| The step actions are in the workflow, not in `default_step_action.json` | An existing installation only copies two files |
| A source which isn't built fails the step | Objects which depend on it would be deployed without it |
| Build library = production library is refused | The new objects are in production already: there is nothing to deploy, and the backup would save the new ones |
| Library list from `LIBL`, otherwise only the names in `SET_LIBL` | `SET_LIBL` is a shell command written by the client, it's never run. The extension leaves `LIBL` out if it's the same for all sources |
| Production library from `TARGET_LIB_ORIG`, then `TARGET_LIB_MAPPING` | The extension leaves the mapping out as well. Found on IBM i on 2026-12-24: every build with a mapping was refused |
| A source file has to have the path and name of its source | Otherwise a user could copy any file of the server into a deployment and read it |
| SQL sources are changed in a copy (`deploy/`) | `src/` keeps the original, and a second run starts from it |


## Non-goals

* Deployment to another system
* Pre-deployment checks, notifications, deletion of the build objects
