# codex-devbox-api

Personal, self-hosted chat API with FastAPI, SQLite and Codex CLI.
The public specification and examples are in README.md. There is no ADR directory
or roadmap. The Python package is named `api`. Do not rename it to `app`.

## Development

- The Python project lives in `api/` and its package in `api/src/api/`. Run API
  uv commands from `api/` or from the installed API directory.
  Run deployment commands from the repository root.
- Python >=3.13, with dependencies and lockfile managed by uv.
- `uv sync --locked` prepares the environment.
- `uv run --locked python -m api` starts a single worker, using port 8000 by default.
- `uv run --locked pytest -q` runs offline tests with real subprocesses of a simulated CLI.
- `uv run --locked ruff check .` and `uv run --locked ruff format --check .` check code quality.
- Write code, identifiers and API error messages in English. Provide the web UI in
  English and Spanish. README.md is in English and README-ES.md contains the same
  content in Spanish. Keep both synchronized. Explain work to the user in Spanish.
- Keep modules small, covering configuration/schemas, routes, coordination, storage and CLI.
- Do not add provider layers, Redis, Docker, authentication or external services without an agreed need.

## HTTP contract

- Text Chat Completions at `/v1/chat/completions`, with complete responses and SSE.
- `conversation_id` is a custom extension. It differs from the `chatcmpl-*` ID and
  the internal Codex thread ID.
- Omitting the ID creates a conversation. With an ID, send only new messages.
- `codex_backend` selects `app-server` (default) or `exec` per turn. Do not store
  the selector in SQLite or retry a turn using the other backend.
- Preserve the ID in JSON, every chunk and `X-Conversation-ID`.
- Preserve `GET /health`, models, paginated conversation listings and conversation details.
- Do not require an HTTP token, bearer token or API key. The SDK placeholder is not validated.
- Reject unsupported options with OpenAI-shaped errors. Do not silently ignore them.
- Streaming transmits real CLI blocks without simulating tokens.
  `stream_options.include_events` publishes `codex_event` for turn.started, web_search,
  python_execution and approved mcp_tool_call activity. Do not expose reasoning or raw payloads.
- After SSE starts, report errors through `data: {"error": ...}` and end with
  `[DONE]`, without `finish_reason=stop`.

## Conversations and processes

- SQLite is the source of confirmed HTTP history. Codex persists its own context separately.
- Use one server worker/process. Serialize each conversation for the entire turn.
- Mark the turn pending before starting Codex. Commit history and thread ID only
  after a valid answer, successful turn completion and exit code 0.
- If a turn remains pending, rebuild a new session from SQLite on the next call.
  Do not reuse the potentially modified thread.
- Resume by explicit ID using `thread/resume` or `codex exec resume <ID>`.
- App Server uses private stdio per turn. Verify its effective configuration before
  `turn/start` and attempt `turn/interrupt` when cancelling an identified turn.
- Use `asyncio.create_subprocess_exec`, an argument list and stdin. Never interpolate
  user text into shell commands or command arguments.
- Preserve the dedicated working directory, read-only sandbox and never approvals.
  Enable native web search through `CODEX_DEVBOX_WEB_SEARCH=live/cached/disabled`,
  optional isolated Python and explicitly selected approved public MCP tools as
  described below. Terminal, images, unrelated MCPs, apps, plugins, hooks and
  multiagent execution remain disabled.
- Do not use flags that bypass sandbox or approvals. Do not modify global Codex configuration.
- Reuse the service user's authentication through HOME/CODEX_HOME. Do not copy or
  read credentials from the application.
- Cancel and reap the process group on timeout and disconnection. Drain or discard stderr without logging it.
- Do not introduce model calls in health checks or model discovery.

## Data and verification

- Never store credentials, prompts, responses or JSONL events in Git or logs.
  Private history lives in the data directory.
- Keep default tests offline. Do not invoke real Codex in pytest.
- The explicit `uv run --locked python scripts/check_live.py --live` check makes
  two real calls and retains a synthetic conversation. Run it only when a live
  validation is requested against the chosen server.
- When changing streaming, cancellation, persistence or commands, test complete
  behavior with the SDK and simulated CLI. Comparing structures alone is insufficient.
- Update the README when contracts, configuration or deployment change. Distinguish
  simulated tests from checks performed against a deployed installation.
- The systemd unit is a template. Writing code does not authorize installing it,
  changing the firewall, publishing the service or editing unrelated personal notes.

## Deployment operations

- Configure the target through `scripts/.env.deploy`, using the public example as
  a starting point. Run deployment commands in a terminal for interactive sudo.
