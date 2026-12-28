# Security and reliability hardening (review 2026-11)

- **Status:** ready (open questions answered 2026-12-16, see [decisions](#decisions-2026-12-16); the defects were checked again in the code that day)
- **Type:** security / bug
- **Priority:** P2 (items 1–4) / P3 (items 5–9)
- **Found:** 2026-11-26, code review


## Current situation

| # | Defect | Where |
|---|---|---|
| 1 | **Hanging IBM i sign-ons bypass `C_LOGIN_MAX_PARALLEL`.** `check_sign_on` decrements `_active_logins` in `finally` as soon as `asyncio.wait_for` times out, even though the worker thread in `_sign_on_executor` is still blocked in `pyodbc.connect`. Further logins keep queueing without hitting the limit. | [app_login.py:88](../../webapp/web_modules/app_login.py#L88) |
| 2 | **`PermissionKonfig` reloads and mutates class attributes without a lock.** FastAPI runs synchronous handlers in worker threads. `check_reload` updates `__last_loaded` before reading and converting `user_permissions.json`, and mutators (`add_user_permission`, `add_role_permission`) modify shared dicts while other threads read them. | [permission_config.py:145](../../modules/permission_config.py#L145), [permission_config.py:232](../../modules/permission_config.py#L232) |
| 3 | **CSV formula injection in audit export.** `download_audit` writes user-influenced fields (`user`, `object`, `details`) verbatim to `i-releaser-audit.csv`. Values starting with `=`, `+`, `-`, `@`, `\t` or `\r` can be evaluated as formulas in spreadsheet software. | [routes.py:590](../../webapp/routes/routes.py#L590) |
| 4 | **Relative paths for sessions and logs.** `SESSION_DIR = 'sessions'` and `os.listdir('log/')` depend on the process working directory. Starting scripts or tests from different directories creates separate session folders (e.g. `sessions/` and `webapp/sessions/`). | [server_sessions.py:15](../../webapp/web_modules/server_sessions.py#L15), [routes.py:92](../../webapp/routes/routes.py#L92) |
| 5 | **Synchronous file I/O on the async event loop during login.** `login` calls `is_user_allowed_to_login` directly on the event loop, which triggers `PermissionKonfig.check_reload` (hashing, JSON read, and `time.sleep(0.1)` retries). | [app_login.py:145](../../webapp/web_modules/app_login.py#L145) |
| 6 | **Placeholder escaping edge cases.** `_get_quote_context` does not track `$(...)` command substitutions, which can invert quote state. `_USER_INPUT` restricts QSYS characters for `custom_data`, `commit` and `object_list`, but not `meta_file[deploy_objects]` (which can come from user-supplied `compiles`). | [placeholders.py:33](../../modules/placeholders.py#L33), [placeholders.py:53](../../modules/placeholders.py#L53) |
| 7 | **Duplicate conversion loop in `convert_permissions`.** `if 'general' in perm.keys():` runs twice (first with `O(n²)` `.index()`, then with `enumerate`). | [permission_config.py:285](../../modules/permission_config.py#L285) |
| 8 | **Case-sensitive host check in `is_same_origin`.** `urlparse(source).netloc == request.headers.get('host')` rejects mixed-case hostnames. | [webmiddleware.py:169](../../webapp/routes/webmiddleware.py#L169) |
| 9 | **Minor HTTP header hygiene.** `SessionManager.set_cookie` omits `secure=is_cookie_secure()` on `delete_cookie`; `download_log` interpolates `log` into `Content-Disposition` without quoting/stripping `"` or control characters. | [server_sessions.py:258](../../webapp/web_modules/server_sessions.py#L258), [routes.py:262](../../webapp/routes/routes.py#L262) |


## Requirements

1. Item 1: `_active_logins` (or a `threading.Semaphore(C_LOGIN_MAX_PARALLEL)`) is released only when the `sign_on` worker finishes, not when `asyncio.wait_for` times out.
2. Item 2: `PermissionKonfig` protects reloads and reads with a `threading.RLock` (matching `notifications._Config` and `jira_client._Cache`), swapping state atomically after conversion succeeds.
3. Item 3: `download_audit` neutralizes CSV cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` (e.g. by prefixing `'`).
4. Item 4: the sessions move to `var/sessions/` (with the other runtime data), and the log directory is resolved relative to the repository, both independent of `os.getcwd()`. Existing sessions in `webapp/sessions/` are not moved: users log in once again after the update (`CHANGELOG.md`, "Before you update"). Update [concepts.md](../concepts.md#where-the-data-is-stored) and [installation.md](../installation.md#backup).
5. Item 5: `is_user_allowed_to_login` runs via `run_in_threadpool` in `app_login.login`.
6. Item 6: in a QSYS command, **every** placeholder value has to pass the safe character set (`_SAFE_QSYS_VALUE`), not only the values of `_USER_INPUT`: deny by default, so `meta_file[deploy_objects]` and any later placeholder are covered. The `$(...)` nesting limitation is either handled or documented in [workflow.md](../workflow.md#placeholders).
7. Item 7: Remove the duplicate `general` conversion loop in `convert_permissions`.
8. Item 8: Compare `netloc` and `host` case-insensitively in `is_same_origin`.
9. Item 9: Pass `secure=is_cookie_secure()` to `delete_cookie`; sanitize/quote `filename` in `download_log`.


## Acceptance criteria

- [ ] Test for item 1: a hanging `sign_on` still counts against `C_LOGIN_MAX_PARALLEL` after the login timeout until the thread exits, and returns `503`.
- [ ] Test for item 2: concurrent threads reading permissions while another reloads/writes `user_permissions.json` never see partial state or raise `RuntimeError`/`KeyError`.
- [x] Test for item 3: audit entries starting with `=`, `+`, `-`, `@` are neutralized in `/settings/audit.csv`. Done on 2026-12-27 ([details](../bugfixes/audit-csv-formulas.md)).
- [ ] Test for item 4: `server_sessions` resolves the same session directory regardless of `cwd`.
- [ ] Test for item 6: QSYS placeholders referencing `meta_file[deploy_objects]` reject unsafe characters; the internal values (project, version, libraries, `meta_dir`) still pass.
- [ ] Test for item 8: `is_same_origin` accepts `Host: Example.COM` with `Origin: https://example.com`.
- [ ] Test for item 9: logout `Set-Cookie` includes `Secure` when `C_COOKIE_SECURE = True`.


## Non-goals

* Changing the session storage backend from files to SQLite.
* Full bash AST parsing in `placeholders.py`.


## Decisions (2026-12-16)

* **Item 4: `var/sessions/`**, with the other runtime data: one directory to back up and protect. Users log in once again after the update.
* **Item 6: all placeholders** of a QSYS command are checked (deny by default), not only an extended list.


## Open questions

All answered 2026-12-16, see [decisions](#decisions-2026-12-16).

* Item 4: Should `SESSION_DIR` live under `var/sessions` (with all other runtime data) or stay in `webapp/sessions`?
* Item 6: Should QSYS placeholder validation apply to all placeholders by default (allowlisting only known safe internal values), or only extend `_USER_INPUT` to `meta_file[deploy_objects]`?
