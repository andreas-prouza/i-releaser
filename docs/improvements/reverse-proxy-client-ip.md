# Client IP handling behind a reverse proxy

- **Status:** ready (open questions answered 2026-12-16, see [decisions](#decisions-2026-12-16))
- **Type:** security / improvement
- **Priority:** P2
- **Found:** 2026-11-26, code review


## Current situation

The web app is intended to run behind a reverse proxy in production (`bind = "127.0.0.1:8080"` in [gunicorn.conf.py](../../webapp/etc/examples/gunicorn.conf.py), `C_EXTERNAL_URL` in [webmiddleware.py](../../webapp/routes/webmiddleware.py#L172)).

However, both login rate limiting ([login](../../webapp/web_modules/app_login.py#L137)) and audit logging ([record](../../webapp/web_modules/audit.py#L11)) read `request.client.host` directly, and no trusted-proxy header handling is configured.

* Behind a reverse proxy, `request.client.host` is always `127.0.0.1` (the proxy's address).
* One attacker reaching `C_LOGIN_CLIENT_MAX_FAILURES` blocks **all users** for `C_LOGIN_BLOCK_MINUTES`.
* The audit log records `127.0.0.1` instead of the real client IP for every event.


## Requirements

1. New setting `C_TRUSTED_PROXIES` in `etc/constants.py` (default `[]`, overridable in `etc/settings.py`; shown read-only on the Security settings tab, not editable in the web app).
2. When `request.client.host` is in `C_TRUSTED_PROXIES`, resolve the client IP from `X-Forwarded-For` (rightmost non-trusted hop) and use it consistently for login rate limiting and audit logging. One helper `get_client_ip(request)` does it; `C_TRUSTED_PROXIES` takes addresses and ranges (`127.0.0.1`, `10.0.0.0/8`, stdlib `ipaddress`).
3. When `C_TRUSTED_PROXIES` is empty or `request.client.host` is not trusted, ignore `X-Forwarded-For` completely so clients cannot spoof their IP.
4. Update [installation.md](../installation.md#reverse-proxy) and [technik.md](../technik.md) with the required reverse proxy configuration (`X-Forwarded-For` overwrite, not append from untrusted clients).


## Acceptance criteria

- [ ] Test: with `C_TRUSTED_PROXIES = []`, `X-Forwarded-For` is ignored for login blocking and audit records.
- [ ] Test: with `C_TRUSTED_PROXIES = ['127.0.0.1']`, two different clients behind the proxy are rate-limited independently, and audit records store the real client IP.
- [ ] Test: spoofing `X-Forwarded-For: 1.2.3.4, 5.6.7.8` from a trusted proxy picks the rightmost non-trusted IP (`5.6.7.8`), not the attacker-controlled leftmost one (`1.2.3.4`).
- [ ] Docs updated: [installation.md](../installation.md), [technik.md](../technik.md), `settings_check.py` validation for `C_TRUSTED_PROXIES`.


## Non-goals

* Trusting `X-Forwarded-Host` (explicitly forbidden for CSRF safety, see [minor-web-defects-2026-11.md](../bugfixes/minor-web-defects-2026-11.md)).
* Supporting `Forwarded` (RFC 7239) unless required.


## Decisions (2026-12-16)

* **An own helper `get_client_ip(request)`**, not uvicorn's `ProxyHeadersMiddleware`: one place, tested with the test web server, and configured with the settings of i-Releaser instead of `gunicorn.conf.py`.
* **`C_TRUSTED_PROXIES` takes addresses and CIDR ranges** (stdlib `ipaddress`, no new package).


## Open questions

All answered 2026-12-16, see [decisions](#decisions-2026-12-16).

* Should CIDR ranges (e.g. `10.0.0.0/8` via stdlib `ipaddress`) be supported in `C_TRUSTED_PROXIES`, or only exact IP addresses?
* Should this be solved with a helper function (`get_client_ip(request)`) or via uvicorn's `ProxyHeadersMiddleware` / `--forwarded-allow-ips` in `gunicorn.conf.py`?
