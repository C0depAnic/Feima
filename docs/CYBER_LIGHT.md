# cyber_light — monitor brightness

An optional part of the Feima suite, originally named **Cyber Svetlina**.
It shows monitor brightness in the KDE system tray, polls the actual value,
and offers **Brighter**, **Dimmer**, **Read now** and **Start at login**.

The application uses `ddcutil` and monitor DDC/CI control. The monitor must
support DDC/CI, and that option must be enabled in its on-screen settings.
This controls monitor brightness, independently of the macropad's RGB LEDs.

## Install and check access

On Kubuntu/Ubuntu:

```bash
sudo apt install python3-pyqt6 ddcutil
ddcutil detect
ddcutil --display 1 getvcp 10 --terse
```

The read commands must work as your ordinary user. Feima's `dozvole_usb.sh`
grants access to the macropad, not the monitor. For monitor permission errors,
see the [ddcutil I2C permissions guide](https://www.ddcutil.com/i2c_permissions/).

From the Feima directory:

```bash
bash cyber_light.sh
```

To select another monitor, poll every three seconds and use a step of five:

```bash
bash cyber_light.sh --display 2 --interval 3 --step 5
```

Defaults: display 1, interval 3 seconds, step 5. Find the display number with
`ddcutil detect`. A step uses the monitor's VCP units; the indicator calculates
percentages from the current value and the monitor's maximum value.

## Connect the Feima encoder

`cyber_light` does not intercept global keyboard or encoder events. In this
setup, Feima sends two key combinations and KDE runs the corresponding commands.

1. In Feima main, assign two unused key combinations to the two encoder
   directions, stage them, write them and save your profile. For example,
   Ctrl+Alt+8 and Ctrl+Alt+9, if available. These are examples; the bundled
   profiles have not been changed.
2. In KDE global shortcut settings, bind those combinations to these commands:

| Function | Command for display 1 |
| --- | --- |
| Brighter | `ddcutil --display 1 setvcp 10 + 5` |
| Dimmer | `ddcutil --display 1 setvcp 10 - 5` |

Spaces around `+` and `-` are required. These commands work without the tray
indicator running; the indicator displays the actual value at its next poll.
The `--step` option affects the tray menu only: change the number in the
shortcut commands to adjust their step. Select the same display in both places.
Rapid shortcut repeats depend on the monitor's DDC/CI communication speed.

## Autostart and moving the project

Enable **Start at login** in the tray menu. The application stores its absolute
Python script path and current arguments in
`~/.config/autostart/cyber-svetlina.desktop`, or under
`$XDG_CONFIG_HOME/autostart` when that variable is set.

After moving the project folder, launch the new copy and enable that option
again to update the stored path. If the old copy is still running, use
**Quit indicator** first. The legacy autostart filename and lock identifier
remain unchanged for compatibility. Do not add a duplicate manual startup entry.

The tray indicator has its own resident process. Feima main and Feima menu
do not need to stay running. One indicator can run per user session; quit
it before changing to another display.

PyQt6/Qt and ddcutil have their own licenses; the Feima MIT license does not
relicense those dependencies.

References: [relative changes](https://www.ddcutil.com/command_setvcp/),
[display detection](https://www.ddcutil.com/commands/),
[I2C permissions](https://www.ddcutil.com/i2c_permissions/).
