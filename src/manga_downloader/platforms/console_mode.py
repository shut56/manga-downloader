"""Temporary Windows console input settings for the application."""
import ctypes
import sys
from contextlib import contextmanager, suppress


STD_INPUT_HANDLE = -10
ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080


def _disable_quick_edit():
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetConsoleMode.restype = wintypes.BOOL
    kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetConsoleMode.restype = wintypes.BOOL

    handle = kernel.GetStdHandle(STD_INPUT_HANDLE)
    if not handle or handle == wintypes.HANDLE(-1).value:
        return
    mode = wintypes.DWORD()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return
    original = mode.value
    updated = (original | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT_MODE
    if updated != original and kernel.SetConsoleMode(handle, updated):
        return kernel, handle, original


@contextmanager
def quick_edit_disabled():
    saved = None
    if sys.platform == "win32":
        with suppress(OSError, AttributeError, ctypes.ArgumentError):
            saved = _disable_quick_edit()
    try:
        yield
    finally:
        if saved:
            kernel, handle, original = saved
            with suppress(OSError, ctypes.ArgumentError):
                # Windows requires EXTENDED_FLAGS when enabling QuickEdit.
                if original & ENABLE_QUICK_EDIT_MODE and not original & ENABLE_EXTENDED_FLAGS:
                    kernel.SetConsoleMode(handle, original | ENABLE_EXTENDED_FLAGS)
                kernel.SetConsoleMode(handle, original)
