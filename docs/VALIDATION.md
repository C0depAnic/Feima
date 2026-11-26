# Validation of the GitHub preparation

Checked on 26 November 2026 in a Linux workspace, without a graphical display
or connected macropad:

- All 16 offline unit tests passed. They cover profile validation, duplicate
  fields and slots, atomic profile saving, safe dry runs, portable menu paths,
  preservation of existing custom commands, partial-write bookkeeping and
  launching from a directory containing spaces.
- Bash syntax checks passed for all three shell scripts.
- Addition of `cyber_light`: its Python syntax and shell launcher syntax passed
  checks. Both files match the supplied copies byte-for-byte. The tray GUI,
  autostart and DDC/CI monitor access were not exercised in this workspace.
- Both supplied example profiles passed CLI `--dry-run` validation.
- The executable Python syntax trees of `Feima_main.py` and `feima_usb.py`
  match the supplied archive after excluding their module docstrings. The
  USB protocol and the editor's operational code were not changed.
- The two example JSON files and `feima_menu.png` are byte-for-byte identical
  to those in the supplied archive.

The GitHub workflow runs the offline tests and shell checks on future pushes
and pull requests. It has been provided as configuration; it has not yet run
on GitHub.

## Before using the prepared copy as your daily installation

Keep your working copy and profiles as a backup. On the actual Kubuntu/X11
machine, check that the prepared menu opens, wheel/keyboard/click selection
works, the editor opens, and both profile switching and the reserved menu key
work with the device. Confirm the appearance of the optional illustration.

These GUI and physical-device checks could not be performed in this workspace.
Previous successful tests by the maintainer describe the supplied installation,
not a new hardware test of this packaged copy.
