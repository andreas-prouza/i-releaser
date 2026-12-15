# Read or write is decided by the HTTP method (token scope, CSRF)

- **Status:** draft (see [open questions](#open-questions))
- **Type:** security
- **Priority:** P1
- **Found:** 2026-12-15, code review (not reproduced: the test web server doesn't run on Windows, `fcntl`)
- **Confidential:** don't publish before the fix is released


## Current situation

i-Releaser chooses the HTTP method by the purpose of a request, not by whether it reads or writes: `POST` is also used to read, e.g. when the parameters don't fit into a `GET`.
The [webmiddleware](../../webapp/routes/webmiddleware.py) still decides read or write by the method:

* **Scope of an API token** (`check_session`): a token with the scope `read` may send `GET`, `HEAD` and `OPTIONS` (`SAFE_METHODS`), plus the `POST` paths of the list `V1_READ_POSTS`.
* **CSRF** (`check_session_request`): a request with a session cookie needs an `Origin` or `Referer` of the own host only for other methods than `GET`, `HEAD` and `OPTIONS`. `ACTIONS_WITHOUT_GET` refuses `GET` with a session for the v1 actions (see [CSRF by a link](csrf-actions-via-get.md)).
  The session cookie has `SameSite=Lax` ([server_sessions.py](../../webapp/web_modules/server_sessions.py)), so the browser sends it when a link of another site is followed.

Two hand-made lists (`V1_READ_POSTS`, `ACTIONS_WITHOUT_GET`) correct the rule for some paths. Every other route, including new ones and [custom routes](../scripts.md), is read or write only by its method.


## Defects

1. **A token with the scope `read` can change data with `GET`.** These v1 routes still accept `GET` for API clients ([webapp/index.py](../../webapp/index.py), decision of [CSRF by a link](csrf-actions-via-get.md)), and for a token only the scope check applies:

   | Path | Action |
   |---|---|
   | `/api/run_stage/{id}/{stage_id}/{option}` | Run a stage, also a production stage |
   | `/api/cancel_deployment/{id}` | Cancel a deployment |
   | `/api/cancel_job/{job_id}` | Remove a run from the queue |
   | `/api/reset_stage_status/...`, `/api/reset_last_finished_stage/...`, `/api/reset_deployment_status/...` | Reset status |
   | `/api/set_check_error/...` | Turn off the error check of a step |
   | `/api/create_deployment/...`, `/api/start_workflow/{wf}` | Create a deployment |

   Example: `GET /api/cancel_deployment/123` with `Authorization: Bearer <read token>` passes the middleware (`GET` is in `SAFE_METHODS`). Then [routes.cancel_deployment](../../webapp/routes/routes.py#L763) cancels the deployment, if the user of the token has the permission `cancel workflow`.
   Read tokens are meant for dashboards, monitors and the OBI extension: they are spread more widely than write tokens. The test `test_read_token_gets_403_for_every_change` only covers v2, so it doesn't find this.
2. **Custom routes which change data with `GET`:**
   * a read token may call them;
   * with a session, a link from another site can call them (CSRF, `SameSite=Lax`).
   [scripts.md](../scripts.md) only advises "Actions use `POST`"; nothing checks it.
3. **Reads with `POST` are refused for a read token**, unless the path is in `V1_READ_POSTS`. This affects the pages registered with `GET` and `POST` (e.g. `/show_details/...`, `/log/...`) and custom routes which read with `POST`.
4. **Maintenance:** a new route is read or write without anyone deciding it. The two lists have to be kept up to date by hand.


## Requirements (proposal)

1. **Every route declares its kind:** `read` (changes no data) or `write`. A route without a declaration counts as `write` (deny by default). This includes v1, v2, pages and custom routes.
   Data of the own session (e.g. the selected project) counts as reading, see [open question 4](#open-questions).
2. **Scope `read`** of a token: only routes of the kind `read`, whatever the method. A `write` route answers `403` ("This API token can only read (scope 'read')"). `V1_READ_POSTS` is removed.
3. **CSRF:** with a session cookie, a `write` route needs an `Origin` or `Referer` of the own host, whatever the method (also `GET`). `ACTIONS_WITHOUT_GET` is removed, or kept only for the `405` message (see [open question 3](#open-questions)).
4. A token with the scope `write` may still call the v1 actions with `GET` (deprecated, removed in the next major version, as decided in [CSRF by a link](csrf-actions-via-get.md)).
5. The middleware finds the route of the request before it is called (the routes of the app, `route.matches(scope)`) and reads its kind. A path without a route stays `404`, as today.
6. Custom routes declare their kind with the same helper. One without a declaration counts as `write` and is listed with a warning on the settings page (like a custom route with an error today).
7. The [MCP server](../features/mcp-server.md) uses the same rule for its tools (each tool declares `read` or `write`).
8. Documentation:
   * [webapi.md](../webapi.md) and [permissions.md](../permissions.md): scope `read` = "reading endpoints", not "`GET`";
   * [scripts.md](../scripts.md): how a custom route declares its kind;
   * [technik.md](../technik.md#csrf): the CSRF section;
   * `CHANGELOG.md`.


## Acceptance criteria (proposal)

- [ ] Test: a read token with `GET` on each path of [defect 1](#defects) → `403`, nothing changed (deployment status, no new deployment, queue unchanged).
- [ ] Test: a read token with `POST` on reading routes (`get_meta_file_json`, `list_deployments`, `/show_details/...`) → allowed.
- [ ] Test: every route of the web app has a kind (the test goes through all routes of the app, so a new route without one fails).
- [ ] Test: a custom route without a declaration is treated as `write`:
  - [ ] read token → `403`;
  - [ ] session with another origin → `403`;
  - [ ] the settings page lists it.
- [ ] Test: a custom `write` route with `GET`, a session and another origin → `403`. With the own origin → works.
- [ ] Test: a write token still works with `GET` on the v1 actions (with `Deprecation: true`).
- [ ] The existing tests pass, including the browser tests (all buttons of the web app work).


## Non-goals

* Removing `GET` of the v1 actions for write tokens (next major version, with v1).
* CSRF tokens (the header check stays, see [technik.md](../technik.md#csrf)).
* `SameSite=Strict` (decided against in [CSRF by a link](csrf-actions-via-get.md)).


## Open questions

1. **How a route declares its kind:**
   * a decorator on the function (e.g. `@route_kind.read`), next to the code;
   * an argument of `add_api_route`;
   * a table in `index.py`.

   Proposal: the decorator; for v2 the same decorator on the handlers of the router.
2. **Custom routes without a declaration:** count as `write` at once (proposal, with a warning on the settings page)? Or a transition with only the warning?
   At once means: a custom `GET` page without a declaration can't be opened anymore with a read token or from a link of another site.
3. **`GET` with a session on a `write` route:** answer `405`, as today for the v1 actions? Or allow it with the same-origin check?
   Proposal: the same-origin check for all methods, then `405` is no longer needed.
4. **Pages registered with `GET` and `POST`** (`/`, `/user`, `/settings`, `/workflows`, `/show_details/...`, `/log/...`, `/project/{project}`): what do they do with `POST`? To check in the implementation.
   Proposal: if they only change the own session (selected project, filters), they count as `read`.
5. **Priority:** P1 (a read token can run a stage, if its user may) or P0?
