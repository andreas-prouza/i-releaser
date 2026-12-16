# Read or write is decided by the HTTP method (token scope, CSRF)

- **Status:** finished (2026-12-16, see [solution](#solution); open questions answered 2026-12-16, see [decisions](#decisions-2026-12-16))
- **Type:** security
- **Priority:** P0 (was P1)
- **Found:** 2026-12-15, code review. Reproduced 2026-12-16 with the test web server on Linux: a token with the scope `read` cancels a deployment (`GET /api/cancel_deployment/{id}`), runs a stage (`GET /api/run_stage/...`) and creates a deployment (`GET /api/start_workflow/{wf}`), each `200`. The same requests with `POST` get `403`.
- **Fixed in:** 4.2.0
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


## Requirements

1. **Every route declares its kind** with a decorator next to its function (`@route_kind.read` or `@route_kind.write`), also the handlers of the v2 router: `read` (changes no data) or `write`. A route of the web app without a declaration counts as `write` (deny by default). This includes v1, v2 and pages; custom routes see requirement 6.
   Data of the own session (e.g. the selected project) and the audit entry of a viewed log count as reading, see [open question 4](#open-questions).
2. **Scope `read`** of a token: only routes of the kind `read`, whatever the method. A `write` route answers `403` ("This API token can only read (scope 'read')"). `V1_READ_POSTS` is removed.
3. **CSRF:** with a session cookie, a `write` route needs an `Origin` or `Referer` of the own host, whatever the method (also `GET`). `ACTIONS_WITHOUT_GET` and its `405` are removed.
4. A token with the scope `write` may still call the v1 actions with `GET` (deprecated, removed in the next major version, as decided in [CSRF by a link](csrf-actions-via-get.md)).
5. The middleware finds the route of the request before it is called (the routes of the app, `route.matches(scope)`) and reads its kind. A path without a route stays `404`, as today.
6. Custom routes declare their kind with the same decorator. **Transition:** a custom route without a declaration keeps today's rule (`read` for `GET`, `HEAD`, `OPTIONS`, `write` for other methods) and is listed with a warning on the settings page (like a custom route with an error today), and in the log at the start. With the next major version it counts as `write`.
7. The [MCP server](../features/mcp-server.md) uses the same rule for its tools (each tool declares `read` or `write`).
8. Documentation:
   * [webapi.md](../webapi.md) and [permissions.md](../permissions.md): scope `read` = "reading endpoints", not "`GET`";
   * [scripts.md](../scripts.md): how a custom route declares its kind;
   * [technik.md](../technik.md#csrf): the CSRF section;
   * `CHANGELOG.md`.


## Acceptance criteria

Tests: [tests/test_route_kind.py](../../tests/test_route_kind.py), [tests/test_web_security.py](../../tests/test_web_security.py) (section csrf-actions-via-get), [tests/test_api_v2.py](../../tests/test_api_v2.py) (`test_tokens_with_name_scope_and_expiry`).

- [x] Test: a read token with `GET` on each path of [defect 1](#defects) → `403`, nothing changed (deployment status, no new deployment, queue unchanged).
- [x] Test: a read token with `POST` on reading routes (`get_meta_file_json`, `list_deployments`, `/show_details/...`) → allowed.
- [x] Test: every route of the web app has a kind (the test goes through all routes of the app, so a new route without one fails).
- [x] Test: a custom route without a declaration keeps the rule by its method (transition, requirement 6):
  - [x] `GET` with a read token → allowed; `POST` with a read token → `403`;
  - [x] the settings page lists it with a warning.
- [x] Test: a custom route declared `write`: a read token with `GET` → `403`; `GET` with a session and another origin → `403`; with the own origin → works.
- [x] Test: a v1 action with `GET`, a session and another origin → `403` (no `405` anymore); with the own origin → works.
- [x] Test: a write token still works with `GET` on the v1 actions (with `Deprecation: true`).
- [x] The existing tests pass, including the browser tests (all buttons of the web app work).


## Non-goals

* Removing `GET` of the v1 actions for write tokens (next major version, with v1).
* CSRF tokens (the header check stays, see [technik.md](../technik.md#csrf)).
* `SameSite=Strict` (decided against in [CSRF by a link](csrf-actions-via-get.md)).


## Solution

* [route_kind.py](../../webapp/web_modules/route_kind.py): the decorators `@route_kind.read` and `@route_kind.write` set the attribute `route_kind` on the function of the route.
  [routes.py](../../webapp/routes/routes.py), [api_v2.py](../../webapp/routes/api_v2.py), [mcp.py](../../webapp/routes/mcp.py) and [initial.py](../../webapp/routes/initial.py) (`/docs`, `/openapi.json`) declare every route.
* [webmiddleware.py](../../webapp/routes/webmiddleware.py) `get_route_kind`: the first route of the app with `Match.FULL` (path and method), as the router finds it; its declaration, else for a custom route its method, else `write`.
  `V1_READ_POSTS` and `ACTIONS_WITHOUT_GET` are removed.
* [index.py](../../webapp/index.py) `load_custom_routes` registers the routes of each custom route file; those without a declaration are logged with a warning and listed on the settings page (`/settings`, like a custom route with an error).

```mermaid
flowchart TD
    R[Request] --> F{"Route with this path<br>and method?"}
    F -- no --> N["kind: none<br>the router answers 404 / 405, nothing runs"]
    F -- yes --> D{"declared?<br>@route_kind.read / .write"}
    D -- yes --> K[its kind]
    D -- no --> C{custom route?}
    C -- yes --> M["GET, HEAD, OPTIONS: read<br>others: write<br>(warning, transition)"]
    C -- no --> W["write (deny by default)"]
    K --> A{authentication}
    M --> A
    W --> A
    A -- "session cookie" --> S{"write or not GET/HEAD/OPTIONS?"}
    S -- yes --> O{"Origin / Referer<br>of the own host?"}
    O -- no --> X1[403]
    O -- yes --> OK[route runs]
    S -- no --> OK
    A -- "token, scope read" --> T{write?}
    T -- yes --> X2["403 (scope 'read')"]
    T -- no --> OK
    A -- "token, scope write" --> OK
```

Decisions of the implementation:

* **No route, or the wrong method** (no `Match.FULL`): no kind, the middleware lets the router answer `404` or `405`. Nothing runs, so nothing needs to be refused. Example: `POST /api/get_meta_file_json/1/../../cancel_deployment/1` with a read token is now `404` (before: `403`).
* **The CSRF check stays for every method other than `GET`, `HEAD`, `OPTIONS`**, also for `read` routes: nothing is checked less than before. New is the check for `write` routes with `GET`; it replaces the `405`.
* **Also `read`:** `/login` (the login form, the session isn't logged in yet), `/project/{project}` (the selected project of the own session), `/log/...` and `/settings/audit.csv` (only the audit entry of the view). `GET /api/start_workflow/{wf}` is `write`.
* **The MCP server route** (`POST /mcp`) is `read`: it checks the scope of the token per tool (`kind` of the tool, [mcp-server.md](../features/mcp-server.md)).
* **A test goes through all routes of the app** (`test_every_route_of_the_web_app_declares_its_kind`): a new route without a declaration fails the tests instead of being `write` unnoticed.


## Decisions (2026-12-16)

* **Decorator** next to the function of the route, also for the v2 router and custom routes (question 1).
* **Custom routes without a declaration: a transition** (question 2). They keep the rule by their method and get a warning on the settings page; `write` by default comes with the next major version. Installations with custom routes add the declaration with this update.
* **Same-origin check for every `write` route with a session, whatever the method** (question 3). `ACTIONS_WITHOUT_GET` and its `405` are removed.
* **Pages with `GET` and `POST` count as `read`** (question 4, checked in the code): `/`, `/list-objects`, `/user`, `/workflows`, `/settings`, `/show_details/...` only read with `POST` too; `/project/{project}` only changes the selected project of the own session; `/log/...` only writes the audit entry `log_viewed`.
* **P0** (question 5): reproduced, and read tokens (dashboards, monitors, the OBI extension) are spread more widely than write tokens.


## Open questions

All answered 2026-12-16, see [decisions](#decisions-2026-12-16).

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
