# MCP server for AI agents

AI agents like Claude Code or the chat of VS Code can read i-Releaser with the [Model Context Protocol](https://modelcontextprotocol.io) (MCP).
Then you can ask them, for example:

* "Is ticket ABC-12 deployed? To test or to production?"
* "Why did deployment 123 fail?"
* "When was `CUSTPGM` deployed to production the last time, and what changed in its source?"

The MCP server is part of the web app (`/mcp`). It **only reads**: an agent can't create, run or cancel deployments with it.
It sees only what the user of its API token may read ([permissions](permissions.md)).

* [Switch it on](#switch-it-on)
* [Connect Claude Code or VS Code](#connect-claude-code-or-vs-code)
* [Tools](#tools)
* [Find a deployment by ticket](#find-a-deployment-by-ticket)
* [Security](#security)
* [Details of the protocol](#details-of-the-protocol)

Concept and decisions: [feature MCP server](features/mcp-server.md).


## Switch it on

In `etc/settings.py`:

```python
C_MCP_ENABLED = True
```

Restart the web app. Without it, `/mcp` answers `404`. The setting is shown in `Administration` → `Security`.


## Connect Claude Code or VS Code

1. Each user creates an API token on the page `My account` (`/user`): name e.g. `Claude Code`, scope **`read`**, with an expiry.
2. Each user sets the token, and the address of i-Releaser if it isn't the default of the file below, as environment variables:

   ```bash
   # Windows (new terminals and VS Code get them after a restart)
   setx IRELEASER_TOKEN irt_...
   setx IRELEASER_URL https://ireleaser.example.com

   # Linux, macOS: in the profile of the shell (~/.bashrc, ~/.zshrc)
   export IRELEASER_TOKEN=irt_...
   export IRELEASER_URL=https://ireleaser.example.com
   ```

3. Copy the template [`docs/examples/mcp/.mcp.json`](examples/mcp/.mcp.json) into the root of the repository with your IBM i sources, adapt the default address and check it in:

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

   The file contains no token: Claude Code and VS Code replace `${...}` with the environment variables (`${NAME:-default}` has a default).
   So everyone who works on the repository has the server, each with their own token.

4. **Claude Code** asks once whether to use the server of the project's `.mcp.json`. `/mcp` in Claude Code shows whether it's connected.
   Without the file, for yourself only: `claude mcp add --transport http i-releaser https://ireleaser.example.com/mcp --header "Authorization: Bearer irt_..."`.
   That stores the token in plain text in your configuration (`~/.claude.json`).

5. **VS Code** (chat in agent mode) reads the same `.mcp.json` in the root of the workspace. The older file `.vscode/mcp.json` (with `"servers"`) is deprecated by VS Code.


## Tools

All tools only read.

| Tool | What it answers |
|---|---|
| `list_projects` | Projects with the number of their deployments per status |
| `list_workflows` | Workflows with their project and stages |
| `list_deployments` | Deployments, newest first, page by page. Filters: `project`, `status`, `search` ([find a deployment](#find-a-deployment-by-ticket)). With the custom data of each deployment (at most 1 KB) |
| `get_deployment` | Summary of a deployment: status, commit, custom data, its stages (status, `waiting_for`, steps, failed steps) and its objects (at most 100) |
| `get_history` | Who did what when with a deployment |
| `get_jobs` | Runs of its stages by the [processing service](processing-service.md) |
| `get_step_log` | Runs of a step with their output (at most the last 20,000 characters of stdout and stderr) |
| `get_object` | Details of an object of a deployment: its library in each stage, its source, its previous deployment, the steps which name it |
| `get_object_source` | The source as deployed, with `compare: true` also the changes since its previous deployment (at most 100,000 characters) |
| `get_compile_list` | The compile list of a deployment, page by page |
| `search_objects` | Objects of all deployments, with their last deployment |
| `get_object_lifecycle` | All deployments of an object |
| `list_object_events` | [Events of objects](features/object-events.md), newest first, page by page. Filters as on the page `Events`: `name` (`ORD*`), `prod_lib`, `type`, `attribute`, `project`, `deployment`, `event`, `level`, `stage`, `user`, `time_from`, `time_to` (ISO 8601), `intermediate` |
| `health` | The [health check](features/health-check.md) with its details |

The answers are the same as those of the [Web API v2](webapi.md), only shorter where noted.


## Find a deployment by ticket

`list_deployments` with `search` finds deployments which contain **all words** of the search, in any case and also as part of a word, in:

* project, version, workflow, commit;
* any value of the custom data (not the names of its fields).

The custom data of a deployment by the OBI extension contains the build package, the branch and the commit, and the ticket if it's filled in:

```json
{
    "package": {"name": "abc-12-new-invoice", "description": "INV001R: new invoice layout"},
    "git": {"branch": "abc-12-new-invoice", "commit": "1e4a16c7b8f7d04f9ce4371d2539f4f7a8fd8179"},
    "jira": {"ticket-id": "ABC-12"}
}
```

`ABC-12`, `INV001R`, `1e4a16c` or `new invoice` find it. `ABC-1` finds it as well (part of a word): the agent checks the custom data of the answer.

The same search is in the Web API: `GET /api/v2/deployments?search=ABC-12`.

**A deployment without the ticket**: a build on `main`, or on a branch without the ticket in its name, without `jira.ticket-id`. The agent finds it another way:

* **By commit**: `git log --grep=ABC-12` in the repository of the sources gives the commits of the ticket. A deployment contains a commit if its own commit comes after it: `git merge-base --is-ancestor <commit of the ticket> <commit of the deployment>`.
* **By object**: the sources which these commits changed, with `search_objects` and `get_object_lifecycle`.
* **By description**: the description of the build package often names the programs.

The description of `list_deployments` tells the agent these ways.


## Security

* **Only with an API token**, not with the session of the web app: so another web site can't use it with your login (CSRF). A request with an `Origin` header of another site is refused.
* **One token per client, scope `read`, with an expiry.** The MCP server only has reading tools anyway, but a token with the scope `read` can't change anything with the Web API either, if it gets lost.
* **HTTPS**: over plain HTTP the token, and everything the agent reads (output of steps, sources), can be read on the network.
* **Prompt injection**: the output of steps, sources, custom data and commit texts come from others and go to the agent unchanged. A text there can try to make the agent do something, e.g. run a command in your shell or send a source somewhere. i-Releaser can't be changed with the MCP server, but the agent has other tools. Let the client ask you before it runs commands or uses the network, and read what it wants to do.
* Each call of a tool is logged with the user, the name of the token, the tool and the names of the arguments (not their values).


## Details of the protocol

* Transport Streamable HTTP: one `POST /mcp` per JSON-RPC message, the answer is JSON (no SSE, no session). `GET /mcp` answers `405`.
* Protocol versions `2025-11-25`, `2025-06-18` and `2025-03-26`; `initialize` agrees on one. Another `MCP-Protocol-Version` header: `400`.
* Methods: `initialize`, `ping`, `tools/list`, `tools/call`; notifications are accepted (`202`). Others: error `-32601`. An unknown tool: `-32602`.
* An error of a tool (no permission, not found, invalid arguments) is a result with `isError: true` and the message, so the agent can react to it.
* Requests up to 256 KB.
* The protocol is written by hand, without a package: see [technical notes](technik.md#mcp-server).
