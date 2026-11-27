#!/usr/bin/env bash
# Feima: grant access only to the configuration HID interface.
script_path=$(readlink -f -- "${BASH_SOURCE[0]}") || exit 1

if [[ ! -t 0 || ! -t 1 ]]; then
    if command -v konsole >/dev/null 2>&1; then
        if [[ ${1:-} == --automatski ]]; then
            exec konsole --separate --nofork -e bash "$script_path" --automatski
        fi
        exec konsole --separate -e bash "$script_path" --novi-terminal
    fi
    if command -v kdialog >/dev/null 2>&1; then
        kdialog --error 'Konsole was not found. Run this script in a terminal.'
    fi
    exit 1
fi

if [[ ${1:-} == --novi-terminal ]]; then
    zadrzi_prozor() {
        rezultat=$?
        trap - EXIT
        printf '\nPress Enter to close this window... '
        read -r _
        exit "$rezultat"
    }
    trap zadrzi_prozor EXIT
fi

cd -- "$(dirname -- "$script_path")" || exit 1
printf 'Feima — USB permissions\n\n'
if [[ ! -f feima_usb.py ]]; then
    printf 'Error: feima_usb.py must be in the same folder as this script.\n' >&2
    exit 1
fi
device_path=$(python3 -c 'from feima_usb import find_device; print(find_device())') || exit 1
sudo setfacl -m "u:$(id -un):rw" "$device_path" || exit 1
if [[ -r "$device_path" && -w "$device_path" ]]; then
    printf '%s — access OK; permission lasts until the device is disconnected.\n' "$device_path"
else
    printf 'Access was not granted.\n' >&2
    exit 1
fi
