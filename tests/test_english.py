"""English display labels must not change legacy profile data or USB bytes."""
import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import Feima_main as main
import feima_usb as usb


class EnglishEditionTests(unittest.TestCase):
    def test_english_media_choices_preserve_legacy_ids_and_usb_codes(self):
        examples = [('Volume up', 'Zvuk +', 0xE9),
                    ('Volume down', 'Zvuk −', 0xEA),
                    ('Next track', 'Sledeća numera', 0xB5),
                    ('Previous track', 'Prethodna numera', 0xB6)]
        for display, legacy, code in examples:
            with self.subTest(display=display):
                editor = SimpleNamespace(kind=Mock(), key=Mock(), modifiers=[])
                editor.kind.get.return_value = 'media'
                editor.key.get.return_value = display
                entry = main.App.edited_entry(editor)
                self.assertEqual(entry['key'], legacy)
                self.assertEqual(usb.label(entry), display)
                self.assertEqual(usb.encode_entry(entry), bytes((3, code, 0)))
                payload = main.profile_payload({0: entry})
                self.assertEqual(payload['entries']['0']['key'], legacy)
                self.assertEqual(main.parse_profile(payload)[0], entry)

    def test_selecting_legacy_media_profile_uses_english_control_label(self):
        editor = SimpleNamespace(busy=False, selected=None, names={0: 'Key 1'},
                                 selection_text=Mock(), kind=Mock(), key=Mock(),
                                 entries={0: {'kind': 'media', 'key': 'Zvuk +', 'mods': 0}},
                                 modifiers=[Mock() for _ in range(4)],
                                 update_kind=Mock(), refresh=Mock())
        main.App.select_slot(editor, 0)
        editor.key.set.assert_called_once_with('Volume up')
        editor.kind.set.assert_called_once_with('media')

    def test_cli_help_and_legacy_profile_dry_run_are_english(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as result:
            main.main(['--help'])
        self.assertEqual(result.exception.code, 0)
        self.assertIn('Apply the profile and exit', output.getvalue())
        self.assertNotIn('Primeni', output.getvalue())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main.main([str(Path(__file__).resolve().parents[1] / 'numericka.json'), '--dry-run'])
        self.assertEqual(result, 0)
        self.assertIn('Volume up', output.getvalue())
        self.assertIn('Profile is valid', output.getvalue())
        self.assertNotIn('Zvuk', output.getvalue())


if __name__ == '__main__':
    unittest.main()
