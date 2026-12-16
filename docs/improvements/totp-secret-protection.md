# Protect TOTP secrets at rest and tighten DB file permissions

- **Status:** draft, deferred (2026-12-16: skipped for now; the open questions stay open)
- **Type:** security
- **Priority:** P2
- **Found:** 2026-11-26, code review


## Current situation

`user_mfa.secret` is stored in plaintext in the SQLite database ([user_mfa_data.py](../../modules/db/user_mfa_data.py)).

* Anyone who can read the SQLite database file or a pre-update DB backup can extract all users' TOTP secrets and generate valid 2FA codes.
* Unlike `etc/notifications.json` (which warns when readable by others via [is_readable_by_others](../../modules/notifications.py#L135)), the SQLite database file and backup directory have no permission check at startup.


## Requirements

1. At startup (and on `/settings`), check whether the SQLite database file and DB backup directory are readable by group/others on POSIX systems, and log a warning (same pattern as `etc/notifications.json`).
2. Optionally encrypt `user_mfa.secret` at rest using a key stored outside the database (e.g., environment variable `I_RELEASER_MFA_KEY` or a `chmod 600` key file in `etc/`), so a DB backup alone cannot compromise 2FA.
3. Document the threat model and key backup procedure in [installation.md](../installation.md) and [technik.md](../technik.md).


## Acceptance criteria

- [ ] Test: startup / health / settings warns when the DB file is readable by others (`0o644`) and does not warn when `0o600`.
- [ ] (If encryption is chosen) Test: secrets stored in `user_mfa` are not plaintext Base32; existing plaintext secrets are migrated transparently or handled cleanly; missing key fails startup with a clear error.
- [ ] Docs updated: [installation.md](../installation.md), [technik.md](../technik.md).


## Non-goals

* Encrypting the entire SQLite database (SQLCipher).
* Hardware security module (HSM) integration.


## Open questions

* Should we encrypt `user_mfa.secret` at rest, or is enforcing `0o600` file permissions on the DB and backups sufficient for the target IBM i deployment?
* Note on IBM i: Rust is not available on IBM i, so Rust-backed packages like `cryptography` cannot be installed via pip. If encryption at rest is desired, it would need to use an IBM i yum-provided package, OpenSSL via `ctypes`/CLI, or a reviewed pure-Python/C package available on IBM i.
