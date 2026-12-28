# The CSV of the audit log can contain formulas

- **Status:** finished (2026-12-27, tested with `tests/test_audit_log.py`)
- **Type:** security
- **Priority:** P2
- **Found:** 2026-12-27, code review, reproduced


## Current situation (before)

The audit log records failed logins with the entered user name, so anybody who reaches the login page can write text into it. The download (`/settings/audit.csv`) writes the values as they are. A name which starts with `=` is run as a formula when an administrator opens the file in a spreadsheet, e.g. `=HYPERLINK(...)`.

The CSV of the [events](../features/object-events.md) already prevents this.


## Solution

Both exports use `csv_cells.safe_cell`: a value which starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a `'` before it. The audit log itself, its page and `C_AUDIT_FILE` keep the original value.


## Acceptance criteria

- [x] Test: failed logins with such names, no value of the CSV starts with one of these characters (`test_csv_contains_no_formulas`).


## Non-goals

* Limit how many failed logins are recorded.
