![Codex Devbox](docs/assets/logo.svg)

# Codex Devbox

[English](README.md) · [Spanish](README-ES.md)

## Contents

- [Why Codex Devbox](#section-1)
- [Run locally](#section-2)
- [Configuration](#section-3)
- [Deploy on Proxmox](#section-4)
- [Prompt library and public MCPs](#section-5)
- [Web search and isolated Python](#section-6)
- [HTTP API reference](#section-7)
- [Chat contract and models](#section-8)
- [Examples](#section-9)
- [How a Codex turn runs](#section-10)
- [Persistence and recovery](#section-11)
- [Development and verification](#section-12)
- [License and references](#section-13)

<a id="section-1"></a>

## Why Codex Devbox

Codex Devbox is a self-hosted chat API and web interface built with Python 3.13, FastAPI, SQLite and React. It runs Codex CLI using the authentication configured for the service user.

It exposes a text-only subset of OpenAI Chat Completions. Underneath, each request runs `codex app-server` (the default JSON-RPC backend) or `codex exec`. The API and web interface run on your server. Inference uses the service associated with your Codex login and consumes that account's usage limits. [Codex authentication](https://learn.chatgpt.com/docs/auth).

Use the web interface to chat, maintain versioned prompts grouped into projects, and register public MCP servers. HTTP clients can reference those prompts and MCPs by ID. Native web search and optional isolated Python support research, calculations, data analysis and generated files.

This is a small personal project released as a starting point for your own fork. Maintenance will be limited. Adapt it to your needs and maintain your deployment. The source is available under Apache License 2.0. [License](LICENSE).

<a id="section-2"></a>

## Run locally

Install Python >=3.13, uv and a compatible Codex CLI. The web build also requires Node 24 LTS and npm. Codex must support stdio app-server, `exec --json`, explicit resume and the configuration flags used by the adapters. Run the server as the same user who logged into Codex.

From the repository root, start the API in one terminal. The commands below use the application's defaults and loopback configuration. For persistent settings, create `api/.env` using the configuration table below and load it with `--env-file .env`. The example file uses generic values; review them for your environment before copying it.

```bash
codex --version
codex login status
# If needed
codex login --device-auth
cd api
uv sync --locked
CODEX_DEVBOX_HOST=127.0.0.1 uv run --locked python -m api
```

In a second terminal, from the repository root

```bash
cd web
npm ci
npm run build
cd ..
CODEX_WEB_HOST=127.0.0.1 CODEX_WEB_API_BASE_URL=http://localhost:8000/v1 \
  uv run --locked --project web/server python web/server/server.py
```

Open [the web interface](http://localhost:3000), [Swagger](http://localhost:8000/docs), or [OpenAPI](http://localhost:8000/openapi.json). Check `curl --fail http://localhost:8000/health`. Health checks FastAPI without calling Codex. For frontend hot reload, run `npm run dev` from `web/` while the static server runs on 3000, then open port 5173.

The API uses one worker. Chat, conversations and prompts are accessible to anyone who can reach it. Deploy on a trusted private network. MCP administration requires its own key. The web server has its own uv project and serves `web/dist/`. The web UI supports English and Spanish, browser language detection, and persisted language, theme and API URL preferences.

<a id="section-3"></a>

## Configuration

Environment files are loaded explicitly. From `api/`, use `uv run --locked --env-file .env python -m api`. The web server reads its own environment. CORS origins must be explicit, without paths or wildcards. Browser preferences expect an API URL ending in `/v1`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CODEX_DEVBOX_HOST` | `0.0.0.0` | Listen address |
| `CODEX_DEVBOX_PORT` | `8000` | HTTP port |
| `CODEX_DEVBOX_TIMEOUT_SECONDS` | `120` | Whole turn timeout, >0 and <=3600 seconds |
| `CODEX_DEVBOX_MODEL` | `—` | Visible model ID override |
| `CODEX_DEVBOX_CODEX_BIN` | `codex` | CLI executable |
| `CODEX_DEVBOX_DATA_DIR` | `~/.local/share/codex-devbox-api` | Private data directory |
| `CODEX_DEVBOX_WEB_SEARCH` | `live` | live / cached / disabled |
| `CODEX_DEVBOX_MCP_ADMIN_KEY` | `—` | MCP administration key |
| `CODEX_DEVBOX_CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Allowed web origins |
| `CODEX_DEVBOX_PUBLIC_BASE_URL` | `—` | Trusted HTTP(S) base for file links |
| `CODEX_DEVBOX_PYTHON_ENABLED` | `false` | Enable isolated Python |
| `CODEX_DEVBOX_PYTHON_RUNTIME` | `~/.local/share/codex-devbox-api/python-runtime` | Separate runtime |
| `CODEX_DEVBOX_PYTHON_BWRAP` | `/usr/bin/bwrap` | bubblewrap executable |
| `CODEX_WEB_HOST` | `0.0.0.0` | Web listen address |
| `CODEX_WEB_PORT` | `3000` | Web port |
| `CODEX_WEB_API_BASE_URL` | `http://localhost:8000/v1` | Initial browser API URL |

`HOME` and optional `CODEX_HOME` select the existing Codex login. The application reuses that login without copying credentials. File URLs use the configured public base, or relative paths when unset.

<a id="section-4"></a>

## Deploy on Proxmox

Install Codex and authenticate inside your VM or container. From the repository root, create the local deployment configuration.

```bash
cp scripts/.env.deploy.example scripts/.env.deploy
chmod 600 scripts/.env.deploy
```

Edit `scripts/.env.deploy` with your SSH host, remote user/group, remote home, API/web/uv paths, API URL and CORS origins. This trusted Bash file contains variable assignments and is ignored by Git. The generic example is included in the repository. Use absolute paths without spaces. URLs support HTTP(S), DNS names or IPv4 and ports. API and web directories must be separate.

The scripts load this local file. An SSH argument overrides `DEPLOY_SSH_HOST` for that run. `deploy-api.sh` updates the API, `deploy-web.sh` installs or updates the web, and `deploy.sh` updates both. They require a terminal with interactive remote sudo. The API must already be installed. Node builds the web on the development machine.

Systemd units are templates rendered using your settings. Staging receives only the resolved parameters needed to apply deployment. `DEPLOY_PREPARE_ONLY=1 ./scripts/deploy.sh` validates staging and prints the final command, preserving configured health checks too. Remote API and web `.env` files are preserved. Set application ports there when changing health checks. Private backups preserve code, configuration and service state for rollback. Data and Codex sessions are preserved.

<a id="section-5"></a>

## Prompt library and public MCPs

In the web UI, create a project and a prompt with Markdown content. Creation activates version 1. Saving edited content creates an immutable version, which you activate explicitly. Renaming preserves versions. Deleting a project removes its prompts and versions.

Placeholders such as `{{language}}` accept string parameters. Names use ASCII letters, digits and underscores, starting with a letter or underscore. Supply exactly the active version's parameters. Send `prompt_id` and optional `prompt_parameters` on the first request. The API prepends the rendered prompt as a system message. Confirmed conversations retain that text after later edits or deletion.

![Prompt library with projects, version selection, Markdown preview and parameters.](docs/screenshots/prompt-library-en.png)

Set `CODEX_DEVBOX_MCP_ADMIN_KEY` to administer public MCPs. In the web UI, unlock administration, test a URL, select advertised tools and save the connection. The key stays in tab memory until locking, reloading or changing API. The browser requires HTTPS or loopback for both services when sending the key.

MCP connections support public HTTPS port 443 Streamable HTTP servers with JSON or SSE POST responses. DNS and TLS are checked per connection. Redirects, private addresses, OAuth and GET SSE channels are rejected. Selected tools receive model-generated arguments and can affect the remote service. Select appropriate tools for your deployment.

Pass up to eight approved `mcp_ids` on each turn using `app-server`. The web remembers selection per conversation and browser. Unknown IDs return 404 before inference. MCP selection with `exec` returns 400.

![Public MCP administration with connection testing and approved tool selection.](docs/screenshots/public-mcps-en.png)

<a id="section-6"></a>

## Web search and isolated Python

Native web search uses `live`, `cached` or `disabled`. Enabling it makes it available to Codex. Tool use depends on the request and model.

Python is disabled by default and requires Linux, bubblewrap, libseccomp2 and a separate locked runtime with NumPy, pandas and Matplotlib. Install the system dependencies using your distribution's package manager. From `api/`, prepare and test the runtime before enabling it.

```bash
uv sync --locked
export CODEX_DEVBOX_PYTHON_RUNTIME="$HOME/.local/share/codex-devbox-api/python-runtime"
./scripts/setup-python.sh
CODEX_DEVBOX_TEST_SANDBOX=1 CODEX_DEVBOX_TEST_RUNTIME="$CODEX_DEVBOX_PYTHON_RUNTIME" \
  uv run --locked pytest tests/test_python_linux.py -q
CODEX_DEVBOX_PYTHON_ENABLED=true uv run --locked python -m api
```

The setup script expects `/usr/bin/python3` compatible with Python 3.13 and `bwrap` on PATH. Startup runs a real sandbox self-test without inference and fails if isolation is unavailable.

Each Python call starts fresh. Inputs are read-only under `/input/<file_id>/<name>` and outputs go to `/work/out`. General shell execution stays disabled. Execution limits are two global slots, three calls per turn, 30 seconds wall time, 15 seconds CPU, 1 GiB virtual memory, 64 MiB workspace and 16 MiB temporary space. Console output is limited to 16 KiB per stream. Files are limited to 10 MiB each, 32 active files and 64 MiB per conversation, with 1 GiB global storage.

Uploads accept CSV, JSON, TXT and PY. Outputs also support PNG. Files expire after 24 hours from the latest upload, download or Python execution in their conversation. Listing preserves expiry. Successful outputs remain available even if the later model turn fails. Use structured `artifacts` metadata for links and expiry.

<a id="section-7"></a>

## HTTP API reference

Chat uses OpenAI-shaped requests, responses and errors, with custom extensions. The SDK may use `api_key="unused"`. Chat has no HTTP token validation. Only MCP administration requires `X-MCP-Admin-Key`.

The following tables list every application API operation. Swagger at `/docs` and the schema at `/openapi.json` describe request and response models. The independent web server provides `/health`, `/config.json` and the built frontend.

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/health` | Liveness |
| GET | `/v1/models` | Visible models and codex alias |
| GET | `/v1/models/{model}` | Model descriptor |
| POST | `/v1/chat/completions` | JSON or SSE chat |
| GET | `/v1/conversations` | Paginated history, limit 1–100 and offset |
| POST | `/v1/conversations` | Create empty conversation without inference |
| GET | `/v1/conversations/{conversation_id}` | Confirmed messages and metadata |
| POST | `/v1/conversations/{conversation_id}/files` | Raw upload with ?filename=data.csv |
| GET | `/v1/conversations/{conversation_id}/files` | List active files |
| GET | `/v1/conversations/{conversation_id}/files/{file_id}/content` | Download attachment |
| DELETE | `/v1/conversations/{conversation_id}/files/{file_id}` | Delete file |
| GET | `/v1/prompt-projects` | List projects |
| POST | `/v1/prompt-projects` | Create with name |
| GET | `/v1/prompt-projects/{project_id}` | Project and prompts |
| PATCH | `/v1/prompt-projects/{project_id}` | Rename with name |
| DELETE | `/v1/prompt-projects/{project_id}` | Delete project and prompts |
| POST | `/v1/prompt-projects/{project_id}/prompts` | Create with name and markdown |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Prompt and version numbers |
| PATCH | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Rename with name |
| DELETE | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Delete prompt and versions |
| POST | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/versions` | Create with markdown |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/versions/{version}` | Read version |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/active-version` | Read active version |
| PUT | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/active-version` | Activate with version integer |
| GET | `/v1/mcps` | Public IDs and names |
| GET | `/v1/mcps/admin` | Managed connections * |
| POST | `/v1/mcps/probe` | Discover tools with url * |
| POST | `/v1/mcps` | Create with name, url and tools * |
| PUT | `/v1/mcps/{entry_id}` | Replace connection with name, url and tools * |
| DELETE | `/v1/mcps/{entry_id}` | Delete connection * |

* Requires the administration key. File operations require Python enabled.

<a id="section-8"></a>

## Chat contract and models

`messages` accepts 1–64 text messages with system, developer, user or assistant roles, up to 16,384 characters each. `model` defaults to `codex`. `stream` defaults to false, `n` accepts 1, and optional `reasoning_effort` is passed to Codex. Unsupported options return HTTP 400, including temperature, max_tokens, response_format and client tools. Images, audio and Responses API are outside the implemented contract.

Custom request fields are `conversation_id`, `codex_backend`, `prompt_id`, `prompt_parameters`, `mcp_ids` and `stream_options.include_events`. Use SDK `extra_body` for these extensions. The backend is chosen per turn and defaults to `app-server`.

With no conversation ID, the API creates a conversation. To continue, send only new messages with the returned ID. JSON responses and all chunks include `conversation_id`, also returned in `X-Conversation-ID`. It differs from the completion ID and internal Codex thread ID.

Model resolution uses explicit ID, then `CODEX_DEVBOX_MODEL`, Codex configuration and the visible catalog default. Discovery uses metadata only, all visible pages and a 60-second cache, with a total 10-second timeout. Unknown explicit models return 404/model_not_found. Invalid defaults return 503/default_model_unavailable. Catalog failures return 503/model_catalog_unavailable. Validation occurs before conversation creation or SSE. Responses contain the resolved model ID.

SSE sends real CLI text deltas in chat.completion.chunk envelopes and ends with `[DONE]`. `include_usage` optionally adds usage. `include_events` adds activity chunks with empty choices and `codex_event` for turn start, web search, Python execution and MCP calls. Web events expose allowed query/action fields, Python events expose code and bounded execution results, and MCP events expose server/tool/status. Events carry filtered activity. `artifacts` appears independently of the event flag in JSON or the successful final chunk.

Errors use `{"error":{"message":"…","type":"…","param":null,"code":"…"}}`. Validation returns 400, unknown resources 404, CLI failures 502, unavailable storage/catalog/features 503 and timeout 504. File quotas return 413 and expired files 410. After SSE starts, errors retain HTTP 200 and arrive as an error frame followed by `[DONE]`, without a successful stop chunk.

<a id="section-9"></a>

## Examples

Install `curl` and `jq`. Run the following blocks in the same shell against your own server. Chat examples consume Codex usage.

```bash
BASE_URL=http://localhost:8000
curl -fsS "$BASE_URL/health"
curl -fsS "$BASE_URL/v1/models" | jq
FIRST=$(curl --fail-with-body -sS "$BASE_URL/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d '{"model":"codex","messages":[{"role":"user","content":"Remember the word orchid."}]}')
CONVERSATION_ID=$(printf '%s' "$FIRST" | jq -er .conversation_id)
jq -n --arg id "$CONVERSATION_ID" \
  '{conversation_id:$id,messages:[{role:"user",content:"Which word did I ask you to remember?"}]}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/chat/completions" \
    -H 'Content-Type: application/json' --data-binary @- | jq
curl -fsS "$BASE_URL/v1/conversations/$CONVERSATION_ID" | jq
```

```bash
curl --fail-with-body -N "$BASE_URL/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d '{"stream":true,"stream_options":{"include_events":true,"include_usage":true},"messages":[{"role":"user","content":"Search the web for the latest Python release and cite the source."}]}'
```

```bash
PROJECT_ID=$(curl -fsS "$BASE_URL/v1/prompt-projects" \
  -H 'Content-Type: application/json' -d '{"name":"Docs"}' | jq -er .id)
PROMPT_ID=$(curl -fsS "$BASE_URL/v1/prompt-projects/$PROJECT_ID/prompts" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Explainer","markdown":"Explain concepts in {{language}}."}' | jq -er .id)
jq -n --arg id "$PROMPT_ID" \
  '{prompt_id:$id,prompt_parameters:{language:"English"},messages:[{role:"user",content:"Explain SQLite."}]}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/chat/completions" \
    -H 'Content-Type: application/json' --data-binary @- | jq
VERSION=$(curl -fsS "$BASE_URL/v1/prompt-projects/$PROJECT_ID/prompts/$PROMPT_ID/versions" \
  -H 'Content-Type: application/json' \
  -d '{"markdown":"Explain briefly in {{language}}."}' | jq -er .version)
jq -n --argjson version "$VERSION" '{version:$version}' \
  | curl --fail-with-body -sS -X PUT \
    "$BASE_URL/v1/prompt-projects/$PROJECT_ID/prompts/$PROMPT_ID/active-version" \
    -H 'Content-Type: application/json' --data-binary @-
```

Register a public MCP after configuring the administration key and reviewing its tools. This example contacts Microsoft Learn.

```bash
# Enter the key configured on your API
read -r MCP_ADMIN_KEY
MCP_URL=https://learn.microsoft.com/api/mcp
PROBE=$(jq -n --arg url "$MCP_URL" '{url:$url}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/mcps/probe" \
    -H "X-MCP-Admin-Key: $MCP_ADMIN_KEY" \
    -H 'Content-Type: application/json' --data-binary @-)
printf '%s' "$PROBE" | jq
# Choose an advertised tool
read -r MCP_TOOL
MCP_ID=$(jq -n --arg url "$MCP_URL" --arg tool "$MCP_TOOL" \
  '{name:"Documentation",url:$url,tools:[$tool]}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/mcps" \
    -H "X-MCP-Admin-Key: $MCP_ADMIN_KEY" \
    -H 'Content-Type: application/json' --data-binary @- | jq -er .id)
jq -n --arg id "$MCP_ID" \
  '{mcp_ids:[$id],messages:[{role:"user",content:"Find documentation about Azure Functions."}]}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/chat/completions" \
    -H 'Content-Type: application/json' --data-binary @- | jq
unset MCP_ADMIN_KEY
```

With Python enabled, upload data, request analysis and download the original file. Download generated files using their returned artifact URLs or IDs.

```bash
CONVERSATION_ID=$(curl -fsS "$BASE_URL/v1/conversations" \
  -H 'Content-Type: application/json' -d '{}' | jq -er .id)
printf 'x\n1\n2\n' > data.csv
FILE_ID=$(curl --fail-with-body -sS \
  "$BASE_URL/v1/conversations/$CONVERSATION_ID/files?filename=data.csv" \
  -H 'Content-Type: application/octet-stream' --data-binary @data.csv | jq -er .id)
jq -n --arg id "$CONVERSATION_ID" \
  '{conversation_id:$id,messages:[{role:"user",content:"Use Python to analyze data.csv and save a PNG chart."}]}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/chat/completions" \
    -H 'Content-Type: application/json' --data-binary @- | jq
curl -fsS "$BASE_URL/v1/conversations/$CONVERSATION_ID/files" | jq
curl --fail-with-body -o downloaded.csv \
  "$BASE_URL/v1/conversations/$CONVERSATION_ID/files/$FILE_ID/content"
```

With the OpenAI Python SDK installed, choose the exec backend as follows.

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="unused", max_retries=0)
answer = client.chat.completions.create(
    model="codex",
    messages=[{"role": "user", "content": "Explain SQLite."}],
    extra_body={"codex_backend": "exec"},
)
print(answer.choices[0].message.content)
print(answer.model_extra["conversation_id"])
```


<a id="section-10"></a>

## How a Codex turn runs

```mermaid
flowchart LR
    Web[Web] --> API[FastAPI]
    Client[HTTP client] --> API
    API <--> DB[(SQLite and private files)]
    API --> AS[Codex app-server]
    API --> EX[Codex exec]
    AS --> Model[Authenticated inference service]
    EX --> Model
    AS --> MCP[Selected public MCP tools]
    AS --> PY[Isolated Python broker]
    EX --> PY
    AS --> Search[Native web search]
    EX --> Search
```

FastAPI starts a private subprocess for each turn. App Server exchanges JSON-RPC over stdio, starts or explicitly resumes a thread, verifies its effective configuration and sends a text input to `turn/start`. The exec adapter sends UTF-8 through stdin to `codex exec --json` or `codex exec resume <ID>`. The selected model is passed explicitly to both backends. Cancellation attempts `turn/interrupt` and terminates and reaps the process group.

The shared builder in `api/src/api/codex_common.py` creates exactly two text blocks. This reduced example shows their shape.

```xml
<api_instructions>
Act as a text chat assistant. Answer the conversation in conversation_messages,
respecting its system and developer roles.
... enabled tools and file delivery instructions ...
Return your answer to the user.
</api_instructions>

<conversation_messages>
[{"role":"system","content":"Answer briefly."},{"role":"user","content":"Explain SQLite."}]
</conversation_messages>
```

`api_instructions` is built by the server on every turn. It contains assistant behavior, enabled tools, selected MCP instructions, Python file context and artifact delivery rules. Client system messages remain in the JSON transcript. `conversation_messages` contains role/content pairs. A new conversation contains the submitted messages, with the expanded prompt prepended when selected. A healthy continuation contains new messages. Recovery contains confirmed SQLite history followed by new messages.

The JSON serialization escapes `<` and `>` as `\u003c` and `\u003e`, preserving content after decoding and preventing message text from closing delimiters. These textual delimiters describe roles to Codex. Enforcement of tool access comes from CLI configuration, approved tools and the sandbox. Codex uses a dedicated read-only workspace with approvals set to never. Terminal, image tools, apps, plugins, hooks and multiagent execution are disabled. Python and selected public MCPs are enabled through their controlled bridges.

<a id="section-11"></a>

## Persistence and recovery

SQLite stores confirmed HTTP history. Codex stores its session context separately using the service user's profile. Prompt Markdown lives under `prompt-projects/`, MCP connections in `mcps.sqlite3`, and private files and runtime under the data directory.

Turns are serialized per conversation. Before starting Codex, the API marks the turn pending. It commits messages and thread ID after a valid answer, successful completion and exit code 0. Interrupted turns leave history unconfirmed. The next request rebuilds a new Codex session from SQLite while preserving the public conversation ID. Failed turns are never automatically retried through another backend.

Run one worker and one server instance per database. Conversations persist without automatic expiration. After an uncertain request, inspect history and artifacts before retrying. For consistent backups, use SQLite backup or stop the service before copying the data directory, including WAL files. Preserve Codex sessions separately. The API discards stderr and avoids logging private prompts and responses.

<a id="section-12"></a>

## Development and verification

The Python package is `api`, located in `api/src/api/`. Its uv project is `api/`. The React/TypeScript/Vite/Tailwind frontend is in `web/`, with an independent Python static server in `web/server/`. Shared deployment tests are in `tests/`.

Run these checks from the repository root.

```bash
uv sync --locked --project api
uv run --locked --project api pytest -q -c api/pyproject.toml api/tests tests
uv run --locked --project api ruff check --config api/pyproject.toml api tests
uv run --locked --project api ruff format --check --config api/pyproject.toml api tests
(cd web/server && uv run --locked pytest -q)
cd web
npm ci
npm run lint
npm run build
npx playwright install chromium
npm test
```

Default tests are offline and use a simulated Codex CLI in real subprocesses. Playwright uses synthetic services on ports 18000 and 13000. Linux sandbox tests execute real isolated Python without model inference. Historical installation checks are recorded in the personal notes.

An explicitly requested live check can run from `api/` with `uv run --locked python scripts/check_live.py --live --base-url http://127.0.0.1:8000`. It makes two real calls, consumes usage and retains a synthetic conversation.

For CLI failures, check `codex --version`, `codex login status` with the service user's HOME/CODEX_HOME, executable path and account limits. Health can succeed while inference fails. Set client timeouts above the server timeout and disable automatic retries when conversation state is uncertain.

<a id="section-13"></a>

## License and references

Released under Apache License 2.0. Forks and adaptations are welcome. Maintenance and support availability are limited. [LICENSE](LICENSE).

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)
- [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
