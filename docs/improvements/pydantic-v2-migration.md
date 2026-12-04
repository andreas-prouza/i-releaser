# Decouple from Pydantic v1 / FastAPI (IBM i Rust constraint)

- **Status:** draft
- **Type:** improvement / maintenance
- **Priority:** P3
- **Found:** 2026-11-26, code review


## Current situation

[requirements.txt](../../requirements.txt) pins `pydantic==1.10.21` together with `fastapi==0.125.0` and `starlette==0.50.0`.

i-Releaser runs on IBM i (PASE), where **Rust is not available**. Because `pydantic` v2 depends on `pydantic-core` (Rust), migrating to `pydantic` v2 is not possible on IBM i (see [technik.md](../technik.md#fastapi-and-pydantic)).

* `pydantic` 1 is end-of-life, and `fastapi==0.125.0` / `starlette==0.50.0` are pinned to the last line supporting it.
* Future security advisories in `fastapi` or `starlette` will not be backported to this line.
* [technik.md](../technik.md#fastapi-and-pydantic) notes plain Starlette 1.x as the escape hatch, stating "(the app uses no `pydantic` models or `Depends`)". That note is now outdated: [api_v2.py](../../webapp/routes/api_v2.py) uses Pydantic v1 models (`Strict`, `conlist`, `Config.extra = 'forbid'`, `.dict()`) and `Depends(bearer)` for validation and OpenAPI generation.


## Requirements

1. Update [technik.md](../technik.md#fastapi-and-pydantic) to reflect the current Pydantic usage in [api_v2.py](../../webapp/routes/api_v2.py) so the fallback assessment stays accurate.
2. Keep the Pydantic surface area minimal and isolated to [api_v2.py](../../webapp/routes/api_v2.py) (no Pydantic models in `modules/`).
3. If security advisories hit `fastapi==0.125.0` / `starlette==0.50.0` (or when upgrading Python on IBM i breaks `pydantic` 1):
   * Replace FastAPI + Pydantic v1 with plain Starlette 1.x (pure Python, no Rust dependency).
   * Replace the 9 small body models in [api_v2.py](../../webapp/routes/api_v2.py) with explicit pure-Python validation helpers (or `dataclasses`) and serve a static or generated OpenAPI JSON document for `/docs`.


## Acceptance criteria

- [ ] [technik.md](../technik.md#fastapi-and-pydantic) accurately documents the `api_v2.py` Pydantic usage and the Starlette 1.x fallback plan.
- [ ] (When migration is triggered) All tests in `tests/test_api_v2.py` and the full test suite pass on plain Starlette 1.x without `pydantic` or `fastapi`.
- [ ] OpenAPI schema (`/openapi.json` and `/docs`) continues to document all `/api/v2/` endpoints.
- [ ] `pip-audit -r requirements.txt` reports no vulnerabilities and all dependencies are pure Python or available via IBM i yum.


## Non-goals

* Migrating to `pydantic` v2 (not possible on IBM i due to Rust / `pydantic-core`).
* Changing the Web API v2 contract or response schema.


## Decisions (2026-11-26)

* `pydantic` v2 is ruled out on IBM i because Rust is not available. The long-term escape hatch remains plain Starlette 1.x (pure Python).


## Open questions

* Should we stay on pinned `fastapi==0.125.0` / `pydantic==1.10.21` until a security advisory or IBM i Python upgrade forces the move, or proactively migrate `api_v2.py` to plain Starlette 1.x?
