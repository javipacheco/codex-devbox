#!/usr/bin/env bash
# Internal transactional deployment. Never invoked automatically against production.
set -Eeuo pipefail
umask 077
stage=${1:?Missing staging directory}
mode=${2:?Missing component: api, web or all}
action=${3:-apply}
[[ "$action" == apply || "$action" == --prepare-only ]] || exit 2
[[ "$mode" == api || "$mode" == web || "$mode" == all ]] || exit 2
[[ -d "$stage" && ! -L "$stage" ]] || exit 2
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"
if [[ -f "$stage/deploy/settings.sh" ]]; then source "$stage/deploy/settings.sh"; fi
deploy_defaults
deploy_validate
uv="$DEPLOY_UV_BIN"
unit_dir=${DEPLOY_UNIT_DIR:-/etc/systemd/system}
backups="$HOME/.local/share/codex-devbox-deployments"
components=()
[[ "$mode" == web ]] || components+=(api)
[[ "$mode" == api ]] || components+=(web)
[[ -x "$uv" ]] || exit 1
command -v curl tar >/dev/null
mkdir -p "$stage/verify"
# Validate every component before touching a running installation.
for component in "${components[@]}"; do
    service="codex-devbox-$component"
    source="$stage/$component"
    if [[ ! -d "$source" || -L "$source" || -e "$source/.env" ]]; then
        echo "Invalid staging directory: $component" >&2
        exit 1
    fi
    project=$(deploy_project "$component")
    [[ ! -L "$project" ]] || exit 1
    if [[ "$component" == api ]]; then
        [[ -d "$project" && -f "$unit_dir/$service.service" ]] || exit 1
        "$uv" sync --locked --no-dev --project "$source"
        (cd "$source" && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c 'from api.main import create_app')
    else
        "$uv" sync --locked --no-dev --project "$source/server"
        (cd "$source/server" && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c 'from server import create_app; create_app()')
    fi
    # Verify the staged executable, including on the web's first installation.
    sed "s|$project|$source|g" "$stage/deploy/$service.service" > "$stage/verify/$service.service"
    systemd-analyze verify "$stage/verify/$service.service"
done
if [[ "$action" == --prepare-only ]]; then
    printf 'Staging validated. No services changed.\n'
    exit 0
fi
sudo -v
mkdir -p "$backups" "$(dirname "$DEPLOY_API_DIR")" "$(dirname "$DEPLOY_WEB_DIR")"
chmod 700 "$backups"
backup=$(mktemp -d "$backups/backup-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX")
printf 'Recovery copy: %s\n' "$backup"
for component in "${components[@]}"; do
    service="codex-devbox-$component"
    project=$(deploy_project "$component")
    mkdir "$backup/$component"
    [[ ! -d "$project" ]] || cp -a "$project" "$backup/$component/project"
    [[ ! -f "$unit_dir/$service.service" ]] || cp -a "$unit_dir/$service.service" "$backup/$component/unit"
    if systemctl is-active --quiet "$service"; then touch "$backup/$component/active"; fi
    if systemctl is-enabled --quiet "$service"; then touch "$backup/$component/enabled"; fi
done
restore() {
    status=$?
    trap - ERR INT TERM HUP
    set +e
    failed=0
    printf 'Deployment failed. Restoring selected components...\n' >&2
    for component in "${components[@]}"; do
        # Untouched components already match their original state.
        [[ -f "$backup/$component/touched" ]] || continue
        service="codex-devbox-$component"
        project=$(deploy_project "$component")
        if [[ -f "$unit_dir/$service.service" ]]; then
            sudo systemctl stop "$service" || failed=1
        fi
        if [[ -d "$project" ]]; then mv "$project" "$backup/$component/failed-project" || failed=1; fi
        if [[ -d "$backup/$component/project" ]]; then
            cp -a "$backup/$component/project" "$project" || failed=1
        fi
        if [[ -f "$backup/$component/unit" ]]; then
            sudo install -m 0644 "$backup/$component/unit" "$unit_dir/$service.service" || failed=1
        else
            if [[ -f "$unit_dir/$service.service" ]]; then
                sudo systemctl disable "$service" || failed=1
                sudo rm -f -- "$unit_dir/$service.service" || failed=1
            fi
        fi
    done
    sudo systemctl daemon-reload || failed=1
    for component in "${components[@]}"; do
        [[ -f "$backup/$component/touched" ]] || continue
        service="codex-devbox-$component"
        if [[ -f "$backup/$component/enabled" ]]; then
            sudo systemctl enable "$service" || failed=1
        elif [[ -f "$backup/$component/unit" ]]; then
            sudo systemctl disable "$service" || failed=1
        fi
        if [[ -f "$backup/$component/active" ]]; then
            sudo systemctl start "$service" || failed=1
        fi
    done
    if (( failed )); then
        printf 'Automatic recovery incomplete. Inspect %s\n' "$backup" >&2
    else
        printf 'Previous state restored. Recovery files: %s\n' "$backup" >&2
    fi
    exit "$status"
}
trap restore ERR
trap 'false' INT TERM HUP
for component in "${components[@]}"; do
    service="codex-devbox-$component"
    project=$(deploy_project "$component")
    touch "$backup/$component/touched"
    if [[ -f "$unit_dir/$service.service" ]]; then sudo systemctl stop "$service"; fi
    # Build a clean replacement; remote configuration is the only copied private file.
    if [[ -d "$project" ]]; then mv "$project" "$backup/$component/replaced-project"; fi
    mkdir "$project"
    if [[ -f "$backup/$component/project/.env" ]]; then cp -a "$backup/$component/project/.env" "$project/.env"; fi
    if [[ -e "$backup/$component/project/.git" ]]; then cp -a "$backup/$component/project/.git" "$project/.git"; fi
    # Staging virtualenvs use staging paths. Install fresh in the final tree.
    tar -cf - --exclude='./.venv' --exclude='./server/.venv' -C "$stage/$component" . |
        tar -xf - -C "$project"
    if [[ "$component" == api ]]; then
        "$uv" sync --locked --no-dev --project "$project"
        health_url=${DEPLOY_API_HEALTH_URL:-http://127.0.0.1:8000/health}
        python="$project/.venv/bin/python"
    else
        "$uv" sync --locked --no-dev --project "$project/server"
        health_url=${DEPLOY_WEB_HEALTH_URL:-http://127.0.0.1:3000/health}
        python="$project/server/.venv/bin/python"
    fi
    sudo install -m 0644 "$stage/deploy/$service.service" "$unit_dir/$service.service"
    sudo systemctl daemon-reload
    sudo systemctl enable "$service"
    sudo systemctl start "$service"
    healthy=false
    for ((attempt=0; attempt<20; attempt++)); do
        if systemctl is-active --quiet "$service" &&
            curl --fail --silent --max-time 2 "$health_url" |
                "$python" -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)=={"status":"ok"} else 1)' 2>/dev/null; then
            healthy=true
            break
        fi
        sleep 1
    done
    if [[ "$healthy" != true ]]; then echo "Health check failed: $service" >&2; false; fi
done
trap - ERR INT TERM HUP
printf 'Deployment OK. Selected services healthy. Backup retained at %s\n' "$backup"
