# MCP server (AI agents)

- **Status:** ready (implemented 2026-12-15, tested with `tests/test_mcp.py`, `tests/test_api_v2.py`, `tests/test_database.py`. Open: the check with Claude Code and VS Code against a real installation, see [acceptance criteria](#acceptance-criteria)). Documentation: [MCP server](../mcp.md)
- **Type:** feature
- **Priority:** P3
- **Source:** user request 2026-12-15: "create concept to introduce a MCP server"


## Current situation

* AI agents (Claude Code, VS Code with Copilot or Claude, Cursor, Claude Desktop, ...) can't use i-Releaser directly.
  They would have to learn the [Web API](../webapi.md) and call it with `curl`, with the token in the shell history.
* Typical questions which an agent could answer with i-Releaser:
  * "Why did deployment 123 fail?" (stages, failed steps, their output)
  * "Which objects are in the open deployment of `erp`? What changed in `ORDERS` since the last deployment?"
  * "When was `CUSTPGM` deployed to production the last time?"
  * "Is ticket ABC-1 deployed? To test or to production?" The agent knows the ticket, e.g. from Jira or the name of the branch.
  * Later perhaps: "Create a deployment of `erp_release` with ticket ABC-1 and run stage TEST."
* **Finding a deployment by ticket isn't possible today:**
  * `list_deployments` only filters by project and status.
  * The ticket can only be in the custom data, and only sometimes (see the [example](#search-of-deployments)):
    * in the name of the build package or of the branch, if it contains the ticket;
    * in `jira.ticket-id`, which doesn't have to be filled in.

    A build on `main`, or on a branch without the ticket in its name, has no ticket.
  * The custom data is stored compressed (zlib, column `meta_files.custom_data`, [compression.py](../../modules/db/compression.py)), so SQL can't search it.
* What exists already and can be reused:
  * **Use cases:** every action is one function in [deployments.py](../../modules/application/deployments.py) (create, cancel, run, reset, custom data, approve, objects, check error, cancel job, history, jobs, step log) and [object_details.py](../../modules/application/object_details.py) (object details, source with diff, compile list). They check the permission and write the history. v1 and v2 already share them ([Web API v2](api-v2.md), requirement 7).
  * **API tokens** (`Authorization: Bearer irt_...`) with name, scope `read`/`write` and expiry ([webmiddleware.py](../../webapp/routes/webmiddleware.py), [permissions](../permissions.md#api-tokens)).
    The middleware decided the scope by the HTTP method then: `GET`, `HEAD` and `OPTIONS` count as reading, plus a list of `POST` paths which only read (`V1_READ_POSTS`). Since 2026-12-16 each route declares its kind ([token-scope-by-http-method.md](../bugfixes/token-scope-by-http-method.md)); the route of the MCP server is `read`, the tools decide.
    The HTTP method doesn't tell whether a request reads or changes data, though: `POST` is also used for reading (e.g. when the parameters don't fit into a `GET`).
    For MCP the method says nothing anyway, because every call is a `POST /mcp`.
  * **Body models** of v2 (pydantic 1, `extra = 'forbid'`, `StrictBool`) in [api_v2.py](../../webapp/routes/api_v2.py). They give a JSON Schema (`.schema()`), which can be the `inputSchema` of an MCP tool.
  * **Step-up** actions (`change_object`; `approve_stage` and token management for users with 2FA) only work with a session, not with a token (`two_factor.require_session`). So an MCP client with a token can't do them.
* **Constraint:** `pydantic` 2 doesn't install on IBM i ([technical notes](../technik.md#fastapi-and-pydantic)). The official MCP SDK for Python (`mcp`, FastMCP) needs `pydantic` 2, so it **can't run on the IBM i**.


## Options

| # | Way | How | For | Against |
|---|---|---|---|---|
| **A** | **Embedded in the web app** (remote MCP server, transport Streamable HTTP, `POST /mcp`) | A small JSON-RPC 2.0 endpoint written by hand: stateless, JSON answers without SSE. Methods `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`. The tools call the use cases directly | No new package on IBM i. Token, scope, permissions, history and error handling are reused. One installation, always the version of the server. Every MCP client connects with URL and header, e.g. `claude mcp add --transport http ireleaser https://ireleaser.example.com/mcp --header "Authorization: Bearer irt_..."` | We maintain the protocol ourselves (estimate: about 300 lines). New versions of the MCP specification (2025-06-18, 2025-11-25, ...) have to be followed. Claude Desktop and claude.ai "custom connectors" need OAuth 2.1 and a server reachable from the internet: in practice only local clients (Claude Code, VS Code, Cursor) |
| **B** | **Local MCP server on the PC** of the developer (transport stdio) | A separate small program with the official SDK (Python `mcp`/FastMCP or TypeScript) which calls the Web API v2 with a token. In this repository (e.g. `clients/mcp/`) or in its own, like the OBI extension | Official SDK with all features of the protocol. Works with Claude Desktop too (stdio, desktop extension `.mcpb`). No change on the server | Every user installs and updates it. It can drift apart from the API of the server. The token is stored on the PC. A new package to review (`modelcontextprotocol/python-sdk` meets the [criteria](../architecture.md#python)) |
| B' | Variant of B: **central MCP gateway** on a Linux server or container | Like B, but as a remote MCP server in front of the IBM i | One installation for everyone, official SDK, OAuth possible there | One more server to run and secure; one more hop for the token |
| C | **Generic bridge OpenAPI → MCP** | `FastMCP.from_openapi()` or another proxy reads `/openapi.json` | Almost no code; good for a quick test | One tool per endpoint, the summaries of the endpoints as descriptions (poor for an LLM). All changing endpoints become tools, nothing is chosen. Large answers (the whole deployment). Third-party packages to review |
| D | **Through the OBI extension** (VS Code) | The extension registers the MCP server of A (`vscode.lm.registerMcpServerDefinitionProvider`) or its own tools (`vscode.lm.registerTool`) | No setup for users of the extension: it already knows the server and the token | Only VS Code; a separate project. Useful as an addition to A |
| E | **No MCP:** a document or skill for agents with `curl` examples of the Web API v2 | Possible today | No code | Each agent works out the API again; no tool annotations and no confirmation in the client; tokens in the shell history |


## Recommendation

**A, with reading tools only.**

* A needs no new package on IBM i, which is the hard constraint. Security, permissions and history stay in one place, the same as for the web app and the Web API.
* This feature has only **reading tools** ([decided 2026-12-15](#decisions)). Changing tools may follow later as a feature of their own.
* B, B' and OAuth are not needed: only local clients have to work, Claude Code and VS Code ([decided 2026-12-15](#decisions)). Both connect to `/mcp` directly.

```mermaid
flowchart LR
  subgraph PC[PC of the developer]
    CC[Claude Code / VS Code / Cursor]
  end
  subgraph IBMi[IBM i]
    P[Reverse proxy, HTTPS] --> MW[webmiddleware: Bearer token, scope]
    MW --> MCP["/mcp (JSON-RPC 2.0)"]
    MW --> V2["/api/v2"]
    MCP --> UC["modules/application: permissions, history"]
    V2 --> UC
  end
  CC -- "POST /mcp, Authorization: Bearer irt_..." --> P
```

A call of a tool:

```mermaid
sequenceDiagram
  participant C as MCP client (agent)
  participant M as webmiddleware
  participant S as /mcp
  participant U as Use case
  C->>M: POST /mcp {"method": "tools/call", "params": {"name": "get_step_log", ...}}
  M->>M: check token, scope, expiry
  M->>S: request with user of the token
  S->>S: check arguments (pydantic 1 model)
  S->>U: deployments.get_step_log(id, step_id)
  U->>U: check permission `read`
  U-->>S: runs of the step
  S-->>C: {"result": {"content": [{"type": "text", "text": "{...}"}], "isError": false}}
```


## Requirements

### Endpoint

1. `POST /mcp` answers JSON-RPC 2.0 according to the MCP specification (transport Streamable HTTP, version current at the implementation, at least 2025-06-18). Stateless: no `Mcp-Session-Id`, no SSE. `GET /mcp` answers `405`.
2. Methods: `initialize` (agrees on the protocol version, capability `tools`), `notifications/initialized`, `ping`, `tools/list`, `tools/call`. Other methods: JSON-RPC error `-32601`.
3. A failed tool (permission, not found, wrong state) answers `isError: true` with the message of the use case, so the agent can react to it. Unexpected errors: only the error id, as in the Web API.
4. Each tool has a description written for an LLM, an `inputSchema` (from the pydantic 1 models where they exist) and the annotation `readOnlyHint: true`.
5. Answers are compact. `get_deployment` gives a summary (stages, status, `waiting_for`, failed steps) instead of the whole JSON. Logs and sources are cut at a limit, and lists come in pages.

### Tools

All tools only read (`readOnlyHint: true`):

| Tool | Use case / source |
|---|---|
| `list_projects`, `list_workflows` | as `GET /api/v2/projects`, `/workflows` |
| `list_deployments(project, status, search, limit, cursor)` | `deployments.list_deployments`, with the new [search](#search-of-deployments) |
| `get_deployment(id)` (summary) | `deployments.get_deployment` |
| `get_history(id)`, `get_jobs(id)` | `deployments.get_history`, `get_jobs` |
| `get_step_log(id, step_id)` | `deployments.get_step_log` |
| `get_object(id, object_id)`, `get_object_source(id, object_id, compare)`, `get_compile_list(id, search)` | `object_details` |
| `search_objects(search, filter)`, `get_object_lifecycle(...)` | as `/api/deploy_objects`, `/api/deploy_object_lifecycle` |
| `health` | as `/healthz` |

**Later, as a feature of its own (not part of this one):**
* Changing tools, e.g. `create_deployment`, `edit_custom_data`, `set_objects_ready`, `set_check_error`, `run_stage` (also with `run_at`), `reset_stage`, `cancel_deployment`, `cancel_job`.
  The endpoint is prepared for them, because each tool declares its kind (requirement 8). They need further decisions: a setting to switch them on, which stages an agent may run, and "via MCP" in the history.
* MCP *prompts* (e.g. "analyse a failed deployment") and *resources* (workflow definitions).

**Never as a tool:**
* `approve_stage`: the four-eyes check is a check by a human.
* `change_object`: it needs step-up.
* API tokens, permissions, settings, processing service and the other admin actions.

### Search of deployments

With the search, an agent gets from a ticket (Jira, name of the branch) or a commit to its deployments.

S1. `deployments.list_deployments` gets the parameter `search`. A deployment matches if **all words** of the search are found, without regard to case, in:
* project, version or workflow;
* the commit (also the start of the hash);
* any text or number of the custom data, at any depth (only the values, not the names of the fields).

It is combined with `project` and `status`. The list stays newest first, with pages, and only shows readable workflows.

Example: the custom data of a deployment by the OBI extension.

```json
{
    "timestamp": "2026-12-14 14:36:58.108725",
    "package": {
        "name": "abc-12-new-invoice",
        "description": "INV001R: new invoice layout; INV002R starts 2027-01-01"
    },
    "git": {
        "branch": "abc-12-new-invoice",
        "commit": "1e4a16c7b8f7d04f9ce4371d2539f4f7a8fd8179"
    },
    "jira": {
        "ticket-id": "ABC-12"
    }
}
```

Found with each of these searches:
* `ABC-12` or `abc-12`: in `jira.ticket-id`, the package name and the branch;
* `INV001R`: in the description of the package;
* `1e4a16c`: the start of the commit;
* `new invoice`: both words in the description.

A search finds parts of words: `ABC-1` also finds `ABC-12`. The answer of the tool therefore contains the custom data of each deployment (cut at 1 KB), so the agent can check which one it means without another call.

S2. **Search text:** a new column `meta_files.search_text`, not compressed. It holds the texts and numbers of the custom data, lower case, separated by a line break, at most 4 KB.
* Short values first, each value once: the cut at 4 KB drops long values (descriptions), never a ticket, branch or commit behind them.
* Without the compile list `compiles`, which older deployments have in their custom data ([compile list over the limit](../bugfixes/compile-list-over-custom-data-limit.md)).
* It is written when a deployment is created and when its custom data changes (`edit_custom_data`, scripts which save the deployment).
* The database update fills it for existing deployments (see [database updates](../technik.md#database-updates)).
* The search uses `LIKE` with the escaping of `deployment_list_data._escape_like`.

S3. The same parameter in the Web API v2: `GET /api/v2/deployments?search=ABC-1` (same use case, [Web API v2](api-v2.md), requirement 7).

S4. The tool describes the search for the LLM: "Find deployments by ticket number, build package, commit or any value of the custom data".

S5. The search text contains only data which a user with `read` permission sees anyway (custom data of readable workflows), so it reveals nothing new.

S6. **Deployments without the ticket** (build on `main`, a branch without the ticket in its name, no `jira.ticket-id`): the agent finds them in other ways, and the description of the tool and `docs/mcp.md` explain them:
* **By commit:** with `git log --grep=ABC-12` in the repository of the sources, the agent finds the commits of the ticket. A deployment contains a commit if the commit of the deployment comes after it (`git merge-base --is-ancestor <commit of the ticket> <commit of the deployment>`). The commit of a deployment is in `commit` and in the custom data (`git.commit`).
* **By object:** the agent takes the sources changed by these commits and calls `search_objects` and `get_object_lifecycle`.
* **By description:** the description of the package often names the programs, e.g. `INV001R`.

### Setup of a client

Example for Claude Code: a file `.mcp.json` in the root of the repository of the IBM i sources, checked in. Then everyone who works on the repository has the server.

```json
{
  "mcpServers": {
    "i-releaser": {
      "type": "http",
      "url": "${IRELEASER_URL:-https://ireleaser.example.com}/mcp",
      "headers": {
        "Authorization": "Bearer ${IRELEASER_TOKEN}"
      }
    }
  }
}
```

* Claude Code replaces `${...}` with environment variables. `${IRELEASER_URL:-...}` has a default value.
* So the file contains no token and can be checked in. Each user creates their own token (scope `read`, page `My account`) and sets it in the environment:
  * Windows: `setx IRELEASER_TOKEN irt_...`
  * Linux/macOS: `export IRELEASER_TOKEN=irt_...` in the profile of the shell
* Claude Code asks once per user before it uses a server of a `.mcp.json` of the project.
* Without checking it in: `claude mcp add --transport http i-releaser https://ireleaser.example.com/mcp --header "Authorization: Bearer irt_..."` (stored in the configuration of the user, `~/.claude.json`, with the token in plain text).
* VS Code (chat in agent mode) reads the same `.mcp.json` in the root of the workspace, with the same environment variables. Its older file `.vscode/mcp.json` (`"servers"`, `inputs` with `"password": true`) is deprecated by VS Code, and its Copilot chat can't put such an input into a header ([decided 2026-12-15](#decisions)).

The template: [`docs/examples/mcp/.mcp.json`](../examples/mcp/.mcp.json).

### Security

6. Setting in `etc/settings.py` (template in `etc/examples/`): `C_MCP_ENABLED` (default `False`; then `/mcp` answers `404`).
7. Only with an API token, not with a session cookie, so CSRF isn't possible. If an `Origin` header is sent, it is checked, as the MCP specification requires against DNS rebinding.
8. **Each tool declares whether it reads or changes data** (`kind: read` or `write` in its definition; the annotation `readOnlyHint` follows from it). The scope is checked with this declaration, not with the HTTP method:
   * All tools of this feature are `read`: tokens with the scope `read` or `write` can use them.
   * A tool without a declaration counts as `write` (deny by default), and a token with the scope `read` can't see or call it. A test checks that every tool has a declaration. So later changing tools are safe for read tokens from the start.
   * The middleware lets `POST /mcp` pass for every valid token; `/mcp` checks the scope per tool itself.
   * The same rule for the whole web app: [read or write is decided by the HTTP method](../bugfixes/token-scope-by-http-method.md).
9. Each call of a tool is logged (user, token name, tool, arguments without content), like the other requests of the web app. There is no entry in the action history, because nothing is changed.
10. **Prompt injection:** the output of steps, sources, custom data and commit texts come from others and go to the LLM unchanged. A text there can try to make the agent do something.
    * Without changing tools the agent can't change anything in i-Releaser through MCP.
    * It could still use *other* tools of the client, e.g. the shell, or send the sources it read somewhere else. The client should ask the user before such actions, and the [documentation](#acceptance-criteria) mentions this.
    * The agent reads only what the user of the token may read ([permissions](../permissions.md)).
11. Limits: size of the request body, size of the answer (log and source cut, source at most 512 KB as today).
12. Documentation:
    * one token per MCP client, scope `read`, with expiry;
    * HTTPS is needed, because over plain HTTP the token is readable on the network.


## Acceptance criteria

- [x] Tests in `tests/test_mcp.py`:
  - [x] `initialize`, `tools/list` and `ping` work (`test_initialize_ping_and_tools`).
  - [x] An unknown method gives a JSON-RPC error (`test_protocol_errors`, also batches, invalid JSON, an unknown tool, a wrong `MCP-Protocol-Version`, a too large request).
  - [x] Each tool works with the permission and gives `isError` without it, or for an unknown deployment (`test_each_tool_with_and_without_permission`, `test_failed_deployment`).
  - [x] A token with the scope `read` can use every tool (the tests use read tokens; `test_a_write_token_can_use_it_as_well`).
  - [x] Every tool declares `read` or `write`. A tool without a declaration (registered only in the test) is treated as `write`: a read token neither sees nor calls it (`test_undeclared_tool_counts_as_write`).
  - [x] No tool changes data: the database is the same before and after a call of every tool (`test_no_tool_changes_data`).
  - [x] Without a token: `401`. With `C_MCP_ENABLED = False`: `404` (`test_only_with_a_token`, also the session of the web app, `GET` and another `Origin`; `test_disabled`).
  - [x] A tool gives the same data as the matching endpoint of v2 for the same deployment (`test_tools_give_the_data_of_the_web_api`).
- [x] Tests of the search (`tests/test_api_v2.py` and `tests/test_mcp.py`):
  - [x] with the custom data of the [example](#search-of-deployments): `ABC-12`, `abc-12`, `INV001R`, `1e4a16c` and `new invoice` find the deployment (`test_search_by_ticket_package_description_and_commit`);
  - [x] the names of the fields are not found (`ticket-id`, `branch`);
  - [x] the answer of the tool contains the custom data, cut at 1 KB (`test_list_cuts_the_custom_data`);
  - [x] two words: only deployments with both (`test_search_needs_all_words`);
  - [x] the start of the commit finds it (`test_search_finds_the_commit_project_and_workflow`);
  - [x] `%` and `_` in the search are no wildcards (`test_search_has_no_wildcards`);
  - [x] deployments of workflows the user may not read are not found (`test_search_only_finds_readable_deployments`, `test_list_with_search`);
  - [x] a change of the custom data changes the search text (`test_search_follows_changes_of_the_custom_data`);
  - [x] the database update fills the search text of existing deployments (`test_search_text_is_added_to_an_old_database`);
  - [x] a long description or an old compile list before the ticket doesn't push it out of the search text (`test_search_text_keeps_the_ticket_beside_large_values`).
- [x] Template [`docs/examples/mcp/.mcp.json`](../examples/mcp/.mcp.json), one for both clients ([decided 2026-12-15](#decisions)).
- [ ] A check with both clients and the template: Claude Code and the chat of VS Code (agent mode). Each lists the tools and finds a deployment by ticket.
- [x] Documentation:
  - [x] [`docs/mcp.md`](../mcp.md): set up a client, list the tools, and give the security notes (token with the scope `read`, HTTPS, prompt injection);
  - [x] [permissions](../permissions.md#api-tokens);
  - [x] [technical notes](../technik.md#mcp-server): the decision to write the protocol by hand, because of `pydantic` 2;
  - [x] `CHANGELOG.md`, [Web API](../webapi.md) (`search`), README, glossary.


## Non-goals

* Changing tools (create, run, cancel, reset, ...): later, as a feature of its own ([decided 2026-12-15](#decisions)).
* Claude Desktop, claude.ai and other remote clients, and with them OAuth 2.1 and Dynamic Client Registration ([decided 2026-12-15](#decisions)).
* SSE, notifications of the server (e.g. "stage finished"), resumable streams.
* Sampling and elicitation (the server asks the LLM or the user).
* Live updates of a running stage. The agent asks again with `get_deployment`.
* Registering the server in the OBI extension (option D, [decided 2026-12-15](#decisions)).
* A search field in the deployment list of the web app (later, as a feature of its own).


## Decisions

* **2026-12-15: only reading tools.** The MCP server only reads. Changing tools may follow later, as a feature of their own (answers open questions 2 and 3).
* **2026-12-15: search of deployments** by ticket, build package, commit and custom data ([S1–S6](#search-of-deployments)). Without it an agent can't get from a Jira ticket to its deployment. Also in the Web API v2.
* **2026-12-15: the search text holds all values of the custom data**, not only configured fields (answers open question 7). The ticket isn't always in the same field, and often not at all: the branch name contains it only on ticket branches, and `jira.ticket-id` is optional.
* **2026-12-15: setup with `.mcp.json`** in the repository of the sources, token from an environment variable ([setup](#setup-of-a-client)).
* **2026-12-15: only local clients, Claude Code and VS Code** (answers open question 1). So option A is enough. B, B' and OAuth are not needed.
* **2026-12-15: the OBI extension doesn't register the server** (option D, answers open question 4). The template `.mcp.json` covers both clients ([one template](#decisions-of-the-implementation-2026-12-15)), and Claude Code wouldn't use a server registered by an extension.
* **2026-12-15: the protocol is written by hand** in the web app, without a new package (answers open question 5). The official SDK needs `pydantic` 2, which doesn't install on IBM i. The local clients only need the few methods of [requirement 2](#endpoint).
* **2026-12-15: priority P3** (answers open question 6). Useful, but nothing is blocked without it.
* **2026-12-15: no search field in the deployment list of the web app** in this feature (answers open question 8). Later, as a feature of its own, with the same use case.

### Decisions of the implementation (2026-12-15)

* **One template for both clients:** VS Code reads the same `.mcp.json` in the root of the workspace as Claude Code, with `${NAME}` environment variables. Its file `.vscode/mcp.json` is deprecated by VS Code, and its Copilot chat can't put an `${input:...}` (the prompt with `"password": true`) into a header. So no `vscode.mcp.json`.
* **Files:** the protocol in `webapp/routes/mcp.py`, the tools in `webapp/web_modules/mcp_tools.py`, the search text in `modules/db/search_text.py`, the database update `modules/db/updates/v_4_2_0.py` (schema version 9).
* **Protocol versions** `2025-11-25`, `2025-06-18`, `2025-03-26`. A client which asks for another one gets the newest. Requests up to 256 KB.
* **Results** as JSON text (`content`), dates like the Web API (`DateEncoder`). No `structuredContent`: without an `outputSchema` it's optional, and the clients would show the data twice.
* **Unknown tool** and a tool the scope doesn't allow: the error `-32602` of the protocol (as in the MCP specification), not `isError`. A token with the scope `write` gets the same tools (all of them read).
* **The session of the web app** gets `403` at `/mcp` (only a token). The `Origin` check is in the middleware, where the other checks of the origin are.
* **Limits of the answers:** custom data 1 KB in lists, 8 KB in `get_deployment`; per stage 50 steps and 20 failed steps (any depth, also the steps of the objects); 100 objects; the last 20,000 characters of stdout and stderr; 100,000 characters of a source or a diff. Each cut is marked (`..._truncated`).
* **`search_objects`** has the filters as arguments (`project`, `type`, `attribute`, `prod_lib`, `name`) instead of a JSON `filter`: easier for an LLM. **`get_object_lifecycle`** uses the query of the object list (with version and workflow), and answers an error if there is no deployment.
* **Search:** at most 200 characters and 10 words (`422`, or `isError`). The search text holds strings and numbers, not `true`, `false` and `null`.
* **2026-12-16, after the review: short values first in the search text.** Before, the values were in the order of the custom data and cut at 4 KB: a long description or an old compile list before `jira.ticket-id` pushed the ticket and the commit out, and the search didn't find the deployment. Now the values are sorted by length, each once, without `compiles`. The order doesn't matter for `LIKE`.
* **Log** of each call: user, name of the token, tool and the names of the arguments, with `logging.info`.


## Open questions

1. ~~**Clients:** which clients must work?~~ Only local ones, Claude Code and VS Code (see [decisions](#decisions)).
2. ~~**Changing tools:** do we want them at all?~~ Later, as a feature of their own (see [decisions](#decisions)). Questions for that feature: may an agent run stages, also production stages? Or only some, e.g. with a stage attribute `mcp_allowed: true`?
3. ~~**Phases:** is a first delivery with reading tools only fine?~~ Yes (see [decisions](#decisions)).
4. ~~**OBI extension:** should it register the MCP server (option D)?~~ No (see [decisions](#decisions)).
5. ~~**Protocol by hand:** is the endpoint written by hand fine?~~ Yes (see [decisions](#decisions)).
6. ~~**Priority:** P2 or P3?~~ P3 (see [decisions](#decisions)).
7. ~~**Search text:** all values of the custom data, or only configured fields?~~ All values (see [decisions](#decisions)).
8. ~~**Deployment list of the web app:** should it get the same search field?~~ Later, as a feature of its own (see [decisions](#decisions)).
