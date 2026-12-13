import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.keys import Keys
from prompt_toolkit.output import DummyOutput

from manga_downloader import main
from manga_downloader.platforms import confirmation


class ConfirmationTests(unittest.TestCase):
    def test_non_windows_and_redirected_input(self):
        for platform in ("linux", "darwin", "win32"):
            with (self.subTest(platform=platform), patch.object(confirmation, "sys") as system,
                  patch.object(confirmation, "get_app_session") as session):
                system.platform = platform
                system.stdin.isatty.return_value = platform != "win32"
                self.assertIsNone(confirmation.confirmation_input())
                session.assert_not_called()

    def test_regular_confirmation_with_pipe(self):
        for text, answer in (("y", True), ("Y", True), ("n", False), ("N", False),
                             ("x\r", True), ("\x03", None)):
            with (self.subTest(text=text), create_pipe_input() as pipe,
                  create_app_session(input=pipe, output=DummyOutput()),
                  redirect_stdout(StringIO()), redirect_stderr(StringIO())):
                pipe.send_text(text)
                self.assertIs(main.ask_continue(), answer)


@unittest.skipUnless(sys.platform == "win32", "Windows console input records")
class WindowsConfirmationTests(unittest.TestCase):
    def keys(self, scan, char, flags=0, vk=0, down=True):
        from ctypes.wintypes import DWORD
        from prompt_toolkit.win32_types import INPUT_RECORD

        records = (INPUT_RECORD * 1)()
        records[0].EventType = 1
        key = records[0].Event.KeyEvent
        key.KeyDown = down
        key.RepeatCount = 1
        key.VirtualScanCode = scan
        key.VirtualKeyCode = vk
        key.ControlKeyState = flags
        key.uChar.UnicodeChar = char
        with patch.object(sys, "stdin") as stdin:
            stdin.isatty.return_value = True
            reader = confirmation.ConfirmationReader()
            return [press.key for press in reader._get_keys(DWORD(1), records)]

    def test_layouts_shift_and_caps_lock(self):
        for layout, yes, no in (("QWERTY", "y", "n"), ("QWERTZ", "z", "n"), ("Cyrillic", "н", "т")):
            for flags in (0, 0x10, 0x80, 0x90):
                with self.subTest(layout=layout, flags=flags):
                    upper = flags in (0x10, 0x80)
                    self.assertEqual(self.keys(0x15, yes.upper() if upper else yes, flags), ["y"])
                    self.assertEqual(self.keys(0x31, no.upper() if upper else no, flags), ["n"])

    def test_other_positions_releases_and_modifiers(self):
        self.assertEqual(self.keys(0x2C, "y"), [])  # QWERTZ Y on the physical Z key.
        self.assertEqual(self.keys(0x2D, "x"), [])
        self.assertEqual(self.keys(0x15, "y", down=False), [])
        self.assertEqual(self.keys(0x31, "n", down=False), [])
        self.assertEqual(self.keys(0x15, "y", 0x02), [])
        self.assertEqual(self.keys(0x31, "n", 0x08), [])

    def test_enter_and_cancel(self):
        self.assertEqual(self.keys(0x1C, "\r", vk=13), [Keys.ControlM])
        self.assertEqual(self.keys(0x2E, "\x03", 0x08), [Keys.ControlC])
        self.assertEqual(self.keys(0x2E, "с", 0x04, ord("C")), [Keys.ControlC])
        self.assertEqual(self.keys(0x10, "\x11", 0x08), [Keys.ControlQ])

    def test_missing_scan_code_preserves_character_input(self):
        for char in "YyNn":
            self.assertEqual(self.keys(0, char), [char])

    def test_unsupported_console(self):
        with (patch.object(confirmation, "sys", platform="win32"),
              patch.object(confirmation, "get_app_session") as session,
              patch.object(confirmation, "windll") as api):
            session.return_value.input = unittest.mock.Mock(spec=confirmation.Win32Input)
            api.kernel32.GetConsoleMode.return_value = 0
            self.assertIsNone(confirmation.confirmation_input())
            api.kernel32.GetConsoleMode.side_effect = OSError
            self.assertIsNone(confirmation.confirmation_input())