- Local and remote copies do not synchronize automatically. Copy and verify
  changes and restart services when appropriate before considering them deployed.
- Installing or restarting systemd units requires sudo. Do not configure NOPASSWD
  as a deployment shortcut.
- Run local offline checks, upload private staging and validate dependencies before
  stopping a service.
- `deploy/apply.sh` preserves code, remote `.env`, units and service state before
  applying changes and attempts restoration on failure.
- Never delete the data directory or Codex sessions during an update. Keep remote
  backups private and outside Git. Exclude local environment files and private
  data from transferred archives.
- Health checks do not consume Codex usage. Preparing or testing deployment scripts
  does not authorize running them against a live installation.
- Isolated deployment tests use simulated administrative commands and must not run
  real sudo or access a deployed server.

## Web search activity

- Do not enable shell or additional tools solely to obtain more web search events.
- `include_events` is optional and defaults to false. It controls visibility and
  does not force tool calls.
- With events, preserve the chat.completion.chunk envelope and IDs, use empty
  choices and a custom codex_event field. Do not simulate client tool_calls.
- Filter an explicit allowlist of web_search fields (id, query and action with
  queries/URL/pattern). Never forward results, headers or the complete item.
- Preserve confirmed-message-only persistence, cancellation and SSE errors.
  Adding activity must not commit a failed turn.

## OpenAPI and Swagger documentation

- All documentation visible in Swagger/OpenAPI must be in English, including the
  general description, summaries, fields, models, responses, examples and the text
  of example conversations.
- Describe request fields in `api/src/api/schemas.py`, and the SSE contract,
  models and examples in `api/src/api/documentation.py`.
- `CompletionChunk` describes the JSON in each data frame. The SSE HTTP body
  remains text and ends with [DONE]. `x-sse-data-schema` is custom documentation metadata.
- Document codex_event as a custom extension and distinguish activity from search
  results. A start event may have an empty query and action other. Do not promise
  phases that the CLI does not provide.
- Keep documentation models separate from existing serialization. Adding
  documentation must not leak data or alter actual responses.
- Chat validation uses HTTP 400 instead of FastAPI's automatic 422. Errors after
  SSE starts retain HTTP 200 and travel in an error frame.
- Check that examples and actual responses satisfy the documented models and all
  OpenAPI references resolve, without invoking real Codex.
- Every GET endpoint must document its actual JSON object with a response model
  and example. Do not leave empty schemas that Swagger represents as strings.
- For conversations, distinguish paginated summaries from details with messages.
  Document validation as HTTP 400 and preserve the public format without exposing thread_id.

## Model catalog and selection

- Discover metadata through `codex app-server` stdin/stdout using initialize,
  initialized, every model/list page with includeHidden=false, and config/read.
  Do not create threads or generate answers during discovery.
- Publish the codex alias and all visible IDs without duplicates. Do not publish hidden models.
- Priority is explicit ID → CODEX_DEVBOX_MODEL → Codex configuration → isDefault.
  The selected model must be visible. Pass it to `turn/start` and through `--model`
  to `exec` and `exec resume`.
- Use a 60-second cache, one concurrent refresh, a total 10-second timeout and a
  refresh when an ID is absent. Do not return partial or expired catalogs after a failure.
- Unknown explicit models return 404/model_not_found/param model. Invalid defaults
  return 503/default_model_unavailable. Invalid or inaccessible catalogs return
  503/model_catalog_unavailable. Validate before creating a conversation or opening SSE.
- JSON, chunks and new conversations contain the real ID. Do not migrate SQLite.
  Allow reading old conversations with the alias. Test continuation with --model.
- Do not modify global configuration or copy credentials. Terminate and reap catalog
  processes on timeout and cancellation as well. Tests must always be simulated.

## Isolated Python and files

- The custom MCP tool `python.run_python` is authorized by this feature. It
  supersedes the earlier web-only restriction when python_enabled=true. General
  terminal access and unrelated MCPs remain disabled. Selected approved public
  MCPs follow the rules in the public MCP section.
- MCP stdio bridges the turn's private Unix socket. Execution is controlled by
  FastAPI, along with conversations, quotas, two global slots and three calls per turn.
- Python requires Linux, bubblewrap, libseccomp2 and a separate uv-locked runtime
  (python-runtime group). Never execute generated code directly in FastAPI or use
  an unisolated fallback. With the feature enabled, fail startup if the real
  self-test fails. The self-test uses no inference.
- Start clean Python for each execution. Only private files persist, for 24 hours
  after upload, download or execution. Mount inputs read-only and publish verified,
  immutable outputs with opaque IDs. Reject arbitrary paths, symlinks and special files.
