![Codex Devbox](docs/assets/logo.svg)

# Codex Devbox

[English](README.md) · [Español](README-ES.md)

## Índice

- [Para qué sirve Codex Devbox](#section-1)
- [Ejecución local](#section-2)
- [Configuración](#section-3)
- [Despliegue en Proxmox](#section-4)
- [Biblioteca de prompts y MCP públicos](#section-5)
- [Búsqueda web y Python aislado](#section-6)
- [Referencia de la API HTTP](#section-7)
- [Contrato de chat y modelos](#section-8)
- [Ejemplos](#section-9)
- [Cómo se ejecuta un turno Codex](#section-10)
- [Persistencia y recuperación](#section-11)
- [Desarrollo y verificación](#section-12)
- [Licencia y referencias](#section-13)

<a id="section-1"></a>

## Para qué sirve Codex Devbox

Codex Devbox es una API de chat y una interfaz web de alojamiento propio, construidas con Python 3.13, FastAPI, SQLite y React. Ejecuta Codex CLI con la autenticación configurada para el usuario del servicio.

Ofrece un subconjunto de OpenAI Chat Completions para texto. Cada petición ejecuta `codex app-server` (backend JSON-RPC predeterminado) o `codex exec`. La API y la web se ejecutan en tu servidor. La inferencia utiliza el servicio asociado al login de Codex y consume los límites de esa cuenta. [Autenticación de Codex](https://learn.chatgpt.com/docs/auth).

La web permite conversar, mantener prompts versionados agrupados por proyectos y registrar servidores MCP públicos. Los clientes HTTP pueden utilizar esos prompts y MCP mediante sus IDs. La búsqueda web nativa y Python aislado opcional permiten investigar, calcular, analizar datos y generar archivos.

Es un proyecto personal pequeño publicado como punto de partida para crear tu propio fork. El mantenimiento será limitado. Adáptalo a tus necesidades y mantén tu instalación. El código se distribuye con Apache License 2.0. [Licencia](LICENSE).

<a id="section-2"></a>

## Ejecución local

Instala Python >=3.13, uv y una versión compatible de Codex CLI. Compilar la web requiere Node 24 LTS y npm. Codex debe admitir app-server por stdio, `exec --json`, reanudación explícita y los flags de configuración de los adaptadores. Ejecuta el servidor con el mismo usuario que inició sesión en Codex.

Desde la raíz del repositorio, arranca la API en una terminal. Los comandos siguientes usan los valores predeterminados y configuración de loopback. Para guardar ajustes, crea `api/.env` a partir de la tabla de configuración y cárgalo con `--env-file .env`. El archivo de ejemplo usa valores genéricos; revísalos para tu entorno antes de copiarlo.

```bash
codex --version
codex login status
# If needed / Si hace falta
codex login --device-auth
cd api
uv sync --locked
CODEX_DEVBOX_HOST=127.0.0.1 uv run --locked python -m api
```

En otra terminal, desde la raíz del repositorio

```bash
cd web
npm ci
npm run build
cd ..
CODEX_WEB_HOST=127.0.0.1 CODEX_WEB_API_BASE_URL=http://localhost:8000/v1 \
  uv run --locked --project web/server python web/server/server.py
```

Abre [la web](http://localhost:3000), [Swagger](http://localhost:8000/docs) u [OpenAPI](http://localhost:8000/openapi.json). Comprueba `curl --fail http://localhost:8000/health`. Health comprueba FastAPI sin llamar a Codex. Para recarga del frontend, ejecuta `npm run dev` desde `web/` con el servidor estático en 3000 y abre el puerto 5173.

La API usa un worker. Cualquier persona que alcance el servicio puede usar el chat, las conversaciones y los prompts. Despliégala en una red privada de confianza. La administración MCP requiere su propia clave. El servidor web tiene proyecto uv independiente y sirve `web/dist/`. La interfaz admite inglés y español, detección del idioma del navegador y preferencias persistidas de idioma, tema y URL de API.

<a id="section-3"></a>

## Configuración

Los archivos de entorno se cargan explícitamente. Desde `api/`, usa `uv run --locked --env-file .env python -m api`. El servidor web lee su propio entorno. Los orígenes CORS deben ser explícitos, sin rutas ni comodines. Las preferencias del navegador esperan una URL de API terminada en `/v1`.

| Variable | Predeterminado | Función |
| --- | --- | --- |
| `CODEX_DEVBOX_HOST` | `0.0.0.0` | Dirección de escucha |
| `CODEX_DEVBOX_PORT` | `8000` | Puerto HTTP |
| `CODEX_DEVBOX_TIMEOUT_SECONDS` | `120` | Timeout del turno completo, >0 y <=3600 segundos |
| `CODEX_DEVBOX_MODEL` | `—` | ID de modelo visible predeterminado |
| `CODEX_DEVBOX_CODEX_BIN` | `codex` | Ejecutable CLI |
| `CODEX_DEVBOX_DATA_DIR` | `~/.local/share/codex-devbox-api` | Directorio privado de datos |
| `CODEX_DEVBOX_WEB_SEARCH` | `live` | live / cached / disabled |
| `CODEX_DEVBOX_MCP_ADMIN_KEY` | `—` | Clave de administración MCP |
| `CODEX_DEVBOX_CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Orígenes web permitidos |
| `CODEX_DEVBOX_PUBLIC_BASE_URL` | `—` | Base HTTP(S) fiable para enlaces de archivos |
| `CODEX_DEVBOX_PYTHON_ENABLED` | `false` | Activar Python aislado |
| `CODEX_DEVBOX_PYTHON_RUNTIME` | `~/.local/share/codex-devbox-api/python-runtime` | Runtime separado |
| `CODEX_DEVBOX_PYTHON_BWRAP` | `/usr/bin/bwrap` | Ejecutable bubblewrap |
| `CODEX_WEB_HOST` | `0.0.0.0` | Dirección de escucha web |
| `CODEX_WEB_PORT` | `3000` | Puerto web |
| `CODEX_WEB_API_BASE_URL` | `http://localhost:8000/v1` | URL inicial de API para el navegador |

`HOME` y el `CODEX_HOME` opcional seleccionan el login existente de Codex. La aplicación reutiliza ese login sin copiar credenciales. Los enlaces de archivos usan la base pública configurada o rutas relativas si se omite.

<a id="section-4"></a>

## Despliegue en Proxmox

Instala Codex e inicia sesión en tu VM o contenedor. Desde la raíz, crea la configuración local del despliegue.

```bash
cp scripts/.env.deploy.example scripts/.env.deploy
chmod 600 scripts/.env.deploy
```

Edita `scripts/.env.deploy` con tu host SSH, usuario/grupo remoto, HOME remoto, rutas de API, web y uv, URL de API y orígenes CORS. Es un archivo Bash de confianza con asignaciones de variables, ignorado por Git. El ejemplo genérico se incluye en el repositorio. Usa rutas absolutas sin espacios. Las URLs admiten HTTP(S), nombres DNS o IPv4 y puertos. Los directorios de API y web deben estar separados.

Los scripts cargan ese archivo local. Un argumento SSH sustituye `DEPLOY_SSH_HOST` para esa ejecución. `deploy-api.sh` actualiza la API, `deploy-web.sh` instala o actualiza la web y `deploy.sh` actualiza ambos. Requieren una terminal con sudo interactivo remoto. La API debe estar instalada previamente. Node compila la web en el equipo de desarrollo.

Las unidades systemd son plantillas que se generan con tus ajustes. El staging recibe sólo los parámetros resueltos necesarios para aplicar el despliegue. `DEPLOY_PREPARE_ONLY=1 ./scripts/deploy.sh` valida staging y muestra el comando final, conservando también los health checks configurados. Los `.env` remotos de API y web se conservan. Ajusta allí los puertos de aplicación si cambias los health checks. Los backups privados preservan código, configuración y estados para rollback. Los datos y las sesiones Codex se conservan.

<a id="section-5"></a>

## Biblioteca de prompts y MCP públicos

En la web, crea un proyecto y un prompt con contenido Markdown. La creación activa la versión 1. Guardar contenido editado crea una versión inmutable que debes activar explícitamente. Renombrar conserva las versiones. Borrar un proyecto elimina sus prompts y versiones.

Los parámetros como `{{language}}` reciben valores de texto. Sus nombres usan letras ASCII, dígitos y guion bajo, empezando por letra o guion bajo. Envía exactamente los parámetros de la versión activa. Incluye `prompt_id` y el `prompt_parameters` opcional en la primera petición. La API antepone el prompt resuelto como mensaje system. Las conversaciones confirmadas conservan ese texto tras posteriores cambios o borrados.

![Biblioteca de prompts con proyectos, selección de versiones, vista previa Markdown y parámetros.](docs/screenshots/prompt-library-es.png)

Configura `CODEX_DEVBOX_MCP_ADMIN_KEY` para administrar MCP públicos. En la web, desbloquea la administración, prueba una URL, selecciona herramientas anunciadas y guarda la conexión. La clave permanece en memoria de la pestaña hasta bloquear, recargar o cambiar de API. El navegador exige HTTPS o loopback en ambos servicios al enviar la clave.

Las conexiones MCP admiten servidores públicos HTTPS en puerto 443 con Streamable HTTP y respuestas JSON o SSE a POST. Se verifican DNS y TLS en cada conexión. Se rechazan redirecciones, direcciones privadas, OAuth y canales SSE por GET. Las herramientas seleccionadas reciben argumentos generados por el modelo y pueden tener efectos en el servidor remoto. Selecciona herramientas adecuadas para tu instalación.

Envía hasta ocho `mcp_ids` aprobados en cada turno con `app-server`. La web recuerda la selección por conversación y navegador. Un ID desconocido devuelve 404 antes de la inferencia. Seleccionar MCP con `exec` devuelve 400.

![Administración de MCP públicos con prueba de conexión y selección de herramientas aprobadas.](docs/screenshots/public-mcps-es.png)

<a id="section-6"></a>

## Búsqueda web y Python aislado

La búsqueda web nativa usa `live`, `cached` o `disabled`. Al habilitarla queda disponible para Codex. Su uso depende de la petición y del modelo.

Python está desactivado por defecto y requiere Linux, bubblewrap, libseccomp2 y un runtime separado bloqueado con NumPy, pandas y Matplotlib. Instala las dependencias del sistema con el gestor de paquetes de tu distribución. Desde `api/`, prepara y prueba el runtime antes de activarlo.

```bash
uv sync --locked
export CODEX_DEVBOX_PYTHON_RUNTIME="$HOME/.local/share/codex-devbox-api/python-runtime"
./scripts/setup-python.sh
CODEX_DEVBOX_TEST_SANDBOX=1 CODEX_DEVBOX_TEST_RUNTIME="$CODEX_DEVBOX_PYTHON_RUNTIME" \
  uv run --locked pytest tests/test_python_linux.py -q
CODEX_DEVBOX_PYTHON_ENABLED=true uv run --locked python -m api
```

El script espera `/usr/bin/python3` compatible con Python 3.13 y `bwrap` en PATH. El arranque realiza una prueba real del sandbox sin inferencia y falla si el aislamiento no está disponible.

Cada llamada Python empieza desde cero. Las entradas son de sólo lectura bajo `/input/<file_id>/<name>` y las salidas van a `/work/out`. La terminal general sigue desactivada. Los límites son dos slots globales, tres llamadas por turno, 30 segundos de reloj, 15 de CPU, 1 GiB de memoria virtual, 64 MiB de trabajo y 16 MiB temporales. La consola admite 16 KiB por flujo. Los archivos tienen un límite de 10 MiB cada uno, 32 archivos activos y 64 MiB por conversación, con 1 GiB global.

Las subidas admiten CSV, JSON, TXT y PY. Los resultados también admiten PNG. Los archivos caducan a las 24 horas desde la última subida, descarga o ejecución Python de su conversación. Listarlos conserva la caducidad. Las salidas exitosas permanecen disponibles aunque falle después el turno del modelo. Usa los metadatos estructurados de `artifacts` para enlaces y caducidad.

<a id="section-7"></a>

## Referencia de la API HTTP

El chat usa peticiones, respuestas y errores con formato OpenAI y extensiones propias. El SDK puede usar `api_key="unused"`. El chat carece de validación de token HTTP. Sólo la administración MCP requiere `X-MCP-Admin-Key`.

Las tablas siguientes enumeran todas las operaciones de la API. Swagger en `/docs` y el esquema en `/openapi.json` describen los modelos de petición y respuesta. El servidor web independiente ofrece `/health`, `/config.json` y el frontend compilado.

| Método | Ruta | Operación |
| --- | --- | --- |
| GET | `/health` | Estado del servicio |
| GET | `/v1/models` | Modelos visibles y alias codex |
| GET | `/v1/models/{model}` | Descriptor del modelo |
| POST | `/v1/chat/completions` | Chat JSON o SSE |
| GET | `/v1/conversations` | Historial paginado, limit 1–100 y offset |
| POST | `/v1/conversations` | Crear conversación vacía sin inferencia |
| GET | `/v1/conversations/{conversation_id}` | Mensajes confirmados y metadatos |
| POST | `/v1/conversations/{conversation_id}/files` | Subida binaria con ?filename=data.csv |
| GET | `/v1/conversations/{conversation_id}/files` | Listar archivos activos |
| GET | `/v1/conversations/{conversation_id}/files/{file_id}/content` | Descargar adjunto |
| DELETE | `/v1/conversations/{conversation_id}/files/{file_id}` | Borrar archivo |
| GET | `/v1/prompt-projects` | Listar proyectos |
| POST | `/v1/prompt-projects` | Crear con name |
| GET | `/v1/prompt-projects/{project_id}` | Proyecto y prompts |
| PATCH | `/v1/prompt-projects/{project_id}` | Renombrar con name |
| DELETE | `/v1/prompt-projects/{project_id}` | Borrar proyecto y prompts |
| POST | `/v1/prompt-projects/{project_id}/prompts` | Crear con name y markdown |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Prompt y números de versión |
| PATCH | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Renombrar con name |
| DELETE | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}` | Borrar prompt y versiones |
| POST | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/versions` | Crear con markdown |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/versions/{version}` | Leer versión |
| GET | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/active-version` | Leer versión activa |
| PUT | `/v1/prompt-projects/{project_id}/prompts/{prompt_id}/active-version` | Activar con entero version |
| GET | `/v1/mcps` | IDs y nombres públicos |
| GET | `/v1/mcps/admin` | Conexiones administradas * |
| POST | `/v1/mcps/probe` | Descubrir herramientas con url * |
| POST | `/v1/mcps` | Crear con name, url y tools * |
| PUT | `/v1/mcps/{entry_id}` | Reemplazar conexión con name, url y tools * |
| DELETE | `/v1/mcps/{entry_id}` | Borrar conexión * |

* Requiere la clave de administración. Las operaciones de archivos requieren Python habilitado.

<a id="section-8"></a>

## Contrato de chat y modelos

`messages` admite 1–64 mensajes de texto con roles system, developer, user o assistant y hasta 16 384 caracteres cada uno. `model` usa `codex` por defecto. `stream` es false por defecto, `n` admite 1 y el `reasoning_effort` opcional se pasa a Codex. Las opciones no soportadas devuelven HTTP 400, incluidas temperature, max_tokens, response_format y tools del cliente. Imágenes, audio y Responses API quedan fuera del contrato implementado.

Los campos propios son `conversation_id`, `codex_backend`, `prompt_id`, `prompt_parameters`, `mcp_ids` y `stream_options.include_events`. En el SDK usa `extra_body` para estas extensiones. El backend se elige por turno y usa `app-server` por defecto.

Sin ID, la API crea una conversación. Para continuar, envía sólo mensajes nuevos con el ID recibido. Las respuestas JSON y todos los chunks incluyen `conversation_id`, también devuelto en `X-Conversation-ID`. Se diferencia del ID de completion y del thread interno de Codex.

La resolución del modelo usa el ID explícito, después `CODEX_DEVBOX_MODEL`, la configuración Codex y el predeterminado del catálogo visible. El descubrimiento usa sólo metadatos, todas las páginas visibles y caché de 60 segundos, con timeout total de 10 segundos. Un modelo explícito desconocido devuelve 404/model_not_found. Un predeterminado inválido devuelve 503/default_model_unavailable. Un fallo del catálogo devuelve 503/model_catalog_unavailable. Se valida antes de crear conversación o abrir SSE. Las respuestas contienen el ID de modelo resuelto.

SSE transmite deltas reales del CLI en envelopes chat.completion.chunk y termina con `[DONE]`. `include_usage` añade uso opcionalmente. `include_events` añade chunks de actividad con choices vacío y `codex_event` para inicio del turno, búsquedas, Python y llamadas MCP. Los eventos web muestran campos permitidos de consulta y acción, los de Python muestran código y resultados acotados, y los de MCP servidor, herramienta y estado. Los eventos contienen actividad filtrada. `artifacts` aparece independientemente del flag de eventos en JSON o en el chunk final exitoso.

Los errores usan `{"error":{"message":"…","type":"…","param":null,"code":"…"}}`. La validación devuelve 400, recursos desconocidos 404, fallos CLI 502, almacenamiento/catálogo/features no disponibles 503 y timeout 504. Las cuotas de archivos devuelven 413 y los caducados 410. Tras empezar SSE, los errores conservan HTTP 200 y llegan en un frame error seguido de `[DONE]`, sin chunk de cierre exitoso.

<a id="section-9"></a>

## Ejemplos

Instala `curl` y `jq`. Ejecuta los bloques en la misma shell contra tu servidor. Los ejemplos de chat consumen uso de Codex.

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

Registra un MCP público después de configurar la clave de administración y revisar sus herramientas. Este ejemplo contacta con Microsoft Learn.

```bash
# Enter the key configured on your API / Introduce la clave de tu API
read -r MCP_ADMIN_KEY
MCP_URL=https://learn.microsoft.com/api/mcp
PROBE=$(jq -n --arg url "$MCP_URL" '{url:$url}' \
  | curl --fail-with-body -sS "$BASE_URL/v1/mcps/probe" \
    -H "X-MCP-Admin-Key: $MCP_ADMIN_KEY" \
    -H 'Content-Type: application/json' --data-binary @-)
printf '%s' "$PROBE" | jq
# Choose an advertised tool / Elige una herramienta anunciada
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

Con Python habilitado, sube datos, solicita un análisis y descarga el archivo original. Descarga los generados mediante las URLs o IDs de artifacts devueltos.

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

Con el SDK Python de OpenAI instalado, elige el backend exec así.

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

## Cómo se ejecuta un turno Codex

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

FastAPI arranca un subprocess privado por turno. App Server intercambia JSON-RPC por stdio, crea o reanuda explícitamente un thread, verifica su configuración efectiva y envía una entrada de texto a `turn/start`. El adaptador exec envía UTF-8 por stdin a `codex exec --json` o `codex exec resume <ID>`. El modelo seleccionado se pasa explícitamente a ambos backends. La cancelación intenta `turn/interrupt` y termina y recoge el grupo de procesos.

El constructor compartido en `api/src/api/codex_common.py` crea exactamente dos bloques de texto. Este ejemplo reducido muestra su forma.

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

`api_instructions` lo construye el servidor en cada turno. Contiene comportamiento del asistente, herramientas habilitadas, instrucciones de MCP seleccionados, contexto de archivos Python y reglas de entrega de artifacts. Los mensajes system del cliente permanecen en la transcripción JSON. `conversation_messages` contiene pares role/content. Una conversación nueva contiene los mensajes enviados, con el prompt expandido al principio si se selecciona. Una continuación válida contiene mensajes nuevos. La recuperación contiene el historial confirmado de SQLite seguido de mensajes nuevos.

La serialización JSON escapa `<` y `>` como `\u003c` y `\u003e`, conservando el contenido al decodificar e impidiendo que los mensajes cierren delimitadores. Estos delimitadores textuales describen los roles a Codex. El acceso a herramientas se controla mediante la configuración CLI, las herramientas aprobadas y el sandbox. Codex usa un directorio dedicado de sólo lectura con aprobaciones never. Terminal, herramientas de imagen, apps, plugins, hooks y multiagente están desactivados. Python y MCP públicos seleccionados se habilitan mediante sus puentes controlados.

<a id="section-11"></a>

## Persistencia y recuperación

SQLite conserva el historial HTTP confirmado. Codex guarda su contexto de sesión por separado en el perfil del usuario del servicio. El Markdown de prompts vive bajo `prompt-projects/`, las conexiones MCP en `mcps.sqlite3` y los archivos privados y runtime bajo el directorio de datos.

Los turnos se serializan por conversación. Antes de arrancar Codex, la API marca el turno pendiente. Confirma mensajes y thread ID tras una respuesta válida, finalización exitosa y exit code 0. Los turnos interrumpidos dejan el historial sin confirmar. La siguiente petición reconstruye una sesión Codex desde SQLite conservando el ID público. Los turnos fallidos no se reintentan automáticamente con otro backend.

Ejecuta un worker y una instancia por base de datos. Las conversaciones persisten sin caducidad automática. Ante una petición incierta, consulta historial y artifacts antes de reintentar. Para copias consistentes, usa backup de SQLite o detén el servicio antes de copiar los datos, incluidos archivos WAL. Conserva las sesiones Codex por separado. La API descarta stderr y evita registrar prompts y respuestas privados.

<a id="section-12"></a>

## Desarrollo y verificación

El paquete Python es `api`, situado en `api/src/api/`. Su proyecto uv es `api/`. El frontend React/TypeScript/Vite/Tailwind está en `web/`, con servidor estático Python independiente en `web/server/`. Las pruebas compartidas de despliegue están en `tests/`.

Ejecuta estas comprobaciones desde la raíz.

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

Las pruebas predeterminadas son offline y usan Codex simulado en subprocess reales. Playwright usa servicios sintéticos en puertos 18000 y 13000. Las pruebas Linux ejecutan Python aislado real sin inferencia del modelo. Las comprobaciones históricas de la instalación están en las notas personales.

Una validación real solicitada explícitamente puede ejecutarse desde `api/` con `uv run --locked python scripts/check_live.py --live --base-url http://127.0.0.1:8000`. Realiza dos llamadas reales, consume uso y conserva una conversación sintética.

Ante fallos CLI, comprueba `codex --version`, `codex login status` con HOME/CODEX_HOME del usuario del servicio, ruta del ejecutable y límites de la cuenta. Health puede funcionar aunque falle la inferencia. Configura timeouts del cliente superiores al del servidor y desactiva reintentos automáticos ante estado incierto.

<a id="section-13"></a>

## Licencia y referencias

Publicado bajo Apache License 2.0. Puedes crear forks y adaptaciones. La disponibilidad de mantenimiento y soporte es limitada. [LICENSE](LICENSE).

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Modo no interactivo de Codex](https://learn.chatgpt.com/docs/non-interactive-mode)
- [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
