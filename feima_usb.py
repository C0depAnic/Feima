"""F_K12 hidraw transport for the tested 12-key / two-encoder device.

Protocol details were investigated using the vendor Windows configuration
application and its F_K12.json layout. No vendor executable is bundled.
The current implementation includes two-phase key writes and RGB commands.
See docs/HARDWARE.md and docs/PROVENANCE.md for scope and limitations.
"""
import os
import colorsys
import math
import re
from pathlib import Path
import select
import time

USB_ID = 'HID_ID=0003:00006D83:0000DC84'
VENDOR_COLLECTION = bytes.fromhex('06 00 ff 09 01 a1 01 85 02')
ACK = bytes.fromhex('02 82 00 01 01')
RGB_EFFECTS = ('Solid color', 'Breathing', 'Keypress lighting',
               'Color cycle', 'Custom effect', 'Music', 'Off')
RGB_BRIGHTNESS_EFFECTS = frozenset(range(5))
RGB_COLOR_EFFECTS = frozenset((0, 1, 2, 4))


def color_to_hsv(color):
    if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError('Enter a color as #RRGGBB, for example #00CC66.')
    rgb = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
    return tuple(int(v*255) for v in colorsys.rgb_to_hsv(*rgb))


def rgb_settings_packet(effect, block):
    if type(effect) is not int or effect not in RGB_BRIGHTNESS_EFFECTS:
        raise ValueError('This mode does not support color and brightness settings.')
    if not isinstance(block, bytes) or len(block) != 10 or block[0] > 4:
        raise ValueError('Invalid RGB block. Nothing was sent.')
    # Original FeiMa RVA 0x19120: 83, effect, length 10, then the
    # entire block in ONE packet. Key-entry writes use a different protocol.
    return (bytes((2, 0x83, effect, 10)) + block).ljust(32, b'\x00')


def change_rgb_block(effect, original, brightness, color=None):
    if type(brightness) is not int or not 1 <= brightness <= 5:
        raise ValueError('Brightness must be an integer from 1 to 5.')
    rgb_settings_packet(effect, original)
    result = bytearray(original)
    # Brightness setter at RVA 0x13da0 stores slider value minus one.
    result[0] = brightness - 1
    if color is not None:
        if effect not in RGB_COLOR_EFFECTS:
            raise ValueError('The selected effect does not support a single fixed color.')
        hsv = color_to_hsv(color)
        # Color setter RVA 0x15d00: fixed-color flag 2; three 16-bit
        # components at offsets 4, 6, 8. RVA 0x19120 sends these big-endian.
        result[3] = 2
        for offset, component in zip((4, 6, 8), hsv):
            result[offset:offset+2] = component.to_bytes(2, 'big')
    return bytes(result)


def decode_rgb_block(block):
    if len(block) != 10 or block[0] > 4:
        raise ValueError('Unknown RGB response format.')
    components = [int.from_bytes(block[i:i+2], 'big') for i in (4, 6, 8)]
    if any(c > 255 for c in components):
        raise ValueError('RGB response contains unexpected HSV values.')
    rgb = colorsys.hsv_to_rgb(*(v/255 for v in components))
    return {'brightness': block[0]+1,
            'color': '#' + ''.join(f'{round(v*255):02X}' for v in rgb),
            'fixed_color': bool(block[3] & 2)}


def rgb_packet(effect=None):
    """Original FeiMa read at RVA 0xd8b0; select at 0x19120 (index FF).

    FF means global selected effect; no effect-parameter block or key map is
    written. Effect names and indices come from original F_K12.json.
    The RGB operation itself still needs hardware verification.
    """
    if effect is None:
        return bytes.fromhex('02 03 ff 00').ljust(32, b'\x00')
    if type(effect) is not int or not 0 <= effect < len(RGB_EFFECTS):
        raise ValueError('Unsupported RGB effect.')
    return bytes((2, 0x83, 0xFF, 1, effect)).ljust(32, b'\x00')
# Clockwise rotation of the original 3 x 4 layout: encoders at the bottom.
KEY_LAYOUT = ((8, 4, 0), (9, 5, 1), (10, 6, 2), (11, 7, 3))
ENCODERS = {'Left encoder': (20, 18, 19),
            'Right encoder': (17, 15, 16)}  # CCW, click, CW
ALLOWED_SLOTS = frozenset(sum((list(row) for row in KEY_LAYOUT), [])
                          + [s for values in ENCODERS.values() for s in values])
