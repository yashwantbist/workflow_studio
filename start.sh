#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if [ ! -f .venv/bin/python ]; then
  python3 -m venv .venv
fi
if [ ! -e .venv/studio-multimodal-ready ]; then
  .venv/bin/python -m pip install -r requirements.txt
  .venv/bin/python -m playwright install chromium
  touch .venv/studio-multimodal-ready
fi
.venv/bin/python studio.py
