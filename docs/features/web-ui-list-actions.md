# Cancel and delete in the deployment list

- **Status:** finished (2026-12-24; tested with `tests/test_delete_deployment.py` and `tests/test_web_browser_lists.py`, not on IBM i)
- **Type:** feature
- **Priority:** P2
- **Source:** request of 2026-12-24
- **Depends on:** [Lists](web-ui-lists.md), [Data retention](data-retention.md)


## Goal

Cancel or delete several deployments in the deployment list, without opening each of them. Until now a deployment could only be canceled on its page, and only the [data retention](data-retention.md) removed deployments.


## Feature

```
[ Open | All ]  [Cancel (1)] [Delete (1)]                     [search ...]
[ ]  Version    Status      Workflow       Stage
[x]  Version 6  [failed]    deploy_2_test  DEPLOY · failed
[x]  Version 5  [canceled]  deploy_2_test  –
```

* Each button shows for how many of the selected deployments its action is possible. If for none, it's disabled with the reason as tooltip.
* The dialog names the deployments, and the selected ones which are left out with the reason.
* The deployments are sent one after the other. If one fails, the others are still done, and the errors are shown.
* Both buttons are always shown. Without the permission for any workflow of the list a button is disabled, with the tooltip `Needs the permission '...'`. Without both permissions there are no checkboxes.
* Another page, filter or search clears the selection.

```mermaid
flowchart TD
    A[DELETE /api/v2/deployments/id] --> B{Permission delete workflow?}
    B -- no --> X[403]
    B -- yes --> C{Recent 2FA code, if set up?}
    C -- no --> Y[403 step_up: ask for the code]
    C -- yes --> D{Finished or canceled, no running stage,<br/>not the newest finished one,<br/>no change for C_DELETE_MIN_AGE_MONTHS?}
    D -- no --> Z[409 with the reason]
    D -- yes --> E{C_RETENTION_ARCHIVE?}
    E -- yes --> F[Archive in var/archive/project/]
    E -- no --> G
    F --> G[Remove rows and meta directory]
    G --> H[Audit log: data_removed]
```


## Acceptance criteria

- [x] Test: a canceled deployment without a change for 6 months is deleted with its rows and its directory, archived with `C_RETENTION_ARCHIVE`, and recorded in the audit log
- [x] Test: `409` for an open deployment, a change in the last 6 months, a running stage and the newest finished deployment of a project
- [x] Test: `C_DELETE_MIN_AGE_MONTHS` changes the age without a restart; 0: at once; a negative value is refused
- [x] Test: `403` without `delete workflow` for the workflow, and with an API token
- [x] Test: both buttons are always there, disabled with the reason without their permission; the reason of each deployment
- [x] Browser test: select, cancel and delete; an impossible one is left out; another filter clears the selection


## Decisions (2026-12-24)

| Decision | Why |
|---|---|
| New permission `delete workflow`, nobody has it after the update | Deleting can't be undone; `cancel workflow` is given to more people |
| Only finished or canceled deployments, at least 6 months old | Requested. Setting `C_DELETE_MIN_AGE_MONTHS` (default 6, 0: at once), in `etc/settings.py` or `Administration` → `Settings` |
| The age counts from the last change, not from the creation | As the data retention. A deployment which was canceled today stays for this time |
| The newest finished deployment of a project stays | As the data retention: it shows what is in production |
| Both buttons are shown to everybody | Requested: a hidden button doesn't tell that a permission is missing |
| Archive only with `C_RETENTION_ARCHIVE` | One setting for both ways |
| Session only, with step-up | As `Remove now` of the data retention |
| A lock over all processes around archive and removal | Two removals of the same deployment would overwrite its archive with an empty one |


## Non-goals

* Restoring a deleted deployment
* Deleting on the deployment page