KEYS = {chr(65+i): 4+i for i in range(26)}
KEYS.update({str(i): 29+i for i in range(1, 10)})
KEYS['0'] = 39
KEYS.update({f'F{i}': 57+i for i in range(1, 13)})
KEYS.update({'Enter': 40, 'Esc': 41, 'Backspace': 42, 'Tab': 43,
             'Space': 44, 'Minus': 45, 'Equal': 46, 'Left bracket': 47,
             'Right bracket': 48, 'Backslash': 49, 'Semicolon': 51,
             'Apostrophe': 52, 'Grave': 53, 'Comma': 54, 'Period': 55,
             'Slash': 56, 'Caps Lock': 57, 'Print Screen': 70,
             'Scroll Lock': 71, 'Pause': 72, 'Insert': 73, 'Home': 74,
             'Page Up': 75, 'Delete': 76, 'End': 77, 'Page Down': 78,
             'Right': 79, 'Left': 80, 'Down': 81, 'Up': 82,
             'Num Lock': 83, 'Num /': 84, 'Num *': 85, 'Num -': 86,
             'Num +': 87, 'Num Enter': 88,
             **{f'Num {i}': 88+i for i in range(1, 10)},
             'Num 0': 98, 'Num .': 99, 'Menu': 101})
MEDIA = {'Zvuk +': 0xE9, 'Zvuk −': 0xEA, 'Mute': 0xE2,
         'Play / Pause': 0xCD, 'Sledeća numera': 0xB5,
         'Prethodna numera': 0xB6, 'Stop': 0xB7}
# Keep legacy serialized media identifiers for profile compatibility.
# Only the visible labels are translated.
MEDIA_LABELS = {'Zvuk +': 'Volume up', 'Zvuk −': 'Volume down',
                'Sledeća numera': 'Next track', 'Prethodna numera': 'Previous track'}
MEDIA_CHOICES = {MEDIA_LABELS.get(key, key): key for key in MEDIA}


def validate_entry(entry):
    if not isinstance(entry, dict):
        raise ValueError('Invalid assignment record.')
    if entry.get('kind') == 'key':
        if entry.get('key') not in KEYS:
            raise ValueError('Unsupported key.')
        mods = entry.get('mods', 0)
        if type(mods) is not int or not 0 <= mods <= 15:
            raise ValueError('Invalid modifiers.')
        return {'kind': 'key', 'key': entry['key'], 'mods': mods}
    if entry.get('kind') == 'media' and entry.get('key') in MEDIA:
        return {'kind': 'media', 'key': entry['key'], 'mods': 0}
    raise ValueError('Unsupported command.')


def encode_entry(entry):
    entry = validate_entry(entry)
    if entry['kind'] == 'key':
        return bytes((2, entry['mods'], KEYS[entry['key']]))
    code = MEDIA[entry['key']]
    return bytes((3, code & 255, code >> 8))


def write_packets(slot, entry):
    if type(slot) is not int or slot not in ALLOWED_SLOTS:
        raise ValueError('Unsupported slot.')
    address = slot * 3
    header = bytes((2, 0x82, 0, 4, address >> 8, address & 255, 0, 3))
    data = bytes((2,)) + encode_entry(entry)
    return header.ljust(32, b'\x00'), data.ljust(32, b'\x00')


def label(entry):
    if not entry:
        return 'Unassigned'
    entry = validate_entry(entry)
    if entry['kind'] == 'media':
        return MEDIA_LABELS.get(entry['key'], entry['key'])
    mods = [name for bit, name in ((1, 'Ctrl'), (2, 'Shift'),
                                  (4, 'Alt'), (8, 'Meta')) if entry['mods'] & bit]
    return '+'.join(mods + [entry['key']])


def find_device():
    matches = []
    for p in sorted(Path('/sys/class/hidraw').glob('hidraw*')):
        try:
            if USB_ID not in (p/'device/uevent').read_text():
                continue
            if VENDOR_COLLECTION in (p/'device/report_descriptor').read_bytes():
                matches.append('/dev/' + p.name)
        except FileNotFoundError:
            continue
    if len(matches) != 1:
        raise RuntimeError(f'Matching devices found: {len(matches)}. '
                           'Connect one F_K12 macropad.')
    return matches[0]