- python_execution events originate in the broker and are published only with
  include_events. Show code at the start and bounded console output/status/artifacts
  at completion. Do not forward raw MCP events. Artifacts is a custom extension
  independent of the events flag.
- Register executions before starting. Successful results survive a later model
  failure. Messages follow the existing commit behavior. Do not repeat executions
  after restart, cancellation or context recovery.
- `uv run --locked pytest -q` runs the offline suite. Real Linux testing is optional
  through CODEX_DEVBOX_TEST_SANDBOX=1 and CODEX_DEVBOX_TEST_RUNTIME pointing to the runtime.
- Require `tests/test_python_linux.py` before enabling the feature on a deployment. Cover
  network, credentials, processes, reads/writes, plots, CPU, memory, disk and cancellation.
  Do not replace these tests with mocks. Real Codex tests require an explicit request.
- `scripts/setup-python.sh` prepares the runtime and runs the self-test without a
  model. It does not change the activation variable. Keep the runtime outside Git
  and code backups. It lives inside the private data directory.

## Prompt library

- Preserve `/v1/prompt-projects` and its project, prompt, version and active-version
  operations. The web UI and HTTP clients share the same library.
- Store private Markdown versions under the configured data directory's
  `prompt-projects/<project_id>/<prompt_id>/`. Keep prompts and their metadata out
  of Git and logs.
- Creating a prompt activates version 1. Saving content creates an immutable
  version. Activating a later version requires an explicit operation. Renaming a
  project or prompt preserves versions. Deleting a project removes its prompts
  and versions. Require deletion confirmation in the UI.
- `prompt_id` selects the active version on an initial chat request only.
  `prompt_parameters` requires `prompt_id` and must contain exactly the active
  version's placeholder names with string values. Placeholder names use ASCII
  letters, digits and underscores, starting with a letter or underscore.
- Expand the Markdown into a prepended system message before model execution.
  Enforce the message count and rendered length limits. Reject invalid parameters
  with HTTP 400 and unknown prompts with HTTP 404 before opening SSE or creating
  a conversation. Reject prompt selection on continuation.
- Confirmed conversations retain the expanded system message even after the
  library prompt is edited or deleted. Recovery uses confirmed history.
- Preserve safe Markdown previews, unsaved-change protection and English/Spanish
  UI coverage. Verify creation, renaming, versioning, activation, deletion,
  parameter validation and chat integration with offline tests.

## Public MCP servers

- Preserve `/v1/mcps` for public IDs/names and `/v1/mcps/admin`, `/probe`, creation,
  update and deletion for management. Persist approved connections and tool names
  in `mcps.sqlite3` under the private data directory.
- Management requires `CODEX_DEVBOX_MCP_ADMIN_KEY` through `X-MCP-Admin-Key`.
  Missing configuration returns 503 and invalid credentials return 401. Keep
  management responses uncached. Public listing and chat selection do not require
  the management key.
- Probe the URL without inference and approve only distinct advertised tool names.
  Support public HTTPS port 443 Streamable HTTP with JSON or SSE POST responses.
  Preserve DNS/public-address and TLS checks during discovery and execution.
  Reject redirects, private addresses, OAuth and GET SSE channels.
- Accept up to eight approved `mcp_ids` per turn, using `app-server` only. Reject
  selection with `exec` using HTTP 400 and unknown IDs with HTTP 404 before SSE
  or conversation creation. Configure only approved tools through the controlled
  bridge without changing global Codex configuration.
- Selected tools receive model-generated arguments and can affect remote services.
  Preserve the selected-tool allowlist and instructions to use relevant selected
  tools before answering. Do not enable unrelated tools to obtain activity.
- With `include_events`, publish filtered mcp_tool_call activity containing id,
  mcp_id, server_name, tool and status. Exclude arguments, results and internal
  errors. Keep activity outside persisted message history and complete JSON
  responses. Preserve cancellation and failed-turn commit behavior.
- The web sends the management key only over HTTPS or loopback for both services.
  Keep it in tab memory until locking, reload or API change. Preserve selection
  per conversation/browser and full English/Spanish UI coverage.
- Use simulated MCP discovery and CLI processes in default tests. Cover management
  authorization, persistence, approved tools, URL restrictions, backend validation,
  per-turn selection, filtered events and cancellation without contacting real servers.

## CLI prompt delimiters

