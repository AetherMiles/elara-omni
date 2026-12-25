#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT}"
PY="${ROOT}/.venv/bin/python"
if [[ ! -x "${PY}" ]]; then
  PY="$(command -v python3)"
fi
exec "${PY}" -m elara_omni.server --host "${ELARA_OMNI_HOST:-0.0.0.0}" --port "${ELARA_OMNI_PORT:-8765}" "$@"
