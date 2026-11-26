"""Offline regression checks: no GUI windows or real HID access."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import Feima_main as main
import Feima_meni as menu
import feima_usb as usb

ENTRY = {'kind': 'key', 'key': 'A', 'mods': 1}


class FeimaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config_patch = patch.object(main, 'CONFIG', Path(self.tmp.name))
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def test_bundled_profiles_validate(self):
        for name in ('numericka.json', 'alternativna.json'):
            with self.subTest(name=name):
                _, entries, rgb = main.load_profile_document(ROOT / name)
                self.assertEqual(set(entries), usb.ALLOWED_SLOTS)
                self.assertEqual(entries[main.MENU_SLOT], main.MENU_ENTRY)
                self.assertIsNotNone(rgb)

    def test_rejects_unknown_and_duplicate_slots(self):
        invalid = main.profile_payload({0: ENTRY})
        invalid['entries']['99'] = ENTRY
        with self.assertRaises(ValueError):
            main.parse_profile(invalid)
        invalid['entries'] = {'0': ENTRY, '00': ENTRY}
        with self.assertRaises(ValueError):
            main.parse_profile(invalid)

    def test_rejects_invalid_modifiers_and_rgb(self):
        for mods in (-1, 16, True, '1'):
            with self.subTest(mods=mods), self.assertRaises(ValueError):
                usb.validate_entry(dict(ENTRY, mods=mods))
        with self.assertRaises(ValueError):
            main.validate_rgb({'effect': 0, 'brightness': 6})
        with self.assertRaises(ValueError):
            main.validate_rgb({'effect': 0, 'color': 'green'})

    def test_duplicate_json_keys_rejected(self):
        path = Path(self.tmp.name) / 'bad.json'
        path.write_text('{"format":"cyber-feima","format":"cyber-feima"}')
        with self.assertRaises(ValueError):
            main.load_profile_document(path)

    def test_atomic_save_round_trip(self):
        path = Path(self.tmp.name) / 'nested' / 'profile.json'
        data = main.profile_payload({0: ENTRY})
        main.save_json(path, data)
        self.assertEqual(main.load_profile_document(path)[1], {0: ENTRY})
        self.assertFalse(path.with_name(path.name + '.tmp').exists())

    def test_dry_run_never_opens_usb_or_gui(self):
        with patch.object(main, 'Device', side_effect=AssertionError('USB touched')) as device, \
                patch.object(main, 'App', side_effect=AssertionError('GUI opened')) as app, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            result = main.main([str(ROOT / 'numericka.json'), '--dry-run', '--keep-menu-key'])
        self.assertEqual(result, 0)
        device.assert_not_called()
        app.assert_not_called()
        self.assertNotIn('  15:', output.getvalue())
        self.assertFalse((Path(self.tmp.name) / 'logs').exists())

    def test_invalid_profile_never_opens_usb(self):
        path = Path(self.tmp.name) / 'invalid.json'
        path.write_text('{"format":"not-feima"}')
        with patch.object(main, 'Device') as device, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main([str(path)]), 2)
        device.assert_not_called()

    def test_menu_profiles_are_independent_of_working_directory(self):
        command = menu.profile_command('numericka.json')
        self.assertEqual(Path(command[1]), ROOT / 'Feima_main.py')
        self.assertEqual(Path(command[2]), ROOT / 'numericka.json')
        self.assertIn('--keep-menu-key', command)
        self.assertEqual(command[command.index('--ack-pause') + 1], '0.1')

    def test_local_profiles_stored_relative(self):
        self.assertEqual(menu.stored_profile_path(ROOT / 'numericka.json'), 'numericka.json')

    def test_external_profiles_stay_absolute(self):
        external = Path(self.tmp.name) / 'outside.json'
        self.assertEqual(menu.stored_profile_path(external), str(external.resolve()))

    def test_main_shortcut_resolves_current_installation(self):
        self.assertEqual(menu.program_command(['python3', 'Feima_main.py']),
                         [sys.executable, str(ROOT / 'Feima_main.py')])
        external = ['python3', '/somewhere/another_tool.py', '--flag']
        self.assertEqual(menu.program_command(external), external)

    def test_default_menu_has_only_portable_entries(self):
        actions = menu.parse_menu({'format': 'cyber-feima-menu', 'version': 1,
                                   'actions': menu.default_menu()})
        self.assertEqual(len(actions), 3)
        for action in actions:
            if action['kind'] == 'profile':
                self.assertFalse(Path(action['path']).is_absolute())
                menu.profile_command(action['path'])
            else:
                self.assertEqual(action['argv'], ['python3', 'Feima_main.py'])

    def test_old_absolute_entries_are_preserved(self):
        actions = [{'kind': 'profile', 'name': 'Old', 'path': '/old/location/profile.json'},
                   {'kind': 'program', 'name': 'Custom', 'argv': ['tool', '/old/location']}]
        self.assertEqual(menu.parse_menu({'format': 'cyber-feima-menu', 'version': 1,
                                         'actions': actions}), actions)

    def test_menu_rejects_nul_in_profile_path(self):
        with self.assertRaises(ValueError):
            menu.parse_menu({'format': 'cyber-feima-menu', 'version': 1,
                             'actions': [{'kind': 'profile', 'name': 'Bad', 'path': 'x\x00y'}]})

    def test_failed_transfer_does_not_claim_unacknowledged_slot(self):
        old_entries = {0: ENTRY, 1: {'kind': 'key', 'key': 'B', 'mods': 0}}
        old = main.profile_payload(old_entries)
        old.update(revision='previous', in_progress=False, source='old.json')
        main.save_json(Path(self.tmp.name) / 'poslednji_upis.json', old)
        device = Mock()
        device.write.side_effect = [None, RuntimeError('simulated missing ACK')]
        jobs = [(0, {'kind': 'key', 'key': 'C', 'mods': 0}),
                (1, {'kind': 'key', 'key': 'D', 'mods': 0})]
        confirmed = []
        with self.assertRaises(RuntimeError):
            main.transfer_entries(device, jobs, 'example.json', lambda *a: confirmed.append(a))
        state, entries = main.read_write_state()
        self.assertTrue(state['failed'])
        self.assertFalse(state['in_progress'])
        self.assertEqual(entries, {0: jobs[0][1]})
        self.assertEqual(len(confirmed), 1)
        device.configure_rgb.assert_not_called()

    def test_launcher_works_from_directory_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix='feima install ') as location:
            import shutil
            location = Path(location)
            for name in ('Feima_main.sh', 'Feima_main.py', 'feima_usb.py', 'numericka.json'):
                shutil.copyfile(ROOT / name, location / name)
            env = dict(os.environ, XDG_CONFIG_HOME=str(location / 'isolated config'),
                       PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run(['bash', str(location / 'Feima_main.sh'), 'numericka.json',
                                     '--dry-run'], cwd=self.tmp.name, env=env,
                                    text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((location / 'isolated config').exists())


if __name__ == '__main__':
    unittest.main()
