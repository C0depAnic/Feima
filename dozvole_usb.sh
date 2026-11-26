#!/usr/bin/env bash
# Feima: dozvole samo za konfiguracioni HID interfejs.
script_path=$(readlink -f -- "${BASH_SOURCE[0]}") || exit 1

if [[ ! -t 0 || ! -t 1 ]]; then
    if command -v konsole >/dev/null 2>&1; then
        if [[ ${1:-} == --automatski ]]; then
            exec konsole --separate --nofork -e bash "$script_path" --automatski
        fi
        exec konsole --separate -e bash "$script_path" --novi-terminal
    fi
    if command -v kdialog >/dev/null 2>&1; then
        kdialog --error 'Konsole nije pronađen. Pokreni ovu skriptu iz terminala.'
    fi
    exit 1
fi

if [[ ${1:-} == --novi-terminal ]]; then
    zadrzi_prozor() {
        rezultat=$?
        trap - EXIT
        printf '\nPritisni Enter da zatvoriš prozor... '
        read -r _
        exit "$rezultat"
    }
    trap zadrzi_prozor EXIT
fi

cd -- "$(dirname -- "$script_path")" || exit 1
printf 'Feima — USB dozvole\n\n'
if [[ ! -f feima_usb.py ]]; then
    printf 'Greška: feima_usb.py mora biti u istom folderu kao ova skripta.\n' >&2
    exit 1
fi
device_path=$(python3 -c 'from feima_usb import find_device; print(find_device())') || exit 1
sudo setfacl -m "u:$(id -un):rw" "$device_path" || exit 1
if [[ -r "$device_path" && -w "$device_path" ]]; then
    printf '%s — pristup OK; dozvola važi do isključivanja uređaja.\n' "$device_path"
else
    printf 'Pristup nije omogućen.\n' >&2
    exit 1
fi
