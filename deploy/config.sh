#!/usr/bin/env bash
# Shared deployment settings. Source only trusted, locally maintained configuration.
deploy_defaults() {
    DEPLOY_REMOTE_USER=${DEPLOY_REMOTE_USER:-$(id -un)}
    DEPLOY_REMOTE_GROUP=${DEPLOY_REMOTE_GROUP:-$DEPLOY_REMOTE_USER}
    DEPLOY_REMOTE_HOME=${DEPLOY_REMOTE_HOME:-$HOME}
    DEPLOY_API_DIR=${DEPLOY_API_DIR:-$DEPLOY_REMOTE_HOME/projects/codex-devbox-api}
    DEPLOY_WEB_DIR=${DEPLOY_WEB_DIR:-$DEPLOY_REMOTE_HOME/projects/codex-devbox-web}
    DEPLOY_UV_BIN=${DEPLOY_UV_BIN:-$DEPLOY_REMOTE_HOME/.local/bin/uv}
    DEPLOY_API_BASE_URL=${DEPLOY_API_BASE_URL:-http://localhost:8000}
    DEPLOY_CORS_ORIGINS=${DEPLOY_CORS_ORIGINS:-http://localhost:3000,http://localhost:5173}
    DEPLOY_API_HEALTH_URL=${DEPLOY_API_HEALTH_URL:-${DEPLOY_HEALTH_URL:-http://127.0.0.1:8000/health}}
    DEPLOY_WEB_HEALTH_URL=${DEPLOY_WEB_HEALTH_URL:-http://127.0.0.1:3000/health}
}
deploy_validate() {
    local name value
    for name in DEPLOY_REMOTE_USER DEPLOY_REMOTE_GROUP; do
        value=${!name}
        [[ "$value" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "Invalid deployment user/group: $name" >&2; return 2; }
    done
    for name in DEPLOY_REMOTE_HOME DEPLOY_API_DIR DEPLOY_WEB_DIR DEPLOY_UV_BIN; do
        value=${!name}
        [[ "$value" =~ ^/[a-zA-Z0-9_./-]+$ && "$value" != */../* && "$value" != */.. && "$value" != / ]] || {
            echo "Invalid absolute deployment path: $name" >&2; return 2;
        }
    done
    [[ "$DEPLOY_API_DIR" != "$DEPLOY_WEB_DIR" && "$DEPLOY_API_DIR/" != "$DEPLOY_WEB_DIR/"* && "$DEPLOY_WEB_DIR/" != "$DEPLOY_API_DIR/"* ]] || {
        echo 'Deployment project directories must be separate.' >&2; return 2;
    }
    for name in DEPLOY_API_BASE_URL DEPLOY_CORS_ORIGINS DEPLOY_API_HEALTH_URL DEPLOY_WEB_HEALTH_URL; do
        value=${!name}
        [[ "$value" =~ ^https?://[a-zA-Z0-9.:/,_-]+$ ]] || { echo "Invalid deployment URL: $name" >&2; return 2; }
    done
}
deploy_project() {
    if [[ "$1" == api ]]; then printf '%s' "$DEPLOY_API_DIR"; else printf '%s' "$DEPLOY_WEB_DIR"; fi
}
deploy_render_unit() {
    local text name
    text=$(cat "$1")
    for name in DEPLOY_REMOTE_USER DEPLOY_REMOTE_GROUP DEPLOY_REMOTE_HOME DEPLOY_API_DIR DEPLOY_WEB_DIR DEPLOY_API_BASE_URL DEPLOY_CORS_ORIGINS; do
        text=${text//@@$name@@/${!name}}
    done
    printf '%s\n' "$text" > "$2"
}
