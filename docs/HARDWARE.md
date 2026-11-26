# Hardware scope and protocol notes

## Identification

- USB HID vendor/product: `6D83:DC84`.
- Sysfs identifier expected by the discovery code:
  `HID_ID=0003:00006D83:0000DC84`.
- Vendor report-collection prefix: `06 00 ff 09 01 a1 01 85 02`.
- Handshake response includes `F_K12`.
- Only one matching configuration interface is accepted.

The unit was marketed as SDINNOVATION SIDE-KEYBOARD. Similar-looking devices
can have different firmware or protocols. The helper discovers the interface;
no `/dev/hidraw4` or `/dev/hidraw5` number is hard-coded.

## Layout

With the two encoders at the bottom, key slot IDs are:

| Visual row | Left | Middle | Right |
| --- | --- | --- | --- |
| 1 | 8 | 4 | 0 |
| 2 | 9 | 5 | 1 |
| 3 | 10 | 6 | 2 |
| 4 | 11 | 7 | 3 |

| Encoder | Counterclockwise | Push | Clockwise |
| --- | --- | --- | --- |
| Left | 20 | 18 | 19 |
| Right | 17 | 15 | 16 |

Modifier bitmask: Ctrl=1, Shift=2, Alt=4, Meta=8. Combinations add the bits.
Keyboard codes and media codes are separate entry kinds. A profile is a set
of assignments, not a hardware layer, and switching profiles rewrites those
assignments. Macro sequences and hardware-layer editing are not implemented.

## Writes and state

Key assignments use two 32-byte reports per slot with acknowledgement checks.
RGB commands use their own report format. Discovery, handshake and packet
validation are kept in `feima_usb.py`.

Only slots explicitly present in a profile are written. Other assignments
remain in the device. CLI `--keep-menu-key` excludes slot 15; menu profile
application adds this option automatically. The setup-menu-key operation
intentionally writes slot 15.

Feima records acknowledged writes locally. It does not read back the entire
hardware key map. RGB parameter blocks can be queried, but protocol readback
is not proof of the perceived color/brightness of the physical LEDs.

The maintainer reports working key/modifier assignments, encoder actions,
profile switching, and RGB selection on the tested unit. Firmware RGB
limitations remain: “Music” was not audio-reactive in the observed setup,
and some custom-color/brightness controls had little or no visible effect.
The GUI omits Music. No audio-reactive lighting is supplied.

The editor and standard CLI use a 1-second post-ack pause. The menu uses
0.1 seconds, which the maintainer has used successfully for fast switching;
it is not verified across other hardware revisions.

Interrupted transfers are not transactional hardware writes. A partially
applied profile can remain on the device; no rollback is implemented.
