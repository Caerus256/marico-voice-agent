#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
download=0
case "${1:-}" in
  '') ;;
  --download) download=1 ;;
  *) printf 'Usage: %s [--download]\n' "$0" >&2; exit 2 ;;
esac
runtime="$project_dir/.venv_indicf5/bin/python"
if [[ -x "$runtime" ]] && "$runtime" -c 'import torch, torchaudio, transformers, f5_tts, soundfile' >/dev/null 2>&1; then
  printf 'Keeping the existing working IndicF5 environment.\n'
else
  if ! command -v python3.12 >/dev/null 2>&1; then
    printf 'Python 3.12 is required. Install it, then rerun this script.\n' >&2
    exit 1
  fi
  python3.12 -m venv "$project_dir/.venv_indicf5"
  "$runtime" -m pip install --upgrade pip
  "$runtime" -m pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
  "$runtime" -m pip install -r "$project_dir/requirements-indicf5.txt"
fi
# Avoid importing optional training/ASR packages in the inference worker.
"$runtime" - "$project_dir" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from scripts.prepare_f5_runtime import prepare_f5_runtime
prepare_f5_runtime()
import torch
print('CUDA ready:', torch.cuda.is_available())
if torch.cuda.is_available(): print('GPU:', torch.cuda.get_device_name(0))
PY
if [[ "$download" == 1 ]]; then
  if [[ ! -x "$project_dir/.venv/bin/python" ]]; then
    printf 'Create the application .venv from README.md before downloading models.\n' >&2
    exit 1
  fi
  cd -- "$project_dir"
  "$project_dir/.venv/bin/python" scripts/download_indicf5.py
else
  printf 'No model was downloaded. Run this script with --download after granting model access.\n'
fi