- Send a prompt with exactly two blocks, api_instructions and conversation_messages.
  App Server receives it as the text input to `turn/start` over stdio. `exec`
  receives it directly through stdin. The second block contains the JSON transcript
  with its roles. Escape < and > as JSON Unicode escapes to prevent client messages
  from closing delimiters while preserving their content after decoding. The tags
  provide neither native OpenAI roles nor an isolation mechanism.
- For generated files/images, ask the model to include links and expiry in the final
  answer, using actual url/expires_at values and explaining the renewable 24-hour
  retention. Do not invent absolute URLs or dates, or promise that model text
  replaces structured artifacts metadata.
- CODEX_DEVBOX_PUBLIC_BASE_URL provides the trusted HTTP(S) base for file links.
  Apply it centrally when serializing references, including MCP results, JSON, SSE,
  uploads and listings. Preserve relative paths when unset. Never infer it from
  Host, X-Forwarded-* or model text.

## Independent web application and separate deployments

- The API no longer serves `/app/`. The React/TypeScript/Vite/Tailwind frontend lives
  in `web/`. Its FastAPI/Uvicorn static service lives in `web/server/`, has its own
  uv project and lockfile, and must not import `api` or access its private data.
- The API uses port 8000 and service `codex-devbox-api`. The web uses port 3000,
  service `codex-devbox-web`. Remote directories come from deployment configuration.
- Preferences stores the base URL, theme and language per browser. Configure the
  initial endpoint through `CODEX_WEB_API_BASE_URL`, and CORS through
  `CODEX_DEVBOX_CORS_ORIGINS` with explicit origins, without wildcards or credentials.
- Editing content creates immutable versions. Activation is explicit. Renaming
  projects or prompts does not create versions. Deletions require confirmation.
- Web checks use `cd web && npm ci && npm run lint && npm run build && npm test`.
  Static server tests live in `web/server/tests/` and run with
  `uv run --locked pytest -q` from `web/server/`. Shared deployment tests live in
  `tests/test_deploy.py`. Local Playwright uses Chromium (install once with
  `npx playwright install chromium`), a synthetic API on 18000 and web on 13000.
  Do not use the remote server or real Codex.
- `scripts/deploy-api.sh` updates only the API. `scripts/deploy-web.sh` updates only
  the web and supports first installation. `scripts/deploy.sh` updates both with
  joint rollback. The shared local driver is `scripts/deploy-component.sh`.
- `deploy/apply.sh` receives staging and component `api`, `web` or `all`. Private
  backups live in `~/.local/share/codex-devbox-deployments/`. Preserve remote `.env`
  and each service's prior state. Do not touch the other component during an
  individual deployment. Node is used only for building and checking on the development machine.
- Earlier references to `deploy.sh` as API-only deployment and to its former backup
  directory describe the historical flow. Use the instructions above for new
  changes. Preparing scripts does not authorize running them against a live installation.
- `DEPLOY_PREPARE_ONLY=1 ./scripts/deploy.sh` prepares and validates staging without
  sudo or service changes and prints the final command for Terminal. Private
  staging remains until applied or removed after checking the result.
- Verify units using staging executable paths to support the first web installation.
  Always install units with final paths.

## Web languages

- The web interface must always be complete in **English and Spanish**. Implement
  every new feature, change or message in both languages in the same delivery.
- Centralize text in `web/src/locales/en.ts` and `web/src/locales/es.ts` with matching
  typed keys. Use `useI18n()` in components. Do not add visible text directly in JSX
  or build translated sentences by concatenating fragments. Preserve the original
  form of product names, identifiers and user data.
- Include navigation, buttons, forms, placeholders, tooltips, accessible/ARIA names,
  dialogs, notices, errors, empty/loading states and UI examples. Use translation
  parameters and format numbers according to the active language.
- By default, detect the first English/Spanish language in `navigator.languages`.
  Fall back to English if neither is supported. Preferences offers browser language,
  English or Español and stores only that choice in `localStorage` (`devbox-language`).
- Changing language must update the UI, `html.lang` and title without reloading or
  changing user names, content, parameters, IDs or versions.
- Verify flows in both languages, browser detection and selection persistence.
  API HTTP errors and OpenAPI remain in English. Translate their web presentation
  without changing the contract. README.md is in English and README-ES.md contains
  its Spanish equivalent. Keep both synchronized. Agent explanations remain in Spanish.

## Private deployment configuration

- `scripts/.env.deploy` contains local settings and is ignored by Git. Never force-add
  it or transfer it in full. The public example is `scripts/.env.deploy.example`.
- Systemd units use placeholders replaced by the driver before transfer. Staging
  retains resolved parameters so prepare-only and apply use the same configuration.
