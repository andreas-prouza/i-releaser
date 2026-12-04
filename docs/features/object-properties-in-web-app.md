# Properties of objects in the web app

- **Status:** finished (2026-12-04; tested with `tests/test_deployment_page.py`, `tests/test_four_eyes_check.py`, `tests/test_web_browser_deployment.py`, not on IBM i)
- **Type:** feature
- **Priority:** P2
- **Source:** request of 2026-12-04


## Current situation

* Each deploy object has `properties` (JSON, column `deploy_objects.properties`), e.g. from the compile list of an OBI build list (`scripts/obi.py`): `SET_LIBL`, `remote-base-dir`. The [DB deployment](../db-deployment.md) sets `db_deployment` (`prepared`, `deployed`).
* The deployment page doesn't show them. Changing them is only possible in the database.
* The objects table calls the library of the object `Target library`. It's the library the object comes from (the development library), not the one it goes to (that's `Production library`).


## Feature

* Objects table: the column `Target library` is now `Source library` (also in the history of an object of the object list).
* New column `Properties`: a button with the number of properties. It opens a dialog (more parts: [details of objects](object-details-in-web-app.md)):
  * the object: production library, source library, level, source, source only, status;
  * the properties as highlighted JSON with a copy button, or `This object has no properties`;
  * `Edit level and properties`, disabled with the reason if the user can't edit them.
* `Edit level and properties` (see [details of objects](object-details-in-web-app.md)) opens a text area with the properties as JSON (without `db_deployment`), checked before saving (valid JSON, an object). After saving: a toast, the dialog with the new properties, the table refreshed.

```mermaid
sequenceDiagram
    actor U as User
    participant P as Deployment page
    participant S as Web app
    U->>P: Properties button of a row
    P->>U: Dialog: object, properties, Edit
    U->>P: Edit properties, Save
    P->>S: PATCH /api/v2/deployments/{id}/objects/{object_id}
    S->>S: permission, status, 2FA code, keep db_deployment
    S->>S: save, history entry, four-eyes approval invalid
    S->>P: stored properties
    P->>U: toast, dialog with the new properties
```

### Rules

* Permission `edit-current-workflow` (new, per workflow). Meant for changes to deployments which are under way; other areas may use it later.
* Properties go into commands (e.g. `SET_LIBL` and `remote-base-dir` into the PASE commands of `scripts/obi.py`, not quoted). Whoever can edit them can run commands as the user of the steps. So the permission is separate from `run` and `edit-custom-data`, and the change needs a recent code of the [two-factor authentication](../permissions.md#two-factor-authentication) (step-up), as an approval.
* As the `Ready` switch: not in finished or canceled deployments, not for finished objects (`409`).
* `db_deployment` is shown, but can't be changed: the body must not contain it (`422`), the stored value is kept.
* Body: a JSON object, names not empty, at most 16 KB (`422`).
* The history of the deployment gets `edit_object` with the names of the changed properties (not the values). Without a change: no entry.
* The [four-eyes check](../permissions.md#four-eyes-check) covers the properties: a change makes an approval invalid. `db_deployment` is not part of it, because the steps of the DB deployment set it while the deployment runs.


## Acceptance criteria

- [x] Test: `GET /api/deployment_objects/{id}` has `source`, `properties` and `edit_reason` (`test_deployment_objects`, `test_edit_object_properties`).
- [x] Test: change the properties; `db_deployment` kept; unchanged: no history entry; `db_deployment` in the body, not an object, empty name, too large: `422`; unknown object `404`; finished object and canceled deployment `409`; without `edit-current-workflow` `403` (`test_edit_object_properties`).
- [x] Test: a change of the properties makes an approval invalid, a change of `db_deployment` doesn't (`test_change_of_object_properties_after_the_approval_needs_a_new_one`).
- [x] Browser test: column `Source library`; dialog with the properties as text (no HTML); edit with invalid JSON → message; save → toast, dialog with the new properties, `db_deployment` kept; finished object: `Edit` disabled with the reason (`test_object_properties_dialog_and_edit`).
- [x] Docs: [permissions](../permissions.md), [Web API](../webapi.md), [DB deployment](../db-deployment.md#security), [installation](../installation.md), [deployment page](web-ui-deployment-page.md#objects).


## Implementation (2026-12-04)

* Use case `deployments.change_object` (permission, status, step-up after the permission check, history, four-eyes); Web API v2 `PATCH /api/v2/deployments/{id}/objects/{object_id}` with `properties` (and `level`, see [details of objects](object-details-in-web-app.md)). No v1 path: v1 is deprecated.
* The object is addressed by its id (unique), not by library, name and type.
* `four_eyes.get_content_hash`: the properties without `db_deployment` belong to an object. Objects without properties give the same hash as before, so approvals of them stay valid after the update. Approvals of objects with properties, given before the update, become invalid once.
* Page: `pages/deployment-objects.js`, dialog `#object-dialog` in `overview/show-deployment.html`. The values are set with `textContent`. Editing is a SweetAlert2 dialog; the Bootstrap dialog is closed before, because its focus trap would take the focus of the text area.
* A stage which is running keeps the properties it has loaded; the change applies to the steps which load the deployment after it.
  If a running step of the DB deployment sets `db_deployment` of the same object at the same time, it stores its own copy of the properties and the change is lost (the history entry stays). Edit properties while no stage runs.


## Notes for the update (also in the CHANGELOG)

* Nobody has the new permission `edit-current-workflow` after the update.
* Approvals of the four-eyes check for deployments whose objects have properties become invalid once.


## Non-goals

* Editing single properties in a form (key and value fields): values can be nested JSON.
* Validating the values (e.g. `SET_LIBL` as a list of library names): the permission protects them.
* Adding or removing objects.


## Open questions

None.
