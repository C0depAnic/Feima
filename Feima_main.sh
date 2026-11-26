#!/usr/bin/env bash
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)" || exit 1
exec python3 "$script_dir/Feima_main.py" "$@"
