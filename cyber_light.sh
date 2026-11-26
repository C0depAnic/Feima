#!/usr/bin/env bash
set -eu
skripta_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if ! /usr/bin/python3 -c 'from PyQt6.QtWidgets import QApplication' >/dev/null 2>&1; then
    echo 'Nedostaje PyQt6. Instaliraj: sudo apt install python3-pyqt6'
    exit 1
fi
exec /usr/bin/python3 "$skripta_dir/cyber_light.py" "$@"
