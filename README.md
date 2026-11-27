# Feima

A local Linux configuration tool and profile launcher for a **12-key, two-encoder F_K12 USB macropad**.

Feima grew out of using a vendor-configurable macropad on Kubuntu. It provides a visual editor and a small menu for switching saved layouts without keeping a background service running.

**Unofficial community project.** It is not a universal macropad driver and is not affiliated with the device vendor. The application interface, command-line messages and this guide are in English. [Srpsko uputstvo](README.sr.md).

## Screenshots

These screenshots were taken before the English translation and show the
original Serbian interface. The GitHub edition now uses English labels.
Saved custom menu names and user-selected profile filenames are preserved.

### Feima menu

Quick profile switching and program shortcuts. The screenshot shows the
maintainer's custom menu; **Cyber VU is a custom entry, not included in this repository**.

![Feima menu with profile shortcuts and optional character artwork](docs/images/feima-menu.png)

### Feima main

Configure twelve keys, both encoders and RGB lighting; save reusable profiles.

![Feima main showing key and encoder assignments](docs/images/feima-main.png)

### cyber_light

The tray indicator shows the monitor brightness (80% in this example).

![cyber_light brightness indicator in the KDE system tray](docs/images/cyber-light-tray.png)

## What is included?

| File | Purpose |
| --- | --- |
| `Feima_meni.py` / `Feima_meni.sh` | Everyday launcher: choose a profile to apply it, or start a program |
| `Feima_main.py` / `Feima_main.sh` | Configure key assignments, encoders and RGB; save and load profiles |
| `feima_usb.py` | Linux hidraw discovery, device handshake and protocol implementation |
| `dozvole_usb.sh` | Grant your user temporary access to the matching configuration interface |
| `cyber_light.py` / `cyber_light.sh` | Optional monitor-brightness tray indicator and DDC/CI controls |
| `numericka.json`, `alternativna.json` | Example profiles from the tested setup |
| `feima_menu.png` | Optional menu illustration; replace it with your own PNG or remove it |

A separate key-event viewer is **not included** in this release archive.

## Optional monitor brightness: cyber_light

The Feima suite also includes `cyber_light`, originally named **Cyber Svetlina**.
It shows the monitor's brightness in the system tray and offers brightness
controls and automatic startup. Encoder rotation can change brightness through
KDE shortcuts invoking `ddcutil`. This component uses **PyQt6 and ddcutil**;
they are not needed for the main editor or profile menu.

See [setup, encoder shortcuts and autostart](docs/CYBER_LIGHT.md).

## Hardware and platform

The supplied implementation targets:

- Linux, with `/sys/class/hidraw` and `/dev/hidraw*`.
- A device reporting **VID `6D83`, PID `DC84`**, the expected vendor HID collection and model response **`F_K12`**.
- Twelve keys and two rotary encoders, including their push buttons.
- The visual layout with **encoders at the bottom**.

The maintainer has tested the application on **Kubuntu in an X11 session**. Other devices sharing a product name or USB ID are not automatically compatible. Wayland global shortcuts and other Linux desktops have not been validated here. See [hardware details and limitations](docs/HARDWARE.md).

### Tested physical unit

Twelve keys and two encoders, shown with the encoders at the bottom.
Keycap legends are physical labels, not the current programmed assignments.

<img src="docs/images/macropad-front.jpg" alt="Tested macropad with yellow keycaps and two rotary encoders" width="420">

