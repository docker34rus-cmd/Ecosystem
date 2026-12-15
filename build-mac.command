#!/bin/sh
cd "$(dirname "$0")" || exit 1
python3 -m pip install pyinstaller && python3 build.py
