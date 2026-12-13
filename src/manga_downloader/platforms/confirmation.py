"""Use physical Y/N positions only while a Windows confirmation is active."""
import sys

from prompt_toolkit.application import get_app_session
from prompt_toolkit.key_binding import KeyPress
from prompt_toolkit.keys import Keys


if sys.platform == "win32":
    from ctypes import byref, windll
    from ctypes.wintypes import DWORD

    from prompt_toolkit.input.win32 import ConsoleInputReader, Win32Input, raw_mode
    from prompt_toolkit.win32_types import KEY_EVENT_RECORD

    class ConfirmationReader(ConsoleInputReader):
        # ConsoleInputReader.read uses ReadConsoleInputW and filters key releases.
        def _event_to_key_presses(self, ev: KEY_EVENT_RECORD):
            char = ev.uChar.UnicodeChar
            ctrl = ev.ControlKeyState & (self.LEFT_CTRL_PRESSED | self.RIGHT_CTRL_PRESSED)
            if ev.ControlKeyState & (self.LEFT_ALT_PRESSED | self.RIGHT_ALT_PRESSED):
                return []
            if char == "\x03" or (ctrl and ev.VirtualKeyCode == ord("C")):
                return [KeyPress(Keys.ControlC)]
            if char == "\x11" or (ctrl and ev.VirtualKeyCode == ord("Q")):
                return [KeyPress(Keys.ControlQ)]
            if ctrl:
                return []
            if ev.VirtualKeyCode == 0x0D or char == "\r":
                return [KeyPress(Keys.ControlM)]
            if not ev.VirtualScanCode:
                return super()._event_to_key_presses(ev)
            key = {0x15: "y", 0x31: "n"}.get(ev.VirtualScanCode)
            return [KeyPress(key)] if key else []

    class ConfirmationInput(Win32Input):
        def __init__(self):
            super().__init__()
            self.console_input_reader = ConfirmationReader(recognize_paste=False)

        def raw_mode(self):
            # Keep key records instead of asking Windows for VT escape sequences.
            return raw_mode()


def confirmation_input():
    if sys.platform != "win32" or sys.stdin is None:
        return None
    try:
        if not sys.stdin.isatty():
            return None
        current = get_app_session().input
        if isinstance(current, Win32Input) and windll.kernel32.GetConsoleMode(current.handle, byref(DWORD())):
            return ConfirmationInput()
    except (OSError, ValueError, AttributeError):
        return None
    return None