The rear label names **Shenzhen Hongyeyuan Technology Co., Ltd** and batch
**20240516**. See the [label photograph and identification notes](docs/HARDWARE.md#photographs-of-the-tested-unit).

## Requirements

Python **3.10 or newer**, Tkinter and the system ACL tool. No pip package is required for the USB protocol.

For Ubuntu/Kubuntu/Debian:

```bash
sudo apt install python3 python3-tk acl
```

For smooth menu-image scaling, optionally install Pillow with Tk support:

```bash
sudo apt install python3-pil python3-pil.imagetk
```

Without Pillow the menu uses Tk's simpler image scaling. The automatic permission prompt uses **Konsole** and `sudo`; on another desktop run the permission helper manually in your terminal. The application itself should run as your ordinary user.

## Quick start

Download and extract the project, or clone its repository. Keep the files together. No fixed folder name or installation path is required.

```bash
cd /path/to/Feima
bash dozvole_usb.sh
bash Feima_meni.sh
```

The helper discovers the matching HID configuration interface and runs `setfacl` for your current user. It does not grant permissions to all HID devices. These permissions normally disappear after unplugging/replugging the macropad or rebooting; rerun the helper when needed.

To open the editor directly:

```bash
bash Feima_main.sh
```

The launchers resolve their own directory, so they also work when launched from elsewhere or from a path containing spaces. For direct execution, make the shell launchers executable with `chmod +x *.sh`.

## Daily use: Feima menu

On a fresh configuration, the menu offers the editor and the two example profiles. Existing saved menu entries are preserved.

- **Up/Down** or the mouse wheel changes the selected entry.
- **Enter** or a mouse click activates an entry.
- **Esc** closes the menu when no transfer is running.
- **+ Profile** adds a JSON profile. The file chooser starts in the application folder. Selecting a file here only adds it; activating its menu entry performs the USB write.
- **+ Program** adds a command. Quote paths containing spaces. Commands are split into arguments, not run through a shell; pipes, `&&`, `$HOME` and `~` are not shell-expanded. Use explicit paths where needed.
- **Edit list** reorders, renames or removes entries. To change a stored program command, remove and add that entry again.

The scrollbar is to the right of the illustration and scrolls only the list. List items do not overlap the character.

Profiles inside the application folder are now stored as relative paths in newly added menu entries. External profiles keep absolute paths. The bundled editor shortcut resolves against the current installation. **Previously saved absolute paths and custom commands are not silently rewritten**: after moving an older installation, remove and re-add any entries still pointing to its old folder.

### Open the menu with the macropad

1. In KDE, create a global shortcut **Ctrl+Shift+F12** that launches `bash /absolute/path/to/Feima/Feima_meni.sh` (quote paths containing spaces).
2. In Feima menu, click **Set menu key**.
3. That button writes **Ctrl+Shift+F12** to the **right encoder push button**. It does not open a shortcut settings dialog.
4. Applying profiles through Feima menu preserves this reserved encoder action.

KDE launches the menu; no Feima background daemon is required. The setup button changes the encoder's existing assignment, so keep a profile containing any assignment you want to restore. A direct CLI profile write only preserves this key if `--keep-menu-key` is supplied.

## Configure a layout

In Feima main:

1. Select a key or encoder action.
2. Choose a keyboard combination or media key.
3. Click **Stage assignment** to stage it locally.
4. Write the selected assignment or all staged assignments to the macropad.
5. Save a profile for reuse.

Loading a profile into the editor does not itself write to the device. For a complete loaded profile, stage it with **Stage entire profile**, then write the prepared assignments.

| State | Meaning |
| --- | --- |
| Charcoal | No local assignment |
| Turquoise | Loaded/local assignment not confirmed by the current write record |
| Dark ochre | Prepared change waiting to be written |
| Dark green | Assignment matches an acknowledged write in Feima's local record |
| Turquoise outline | Currently selected key or action |

The editor's state is **not a hardware keymap readback**. Another program or another computer can change the macropad without updating this local record.

RGB controls can select effects and send supported color/brightness parameters. Actual visible behavior varies with firmware. Brightness values being accepted/read back does not guarantee that every effect will show a useful change in intensity. The vendor's “Music” mode is omitted from the GUI; audio-reactive lighting is not implemented. See [limitations](docs/HARDWARE.md).

## Command-line profiles

Check a profile without opening a window or accessing USB:

```bash
python3 Feima_main.py numericka.json --dry-run
```

Open it in the editor without writing:

```bash
python3 Feima_main.py numericka.json --edit
```

Apply it and exit, preserving the menu key:

```bash
python3 Feima_main.py numericka.json --keep-menu-key
```

**A positional JSON argument applies that profile by default.** Use `--edit` or `--dry-run` when you do not want a USB write. Standard CLI writes use a 1-second acknowledgement pause; the tested menu uses the faster `--ack-pause 0.1` setting. See `python3 Feima_main.py --help`.

Do not press the macropad's keys or unplug it while a transfer is running. Interrupted writes can leave a partially changed layout; there is no automatic rollback. Host-side locking prevents concurrent Feima writers, not writes by unrelated vendor tools.

## Configuration and privacy

The English edition preserves legacy filenames, configuration keys and serialized
media-key identifiers so existing profiles remain compatible. Visible media
labels are English. Existing user-created menu names are not translated.

Settings remain at `$XDG_CONFIG_HOME/cyber-feima`, or `~/.config/cyber-feima` by default, for compatibility with existing installations. The name is historical and is not the application title.

- `meni.json`: saved menu entries, including program commands and profile paths.
- `pripremljene_dodele.json`: locally saved editor state.
- `poslednji_upis.json`: acknowledged-write record.
- `logs/`: local USB transfer logs, potentially including paths and configured assignments.

The application has no network service or telemetry. Do not publish your private configuration folder or logs. Only add program commands you intend to run.

## Troubleshooting

- **Cannot open `cyber_feima.py` or a previous folder:** remove and re-add the old saved menu item. This package uses `Feima_main.py`.
- **Permission denied:** rerun `bash dozvole_usb.sh`; the editor can request it through Konsole. Menu/CLI writes require access to have been granted already.
- **Zero or multiple matching devices:** connect one supported macropad. Matching includes the HID descriptor and model handshake, not only the product name.
- **Wrong symbols when using Shift/layouts:** the device sends USB key codes; the desktop's keyboard layout determines the final character.
- **Missing artwork:** optional; the menu still works. Any replacement `feima_menu.png` is fitted proportionally.
- **Old menu settings survive a new copy:** expected; they live in the configuration directory, outside the source folder. Back them up before editing/removing them.

## Development and validation

```bash
python3 -m unittest discover -s tests -v
```

Tests exercise profile validation, portable paths and command construction without opening USB. Real hardware behavior still needs a connected-device test. See [validation notes](docs/VALIDATION.md).

## License and credits

Code, documentation and example JSON profiles are under the **MIT License**; see [LICENSE](LICENSE).

The optional `feima_menu.png` illustration is **excluded from the code license**; see [ASSETS.md](ASSETS.md). The menu works without it. Protocol investigation used the vendor's Windows configuration application and `F_K12.json` layout; no vendor executable is distributed. See [provenance and acknowledgements](docs/PROVENANCE.md).
