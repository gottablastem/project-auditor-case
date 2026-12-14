#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Use Python 3.12 or later and follow the setup steps in the repository README.md."
    exit 1
fi
exec .venv/bin/python app.py
