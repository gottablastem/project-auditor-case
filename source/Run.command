#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Install Python 3.14 and run the setup commands in README.md first."
    exit 1
fi
exec .venv/bin/python app.py
