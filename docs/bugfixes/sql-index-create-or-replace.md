# The docs demand CREATE OR REPLACE for indexes, which doesn't exist

- **Status:** finished (2026-12-28, checked on IBM i 7.5)
- **Type:** documentation
- **Priority:** P3
- **Found:** 2026-12-27, in a test of the VS Code template on IBM i 7.5, reproduced


## Current situation (before)

[docs/scripts.md](../scripts.md#deployment-of-a-vs-code-build) said to write `CREATE OR REPLACE` in `.sqltable`, `.sqlview` and `.sqlindex` sources.
Db2 for i knows it for tables and views, but not for indexes: `RUNSQLSTM` ends with `SQL0104`, and the step fails.


## Solution

The docs show the source of an index which can be deployed again:

```sql
DROP INDEX IF EXISTS PRODLIB/ORDERSI;
CREATE INDEX PRODLIB/ORDERSI ON PRODLIB/ORDERS (ORDER_DATE);
```


## Acceptance criteria

- [x] Check on IBM i 7.5: `RUNSQLSTM` runs this source twice without an error, the index exists.


## Decisions

* The source has to contain the `DROP`. The template doesn't add it: it runs the source of the developer and only replaces the library.
