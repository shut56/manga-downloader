import ctypes
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from ctypes import wintypes
from io import StringIO
from unittest.mock import Mock, call, patch

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from manga_downloader.platforms import console_mode
from manga_downloader import main
from manga_downloader.batch import downloader


class ConsoleModeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.output = stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(redirect_stderr(StringIO()))
        stack.enter_context(patch.object(console_mode, "sys", platform="win32"))
        self.kernel = Mock()
        self.kernel.GetStdHandle.return_value = 123
        self.mode = 0x02F7

        def read(handle, mode):
            ctypes.cast(mode, ctypes.POINTER(wintypes.DWORD))[0] = self.mode
            return True

        def write(handle, mode):
            self.mode = mode
            return True

        self.kernel.GetConsoleMode.side_effect = read
        self.kernel.SetConsoleMode.side_effect = write
        self.load = stack.enter_context(patch.object(ctypes, "WinDLL", create=True,
                                                   return_value=self.kernel))

    def test_preserves_other_flags_and_restores_after_interrupt(self):
        with self.assertRaises(KeyboardInterrupt), console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x02B7)
            raise KeyboardInterrupt
        self.kernel.GetStdHandle.assert_called_once_with(-10)
        self.assertEqual(self.mode, 0x02F7)
        self.assertEqual(self.output.getvalue(), "")

    def test_adds_extended_flags_when_missing(self):
        self.mode = 0x47
        with console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x87)
        self.assertEqual(self.kernel.SetConsoleMode.call_args_list,
                         [call(123, 0x87), call(123, 0xC7), call(123, 0x47)])

    def test_already_disabled(self):
        self.mode = 0x87
        with console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x87)
        self.kernel.SetConsoleMode.assert_not_called()

    def test_invalid_handles(self):
        for handle in (None, 0, wintypes.HANDLE(-1).value):
            self.kernel.GetStdHandle.return_value = handle
            with console_mode.quick_edit_disabled():
                self.assertEqual(self.mode, 0x02F7)
        self.kernel.GetConsoleMode.assert_not_called()
        self.kernel.SetConsoleMode.assert_not_called()

    def test_redirected_input(self):
        self.kernel.GetConsoleMode.side_effect = None
        self.kernel.GetConsoleMode.return_value = False
        with console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x02F7)
        self.kernel.SetConsoleMode.assert_not_called()

    def test_failed_write_does_not_attempt_restore(self):
        self.kernel.SetConsoleMode.side_effect = None
        self.kernel.SetConsoleMode.return_value = False
        with console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x02F7)
        self.kernel.SetConsoleMode.assert_called_once_with(123, 0x02B7)

    def test_api_exceptions_do_not_block_startup_or_exit(self):
        self.load.side_effect = OSError
        with patch.object(main, "run", side_effect=KeyboardInterrupt) as run:
            main.main()
            run.assert_called_once()
        self.load.side_effect = None
        with console_mode.quick_edit_disabled():
            self.kernel.SetConsoleMode.side_effect = OSError

    def test_non_windows(self):
        console_mode.sys.platform = "linux"
        with console_mode.quick_edit_disabled():
            self.assertEqual(self.mode, 0x02F7)
        self.load.assert_not_called()

    def test_interactive_menu_before_download_and_normal_exit(self):
        modes = []
        with (create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()),
              patch.object(main, "clear"),
              patch.object(main, "ask_url", return_value="https://web.usagi.one/b"),
              patch.object(downloader, "MangaDownGroup") as group,
              patch.object(downloader, "select_batch", return_value={"https://web.usagi.one/b": {("1", "2")}}),
              patch.object(main, "ask_continue", return_value=False)):
            group.return_value.manga_name = "Test"
            group.return_value.links = ["/b/1/2"]
            group.return_value.start.side_effect = lambda: modes.append(self.mode)
            pipe.send_text("\x1b[B\r")
            main.main()
        self.assertEqual(group.call_args.args, ("https://web.usagi.one/b", "web.usagi.one", "cbz"))
        group.return_value.start.assert_called_once()
        self.assertEqual(modes, [0x02B7])
        self.assertEqual(self.mode, 0x02F7)
