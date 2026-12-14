#!/usr/bin/env bash
# Shared local driver. Entry points: deploy.sh, deploy-api.sh, deploy-web.sh.
set -euo pipefail
mode=${1:?Missing component}
shift
usage() {
    cat <<HELP
Usage: ./scripts/deploy.sh | ./scripts/deploy-api.sh | ./scripts/deploy-web.sh [SSH_HOST]

Deploy $mode using scripts/.env.deploy (optional SSH_HOST override).
Runs offline checks, prepares private staging, backs up selected components,
restarts and checks health. Requires Terminal and interactive remote sudo.
DEPLOY_API_HEALTH_URL and DEPLOY_WEB_HEALTH_URL override server health URLs.
DEPLOY_PREPARE_ONLY=1 validates and uploads without sudo or changing services.
HELP
}
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then usage; exit 0; fi
if (( $# > 1 )); then usage >&2; exit 2; fi
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
source "$root/deploy/config.sh"
api_health_override=${DEPLOY_API_HEALTH_URL:-${DEPLOY_HEALTH_URL:-}}
web_health_override=${DEPLOY_WEB_HEALTH_URL:-}
if [[ -f "$root/scripts/.env.deploy" ]]; then source "$root/scripts/.env.deploy"; fi
if [[ -n "$api_health_override" ]]; then DEPLOY_API_HEALTH_URL=$api_health_override; fi
if [[ -n "$web_health_override" ]]; then DEPLOY_WEB_HEALTH_URL=$web_health_override; fi
host=${1:-${DEPLOY_SSH_HOST:-}}
if [[ ! "$host" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.@:-]*$ ]]; then echo 'Invalid SSH host.' >&2; exit 2; fi
if [[ ! -t 0 ]]; then echo 'Run this script in Terminal so sudo can request the remote password.' >&2; exit 2; fi
if [[ -z "${DEPLOY_REMOTE_USER:-}" || -z "${DEPLOY_REMOTE_HOME:-}" ]]; then
    echo 'Configure scripts/.env.deploy from scripts/.env.deploy.example first.' >&2; exit 2
fi
deploy_defaults
deploy_validate
cd "$root"
for tool in uv ssh tar; do command -v "$tool" >/dev/null; done
if [[ "$mode" != web ]]; then
    uv sync --locked --project api
    uv run --locked --project api pytest -q -c api/pyproject.toml api/tests tests
    uv run --locked --project api ruff check --config api/pyproject.toml api tests
    uv run --locked --project api ruff format --check --config api/pyproject.toml api tests
fi
if [[ "$mode" != api ]]; then
    command -v npm >/dev/null
    (
        cd web/server
        uv run --locked pytest -q
        uv run --locked ruff check .
        uv run --locked ruff format --check .
    )
    web_config=web/server/pyproject.toml
    if [[ "$mode" == web ]]; then
        uv run --locked --project web/server pytest -q -c "$web_config" tests/test_deploy.py
        uv run --locked --project web/server ruff check --config "$web_config" tests
        uv run --locked --project web/server ruff format --check --config "$web_config" tests
    fi
    (cd web && npm ci && npm run lint && npm run build)
    (cd web && npm test)
fi
local_stage=$(mktemp -d)
stage=''
prepared=false
cleanup() {
    rm -rf -- "$local_stage"
    if [[ -n "$stage" && "$prepared" != true ]]; then
        ssh -o BatchMode=yes -o ConnectTimeout=5 "$host" "rm -rf -- '$stage'" </dev/null ||
            printf 'Could not remove staging: %s\n' "$stage" >&2
    fi
}
trap cleanup EXIT
mkdir "$local_stage/deploy"
cp deploy/apply.sh deploy/config.sh "$local_stage/deploy/"
for component in api web; do
    deploy_render_unit "deploy/codex-devbox-$component.service" "$local_stage/deploy/codex-devbox-$component.service"
done
# Transfer only the resolved settings needed by the remote apply step.
for name in DEPLOY_REMOTE_USER DEPLOY_REMOTE_GROUP DEPLOY_REMOTE_HOME DEPLOY_API_DIR DEPLOY_WEB_DIR DEPLOY_UV_BIN DEPLOY_API_BASE_URL DEPLOY_CORS_ORIGINS DEPLOY_API_HEALTH_URL DEPLOY_WEB_HEALTH_URL; do
    printf '%s=%q\n' "$name" "${!name}"
done > "$local_stage/deploy/settings.sh"
if [[ "$mode" != web ]]; then
    mkdir "$local_stage/api"
    # Explicit allowlist: never send .env, private data, runtime or keys.
    (
        cd api
        cp -R src scripts tests pyproject.toml uv.lock .python-version .env.example "$local_stage/api/"
    )
    cp -R deploy .gitignore README.md AGENTS.md "$local_stage/api/"
fi
if [[ "$mode" != api ]]; then
    mkdir -p "$local_stage/web/server"
    cp -R web/dist "$local_stage/web/"
    cp web/server/server.py web/server/pyproject.toml web/server/uv.lock "$local_stage/web/server/"
    cp web/.env.example "$local_stage/web/.env.example"
fi
stage_parent="$DEPLOY_REMOTE_HOME/.cache/codex-devbox-deploy"
stage=$(ssh -o BatchMode=yes -o ConnectTimeout=10 "$host" "set -eu
    test \"\$(id -un)\" = '$DEPLOY_REMOTE_USER'
    test \"\$HOME\" = '$DEPLOY_REMOTE_HOME'
    test -d '$DEPLOY_API_DIR'
    test ! -L '$DEPLOY_API_DIR'
    test -x '$DEPLOY_UV_BIN'
    umask 077
    mkdir -p '$stage_parent'
    mktemp -d '$stage_parent/deploy.XXXXXXXX'")
stage_suffix=${stage#"$stage_parent/deploy."}
if [[ "$stage" != "$stage_parent/deploy."* || ! "$stage_suffix" =~ ^[a-zA-Z0-9]+$ ]]; then
    stage=''; echo 'Unexpected staging path; stopping.' >&2; exit 1
fi
COPYFILE_DISABLE=1 tar --no-xattrs --exclude='__pycache__' -czf - -C "$local_stage" . |
    ssh -o BatchMode=yes "$host" "tar -xzf - -C '$stage'"
if [[ "${DEPLOY_PREPARE_ONLY:-0}" == 1 ]]; then
    ssh -o BatchMode=yes "$host" "bash '$stage/deploy/apply.sh' '$stage' '$mode' --prepare-only"
    prepared=true
    printf '\nPrepared. Run in Terminal to enter sudo and apply:\n'
    printf 'ssh -t %s "bash '\''%s/deploy/apply.sh'\'' '\''%s'\'' '\''%s'\''"\n' "$host" "$stage" "$stage" "$mode"
    exit 0
fi
ssh -t -o BatchMode=yes "$host" "bash '$stage/deploy/apply.sh' '$stage' '$mode'"
