#!/usr/bin/env bash
# Run as the service user, after an administrator installs bubblewrap and libseccomp2.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
runtime=${CODEX_DEVBOX_PYTHON_RUNTIME:-$HOME/.local/share/codex-devbox-api/python-runtime}
command -v bwrap >/dev/null
requirements=$(mktemp)
trap 'rm -f "$requirements"' EXIT
uv export --locked --only-group python-runtime --no-emit-project --format requirements-txt > "$requirements"
if [[ ! -f "$runtime/pyvenv.cfg" ]]; then
    uv venv --python /usr/bin/python3 "$runtime"
fi
uv pip sync --python "$runtime/bin/python" --require-hashes "$requirements"
.venv/bin/python -m api.python_check --runtime "$runtime"
printf 'Runtime ready. Python is not enabled automatically.\n'