class Device:
    def __init__(self, log=lambda message: None, ack_pause=1.0):
        if not isinstance(ack_pause, (int, float)) or not math.isfinite(ack_pause) or not 0.1 <= ack_pause <= 2:
            raise ValueError('Post-ack delay must be between 0.1 and 2 seconds.')
        self.fd = None
        self.log = log
        self.ack_pause = ack_pause

    def __enter__(self):
        self.path = find_device()
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        try:
            self.drain()
            self.log('USB: ' + self.path)
            self.exchange(bytes.fromhex('02 00 00 02 12 34').ljust(32, b'\x00'),
                          lambda b: len(b) >= 13 and b[:4] == bytes.fromhex('02 00 00 09')
                          and b[8:13] == b'F_K12')
            self.log('Model F_K12 confirmed.')
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def drain(self):
        for _ in range(128):
            try:
                if not os.read(self.fd, 256):
                    raise RuntimeError('USB connection is closed.')
            except BlockingIOError:
                return
        raise RuntimeError('Too much input data. Release all keys and try again.')

    def exchange(self, packet, accept):
        if len(packet) != 32:
            raise ValueError('A packet must contain 32 bytes.')
        self.log('TX ' + packet.hex(' '))
        if os.write(self.fd, packet) != 32:
            raise RuntimeError('Incomplete USB write. Transfer stopped.')
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.fd], [], [], max(0, deadline-time.monotonic()))
            if not ready:
                break
            try:
                data = os.read(self.fd, 256)
            except BlockingIOError:
                continue
            if not data:
                raise RuntimeError('USB device disconnected.')
            if data[0] != 2:
                continue
            self.log('RX ' + data.hex(' '))
            if accept(data):
                # Default retains the one-second spacing verified on hardware.
                # Shorter intervals are an explicit CLI experiment, never the GUI default.
                # Drain only duplicate/unsolicited input, never send an extra command.
                until = time.monotonic() + self.ack_pause
                while time.monotonic() < until:
                    ready, _, _ = select.select([self.fd], [], [], max(0, until-time.monotonic()))
                    if not ready:
                        break
                    try:
                        extra = os.read(self.fd, 256)
                    except BlockingIOError:
                        continue
                    if extra and extra[0] == 2:
                        self.log('RX extra ' + extra.hex(' '))
                return data
        raise RuntimeError('Expected USB acknowledgement missing. Transfer stopped; '
                           'the last assignment may be partially written.')

    def write(self, slot, entry):
        header, data = write_packets(slot, entry)
        self.log(f'Slot {slot}: {label(entry)}')
        self.drain()
        self.exchange(header, lambda b: b[:5] == ACK)
        self.exchange(data, lambda b: b[:5] == ACK)
        self.log(f'Slot {slot}: both acknowledgements received.')

    def read_rgb(self):
        self.drain()
        response = self.exchange(rgb_packet(),
                                 lambda b: len(b) >= 5 and b[:4] == bytes.fromhex('02 03 ff 01')
                                 and b[4] < len(RGB_EFFECTS))
        self.log('RGB effect read: ' + RGB_EFFECTS[response[4]])
        return response[4]

    def set_rgb(self, effect):
        packet = rgb_packet(effect)
        self.drain()
        self.log('RGB effect requested: ' + RGB_EFFECTS[effect])
        self.exchange(packet, lambda b: b[:5] == bytes.fromhex('02 83 ff 01 01'))
        self.log('Expected RGB acknowledgement received; check the device lights.')

    def read_rgb_settings(self, effect):
        if type(effect) is not int or effect not in RGB_BRIGHTNESS_EFFECTS:
            raise ValueError('Settings for this RGB mode are not supported.')
        self.drain()
        packet = bytes((2, 3, effect, 0)).ljust(32, b'\x00')
        response = self.exchange(packet, lambda b: len(b) >= 14
                                 and b[:4] == bytes((2, 3, effect, 10)))
        block = response[4:14]
        decode_rgb_block(block)
        return block

    def configure_rgb(self, effect, brightness, color=None):
        # Validate user input before contacting hardware.
        change_rgb_block(effect, bytes(10), brightness, color)
        original = self.read_rgb_settings(effect)
        self.log('RGB block before change: ' + original.hex(' '))
        changed = change_rgb_block(effect, original, brightness, color)
        self.drain()
        self.exchange(rgb_settings_packet(effect, changed),
                      lambda b: b[:5] == bytes((2, 0x83, effect, 1, 1)))
        verified = self.read_rgb_settings(effect)
        if verified != changed:
            raise RuntimeError('RGB command acknowledged, but readback differs. '
                               'Do not repeat the write; share the communication log.')
        self.set_rgb(effect)
        self.log('RGB parameters verified by readback. Check color and brightness.')
        return decode_rgb_block(verified)
