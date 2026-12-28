# Technical notes

<a id="entwicklung"></a>

## Development

### Tests

```bash
.venv/bin/pip install -r requirements-dev.txt   # once
.venv/bin/pytest
```

* Tests are in `tests/` and don't need an IBM i. Tests which do are marked with `@pytest.mark.ibmi` and not run by default.
* They run in parallel with `pytest-xdist` (`pytest.ini`: `-n auto --dist loadfile`): one process per CPU, the tests of one file in the same process. About 2 minutes instead of 7½. `-n 0` runs them in one process (to debug a test, or with `breakpoint()`).
* Browser tests (`@pytest.mark.browser`, `tests/test_web_browser.py`, `tests/test_web_browser_deployment.py`; fixtures in `tests/conftest.py`) open the web app in Chromium with Playwright. They run with every `pytest` where Playwright and its browser are installed (`.venv/bin/python -m playwright install chromium`, once, about 150 MB outside the repository) and are skipped otherwise, e.g. on IBM i. Only them: `.venv/bin/pytest -m browser`.
  A browser test fails on a script error, an error in the console, a failed request and a request to another server (`Page_Watch` in `tests/browser_tools.py`).
* The screenshots of `README.md` are made from test data: `.venv/bin/python tests/screenshots.py` writes `docs/img/*.png` (`--out <dir>` to compare first). It runs the web app with own workflows, deployments and the [rollback example](scripts.md#scripts-of-custom-templates), and replaces the directory of the test copy. A browser test checks that it makes every picture of `README.md`.
* `tests/web_server.py` runs the real web app for a test: a copy of the repository in a temporary directory, with its own configuration and database.
  `Client` behaves like a browser (session cookie, `Origin` header).
* Other tests use a temporary database and meta directory: `db_tools.use_temp_db(self)` in `setUp` of a `unittest.TestCase`, or the fixture `temp_db` (`tests/db_tools.py`, `tests/conftest.py`). It's removed with `addCleanup`, also if `setUp` fails.
* No fixed `sleep` to wait for something: `wait_until(condition)` of `tests/web_server.py` (or `Client.wait_for_stage`). A `sleep` only where a time has to pass (e.g. "the watchdog doesn't start it during 3 seconds"), with a comment.
* Tests never use the real `var/`, `etc/` or `meta/` of an installation.
* `.github/workflows/tests.yml` runs the tests and `pip-audit` for every push and pull request.

Security check of the dependencies: `.venv/bin/pip-audit -r requirements.txt`. It reports 5 advisories of `starlette` which don't apply, see [known vulnerabilities](#known-vulnerabilities).

### Database updates

The database stores its schema version in `PRAGMA user_version`, independent of the application version and the configuration.

To add an update: add a function to `modules/db/updates/`, add it to `app_sqlite.get_updates()` and raise `SCHEMA_VERSION`.
For a new column, also add it to `create_tables`: a new database starts with the current version and runs no updates.

`check_updates` runs at the start of the web app, under a lock (gunicorn starts several workers). It makes a backup first and restores it if an update fails.
The processing service only checks the version.

No Alembic: it would be a new package, for a handful of small updates.

### Version

The application version is in the file `VERSION`. It has to match the newest version in `CHANGELOG.md` (there is a test). Changes which aren't released yet are above it under `# [Unreleased]`.


## Decisions

### User of a request

`modules/current_user.py` keeps the user in a `ContextVar`, so concurrent requests can't see each other's user. A thread doesn't inherit the context: `run_current_stage_as_thread` uses `contextvars.copy_context().run`.

### Saving a deployment

Each run of a stage has its own copy of the deployment. To keep copies from overwriting each other:

* Objects remember the values they were loaded with (`saved_values`), and `app_sqlite.update_changes` only writes changed columns.
* Shared data is changed in the database, not in the copy: `stage_data.claim_stage` (a stage can only be started once), `stage_data.activate_stage` (only `new` → `ready`), `meta_file_data.claim_finished`, `meta_file_data.change_custom_data`.
* `Meta_File.refresh_state` takes over status of deployment and stages from the database, before decisions are made. It overwrites these values in memory, so save first.
* The status of a deployment after a run follows from its stages (`set_status_after_stage_run`).
* The status of deploy objects: the last write wins per object.

### Parallel steps

`modules/parallel_steps.py` runs the steps of a group in a `ThreadPoolExecutor` (standard library, no new package). The commands are processes, the threads only wait for them.

* The running group is a `ContextVar` and not an attribute of `IBM_i_commands`: scripts create an instance per function. Each run of a stage and each `SCRIPT` step has its own scope, so sub-steps can't end the group of the stage.
* A step doesn't set its stage to `failed`: a failed stage can be run again, also while other steps of the group are still running. `_run_current_stage` sets it after the run has ended.
* All parallel steps share one `Meta_File`, so `save` takes a lock. Usually the first update of a save locks the database anyway, but not if nothing has changed for this save: two saves at the same time could add the same new sub-step twice.
* The history log of a deployment is bound to the context instead of the thread, so it contains the log entries of the parallel steps.

### Errors

`modules/errors.py` contains the errors which are meant for the caller, with their HTTP status. `WebMiddleware.get_error_response` creates all error responses, so route handlers don't catch exceptions.
Other exceptions are unexpected: the caller gets a general message with an id, the details are in the log.

### Web requests

Route handlers are plain functions (FastAPI runs them in threads), so blocking work doesn't stop other requests. Handlers have to be thread safe.

### Login and sessions

* The sign-on on the IBM i (ODBC connect) runs in its own thread pool (`app_login.check_sign_on`), with the login timeout of the driver and a limit per process (`C_LOGIN_MAX_PARALLEL`). The event loop of the worker keeps answering other requests ([blocking login](bugfixes/blocking-login-in-middleware.md)). Session files and the login failures are read in threads too.
* A failed sign-on counts for the user only if the IBM i has checked the password (not for a timeout, SQLSTATE `HYT00`), because only these count for `QMAXSIGN` ([login can disable profiles](bugfixes/login-can-disable-ibm-i-profiles.md)). The block of a user has no time limit: the IBM i counts failures in a row until the next successful sign-on as well.
* A session file is only written when its data changes, and to extend the session at most once a minute (`TOUCH_INTERVAL`). A file which doesn't exist anymore (logout, expired) is never written again: only a new session (login) creates one ([logout undone](bugfixes/logout-undone-by-concurrent-request.md)).
* A failed login stores nothing: the message goes to the login page of the same request (`request.state.login_error`).
* Requests of the page itself (live updates, header `X-Background: 1`, `/api/watch_state`) don't extend the session.
* The session cookie has no `Max-Age`: the browser forgets it when it's closed; the server ends the session after 1 hour without a request and after 12 hours in any case.
* Logout only with `POST` (button in the navigation); `GET /logout` shows the button.

### Two-factor authentication

* TOTP (RFC 6238) is implemented with the standard library (`modules/totp.py`), tested with the test vectors of the RFC. Only the QR code needs a package (`qrcode`, SVG as data URI in an `<img>`: no HTML from data).
* The secrets are in the table `user_mfa` of `var/app.sqlite`, not encrypted: the key would be on the same system. The database file is only readable by the profile of i-Releaser.
* The code is checked before the password goes to the IBM i, but only used up after a successful sign-on (`two_factor.check_login_code`, `use_login_code`): a wrong password doesn't cost a recovery code. A used time step is stored (`last_step`), so a code is accepted only once.
* Step-up: `two_factor.require_recent_code` raises an error with `step_up`; `app/api.js` asks for the code (`app/dialogs.js`, `ask_code`) and sends the request again. In a dialog of `confirm_action` the dialog closes first, then the code is asked and the action runs again.
* Not on IBM i 7.5: the integrated MFA of IBM i needs 7.6 (see the [options](features/two-factor-authentication.md#options)).

### Notifications

```mermaid
flowchart LR
  E["hooks.emit<br/>(run of a stage, web request)"] -->|notify: INSERT| O[("table notifications<br/>(outbox)")]
  O -->|claim: conditional UPDATE| S1["sender thread<br/>of the process"]
  O -->|"every 30 s: retries,<br/>messages of ended processes"| S2["sender thread<br/>of each web app worker"]
  S1 --> M["mail server / webhook"]
  S2 --> M
```

* A message is first written to the table `notifications` (outbox), then sent by a thread: the stage never waits for a mail server, and a job process which ends doesn't lose its messages. Details in the [feature](features/notifications.md#decisions-2026-11-24).
* The main process of the processing service has no thread of the sender (`notifications.disable_sender`): it forks the job processes, and a fork of a process with threads can hang. Forked processes reset the state of the sender (`os.register_at_fork`).
* Standard library for e-mail (`smtplib`, `email`), `requests` for webhooks. Redirects of a webhook aren't followed. Errors of a webhook never contain its URL.

### CSRF

For requests with a session cookie, `WebMiddleware.check_session_request` requires an `Origin` or `Referer` of the own host for every route which writes, whatever its method (also `GET`, which the v1 actions still accept for API clients), and for every method other than `GET`, `HEAD`, `OPTIONS`. API tokens aren't sent automatically by browsers, so requests with a token don't need this.
No CSRF token: the header check needs no changes in the pages, and all current browsers send `Origin` with `POST`.

Whether a route reads or writes ([route kind](glossar.md)) is declared next to its function with `@route_kind.read` or `@route_kind.write` ([route_kind.py](../webapp/web_modules/route_kind.py)), not decided by the HTTP method. The middleware finds the route of the request as the router does (`route.matches(scope)`, `Match.FULL`) and reads its declaration. The same kind decides the scope `read` of an API token. A route of the web app without a declaration counts as `write`, and a test fails for it; a custom route without one follows its method for now, with a warning. Details: [token-scope-by-http-method.md](bugfixes/token-scope-by-http-method.md#solution).

### Content-Security-Policy

Every HTML page is sent with

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self';
    connect-src 'self'; media-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

and every response with `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: DENY` (`webmiddleware.CacheControlMiddleware`).

* The browser runs only script files of the web app: no inline scripts, no `on...=` attributes, no `eval`. A value which gets into a page as HTML can't run as a script. The [rules](features/web-ui-scripts.md#rules) for templates and scripts are checked by `tests/test_web_scripts.py`, without exceptions.
* `style-src 'unsafe-inline'`: SweetAlert2 and bootstrap-table set `style` attributes. Styles can't run code.
* `/docs` starts Swagger UI with a script file (`swagger-init.js`), not with the inline script of FastAPI: no nonce is needed.
* `C_CSP_REPORT_ONLY = True` in `etc/settings.py` sends the policy as `Content-Security-Policy-Report-Only`: violations are reported in the console of the browser, not blocked. For the time an installation moves its custom templates.
* `Strict-Transport-Security` is set by the [reverse proxy](installation.md#reverse-proxy).
* The browser tests run with the policy: a violation is an error in the console and fails the test. Playwright's `wait_for_function` uses `eval` and is blocked; the tests use `browser_tools.wait_until`.

### Files of the web pages

No page loads anything from another server (`tests/test_web_pages.py`). Libraries are files in `webapp/static/assets/`.
`/docs` is an own route with the local Swagger UI, `/redoc` is turned off (`initial.py`).
To update Swagger UI: `npm pack swagger-ui-dist@<version>`, copy `swagger-ui-bundle.js`, `swagger-ui.css` and the licenses, remove the `sourceMappingURL` lines.

### Values in web pages

Values are never written into inline JavaScript (`onclick="f('{{ value }}')"`): the browser decodes `&#39;` before it runs the handler.
Handlers read `data-*` attributes; scripts build HTML with the DOM (`textContent`), `escape_html` (`app/dom.js`) only where a library needs HTML text (bootstrap-table formatters). Python uses `html.escape`. No `|safe` for data.

### Deployment page

`web_modules/deployment_view.py` prepares all data of the page: actions with their permission (disabled with the reason), the attention bar, the selected stage, the steps of a stage grouped (parallel groups, folded runs of finished steps). `web_modules/stage_flow.py` computes the layout of the flow (columns, rows, connections as SVG paths). The templates (`overview/deployment/macros.html`) decide nothing.
The steps of a stage are a part of the page (`GET /show_details/{id}/stage/{stage_id}`), loaded by `pages/deployment.js` when a stage is selected and when its state changes (auto refresh).

### Scripts of the web pages

Scripts are files: ES modules in `webapp/static/assets/js/` (`app/` the helpers, `pages/` one file per page), without a build step. Templates contain only `<script src>` and data blocks (`<script type="application/json">`), no `on...=` attributes ([rules](features/web-ui-scripts.md#rules)).
`tests/test_web_scripts.py` checks the rules for all templates, without exceptions (since the [modernization](features/web-ui-modernization.md) is finished).
`app/api.js` is the one `fetch` of the pages: errors of the server become exceptions with the server's message, `401` shows `Your session has ended`. It sends `X-Requested-With: fetch`, so the web app answers errors as JSON also for parts of pages (`WebMiddleware.wants_html`). `app/theme.js` is the only script in `<head>`: it sets the theme before the page is drawn.

### Placeholders

`modules/placeholders.py` replaces only known placeholders. `PASE` values are quoted depending on the position in the command (outside of quotes, in `'...'`, in `"..."`). `QSYS` values from users are checked instead of quoted, as they can be inside or outside of a CL string.

### Request path

The middleware decides on `request.scope['path']` (`get_path`), the path the router uses. `request.url` is built with the `Host` header, which the client chooses.

### FastAPI and pydantic

`pydantic` 2 doesn't install on IBM i: `pydantic-core` needs Rust (checked 2026-11-04).
So `fastapi` stays at 0.125.0, the newest version with `pydantic` 1, and with it `starlette` at 0.50.0.
If this line gets new advisories, the way out is plain Starlette 1.x without FastAPI. That needs a replacement for what uses FastAPI and `pydantic` 1: the body models and `Depends` of the Web API v2 (`routes/api_v2.py`, with the OpenAPI description of `/docs`) and the arguments of the MCP tools (`web_modules/mcp_tools.py`).

### MCP server

The [MCP server](mcp.md) (`webapp/routes/mcp.py`, tools in `webapp/web_modules/mcp_tools.py`) is written by hand, without a package:
the official SDK (`mcp`) needs `pydantic` 2, see [FastAPI and pydantic](#fastapi-and-pydantic). The local clients (Claude Code, VS Code) only need
`initialize`, `ping`, `tools/list` and `tools/call` over one `POST` with a JSON answer (stateless, no SSE). A new version of the MCP
specification is added to `PROTOCOL_VERSIONS` after checking what it changes ([feature](features/mcp-server.md#decisions)).

* The arguments of a tool are pydantic 1 models (`extra = 'forbid'`): they are checked before the tool runs and give its `inputSchema`.
* Each tool declares `kind` `read` or `write`; the default is `write`. A token with the scope `read` only gets the tools of the kind `read`.
  The scope is not decided by the HTTP method: every call is a `POST /mcp` ([token scope by HTTP method](bugfixes/token-scope-by-http-method.md)).
* The result of a tool is JSON as text (`content`), written like the Web API (`DateEncoder`), without `structuredContent`: the clients would show the data twice.

### Search of deployments

The custom data is stored compressed (`meta_files.custom_data`). So its values are also in `meta_files.search_text`, as text in lower case, one value
per line, at most 4 KB (`modules/db/search_text.py`). Short values come first and each value once, without the old compile list `compiles`: the cut at 4 KB
only drops long values, never a ticket or commit behind them. It is written with the custom data: when a deployment is created, saved, or its custom data changes
(`meta_file_data._get_values`, `add_meta_file`, `change_custom_data`). The database update 9 fills it for existing deployments.
The search (`deployment_list_data.get_page`) needs each word in project, version, workflow, commit or search text, with `LIKE` (no index: a few thousand deployments).

### Known vulnerabilities

`pip-audit` reports these advisories of `starlette` 0.50.0. The CI ignores them (`.github/workflows/tests.yml`):

| Advisory | Why ignored |
|---|---|
| PYSEC-2026-161: `request.url` built with the `Host` header | The middleware uses the router path, see [request path](#request-path) |
| PYSEC-2026-248: `request.url.hostname` can be changed by the path | Not used |
| PYSEC-2026-249: no limits for urlencoded forms | The only form, the login, is limited to 4 KB before it's read (`LOGIN_FORM_MAX_BYTES` in `webmiddleware.py`) |
| PYSEC-2026-2280: `HTTPEndpoint` calls any method | Not used |
| PYSEC-2026-2281: `StaticFiles` SSRF | Windows only |

Before using one of these features (or a new form), upgrade or check again.


<a id="package-prüfung"></a>

## Package review

Criteria: see [architecture.md](architecture.md). Checked on 2026-11-01.

| Package | Used for | Stars | Forks | Result |
|---|---|---|---|---|
| `pytest` | Tests (`requirements-dev.txt`) | 14659 | 3583 | OK |
| `pip-audit` | Check of the dependencies (`requirements-dev.txt`) | 1389 | 149 | OK |
| `playwright` 1.65.2 (`microsoft/playwright-python`, Apache-2.0, checked 2026-11-19) | Browser tests (`requirements-dev.txt`) | 15115 | 1258 | OK |
| `jsonschema` 4.17.3 (`python-jsonschema/jsonschema`, MIT; checked 2026-11-24) | Test of the JSON schemas in `docs/schema/` (`requirements-dev.txt` only) | 4998 | 730 | OK |
| `pytest-xdist` 3.8.0 (`pytest-dev/pytest-xdist`, MIT, active; checked 2026-11-24) | Runs the tests in parallel (`requirements-dev.txt` only, `pytest.ini`); its dependency `execnet` is part of pytest-dev too | 1934 | 307 | OK |
| `ruff` 0.17.6 (`astral-sh/ruff`, MIT; checked 2026-11-24) | Lint (`requirements-dev.txt` only, rules in `pyproject.toml`, [code quality](features/code-quality-tooling.md)) | 51400 | 2775 | OK |
| `pytest-timeout` 2.4.0 (`pytest-dev/pytest-timeout`, MIT; checked 2026-11-24) | A time limit per test (`requirements-dev.txt` only, `pytest.ini`) | 264 | 82 | OK |
| `coverage` 7.17.5 (`coveragepy/coveragepy`, Apache-2.0; checked 2026-11-24) | Coverage of the tests (`requirements-dev.txt` only, `pyproject.toml`) | 3433 | 567 | OK |
| `qrcode` 8.2 (`lincolnloop/python-qrcode`, BSD, pure Python, no dependencies; checked 2026-11-23) | QR code of the [two-factor authentication](features/two-factor-authentication.md) (`requirements.txt`), as SVG without Pillow | 4960 | 752 | OK |
| `swagger-ui-dist` 5.35.0 (JavaScript, `webapp/static/assets/swagger-ui/`, checked 2026-11-17) | `/docs`, instead of the copy FastAPI loads from a CDN | 29085 | 9245 | OK |

Removed: `starsessions` and `aiofiles` (not used anymore).

### Libraries of the web pages

Files in `webapp/static/assets/`, checked on 2026-11-17. Each library exists once, as minified file; the licenses are in `assets/licenses/`.

| Library | Version | Used for | Repository | Stars | Forks | License | Result |
|---|---|---|---|---|---|---|---|
| Bootstrap | 5.3.9 | Layout and components (`bootstrap.min.css`, `bootstrap.bundle.min.js` with Popper) | `twbs/bootstrap` | 175072 | 79484 | MIT | OK |
| Bootstrap Icons | 1.13.2 | Icons (the only icon set) | `twbs/icons` | 8184 | 1122 | MIT | OK |
| bootstrap-table | 1.28.0 | Tables with sorting, filters and paging (with the filter-control extension) | `wenzhixin/bootstrap-table` | 11812 | 4330 | MIT | OK |
| jQuery | 3.7.1 | Needed by bootstrap-table | `jquery/jquery` | 59898 | 20685 | MIT | OK |
| SweetAlert2 | 11.26.25 | Dialogs | `sweetalert2/sweetalert2` | 18103 | 1615 | MIT | OK, see note |
| Prism | 1.30.0 | Highlighting of commands and JSON (languages clike, javascript, bash, json, sql) | `PrismJS/prism` | 13070 | 1411 | MIT | OK |
| Swagger UI | 5.35.0 | `/docs` | `swagger-api/swagger-ui` | 29085 | 9245 | Apache-2.0 | OK |

Note on SweetAlert2: versions from 11.4.9 on (also 11.7.20, used until 2026-11) contained code which blocked the page and played audio from another server for browsers with a Russian language setting on `.ru`, `.su`, `.by` and `.рф` hosts. 11.26.25 doesn't contain it. Check `sweetalert2.min.js` for `navigator.language` at each update.

To update a library: `npm pack <package>@<version>` in an empty directory, copy the minified files named above (and the license) over the old ones, remove `sourceMappingURL` lines, update this table, run the tests and open each page.
Prism: download from prismjs.com with the languages of its first line.

The other packages of `requirements.txt` have not been reviewed yet. `starlette` is pinned now (it was only a dependency of `fastapi`), see [FastAPI and pydantic](#fastapi-and-pydantic).
