#!/usr/bin/env bash
set -euo pipefail

mode="${1:-}"
case "$mode" in
  source|bootstrap|wheel) ;;
  *) echo "Usage: bash scripts/check_install.sh {source|bootstrap|wheel}" >&2; exit 2 ;;
esac

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
cd "$repo"

if [[ "$mode" == bootstrap ]]; then
  bash scripts/bootstrap.sh "$work/venv"
else
  "${PYTHON:-python3}" -m venv "$work/venv"
  "$work/venv/bin/python" -m pip install --upgrade pip
  if [[ "$mode" == source ]]; then
    "$work/venv/bin/python" -m pip install -r requirements.txt
  else
    "$work/venv/bin/python" -m pip wheel --no-deps --wheel-dir "$work/dist" .
    "$work/venv/bin/python" -m pip install "$work"/dist/*.whl
  fi
fi

"$work/venv/bin/python" -m pip check
if [[ "$mode" == wheel ]]; then
  # Do not let the checkout or an inherited PYTHONPATH mask missing wheel files.
  cp scripts/smoke_install.py "$work/smoke_install.py"
  cd "$work"
  env -u PYTHONPATH "$work/venv/bin/python" -I smoke_install.py --expect-wheel
else
  PYTHONPATH="$repo" "$work/venv/bin/python" scripts/smoke_install.py
fi
