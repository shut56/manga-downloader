"""Conservative recovery of legacy Selenium trees, only after startup failure."""
import ctypes as ct
import json
import os
import subprocess
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from manga_downloader.browser import windows_jobs as win
from manga_downloader.exceptions import BrowserUnavailable


# Never put command lines into logs, temporary files or error messages.
_INVENTORY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
$rows = @(Get-CimInstance Win32_Process -Filter "SessionId=$session AND (Name='chrome.exe' OR Name='chromedriver.exe')" |
    ForEach-Object {
        if ($_.ExecutablePath -and $_.CommandLine -and $_.CreationDate -and
            (Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid).Sid -eq $sid) {
            [PSCustomObject]@{
                pid = $_.ProcessId
                parent = $_.ParentProcessId
                created = $_.CreationDate.ToUniversalTime().ToFileTimeUtc()
                image = $_.ExecutablePath
                command = $_.CommandLine
            }
        }
    })
ConvertTo-Json -Compress -InputObject $rows
"""


@dataclass(frozen=True)
class Process:
    pid: int
    parent: int
    created: int
    image: str
    args: tuple = field(repr=False)


def _arguments(command):
    parse = ct.WinDLL("shell32", use_last_error=True).CommandLineToArgvW
    parse.argtypes = [ct.c_wchar_p, ct.POINTER(ct.c_int)]
    parse.restype = ct.POINTER(ct.c_wchar_p)
    count = ct.c_int()
    argv = win.check(parse(command, ct.byref(count)), "CommandLineToArgvW")
    try:
        return tuple(argv[1:count.value])
    finally:
        win.kernel.LocalFree(argv)


def inventory():
    shell = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell",
                         "v1.0", "powershell.exe")
    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", _INVENTORY],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
                            creationflags=win.CREATE_NO_WINDOW)
    if result.returncode:
        raise BrowserUnavailable("Не удалось проверить владельцев процессов Chrome.")
    return [Process(row["pid"], row["parent"], row["created"], win.canonical(row["image"]),
                    _arguments(row["command"])) for row in json.loads(result.stdout)]


def _profile_matches(args, profile):
    paths = [arg.split("=", 1)[1] for arg in args if arg.startswith("--user-data-dir=")]
    if len(paths) != 1 or "--user-data-dir" in args or not Path(paths[0]).is_absolute():
        return False
    try:
        return win.canonical(paths[0]) == profile
    except (OSError, ValueError):
        return False


def _parent_gone(pid):
    if pid <= 0:
        return False
    handle = win.kernel.OpenProcess(win.SYNCHRONIZE, False, pid)
    if handle:
        win.close(handle)
        return False
    # ERROR_INVALID_PARAMETER: PID no longer exists. Access denied is NOT proof.
    return ct.get_last_error() == 87


def confirmed_tree(processes, profile, browser, driver):
    """Require the dedicated profile, legacy launch flags and intact driver ancestry."""
    roots = [p for p in processes if not any(a.startswith("--type=") for a in p.args)
             and _profile_matches(p.args, profile)]
    if len(roots) != 1 or roots[0].image != browser:
        return []
    root = roots[0]
    flags = {"--enable-automation", "--profile-directory=Default", "--disable-gpu",
             "--disable-dev-shm-usage", "--no-sandbox", "--remote-debugging-port=0"}
    if not flags.issubset(root.args):
        return []
    parent = next((p for p in processes if p.pid == root.parent), None)
    if (not parent or parent.image != driver or parent.created >= root.created
            or len(parent.args) != 2 or "--enable-chrome-logs" not in parent.args
            or not any(a.startswith("--port=") and a[7:].isdigit() for a in parent.args)
            or not _parent_gone(parent.parent)):
        return []

    children = {}
    for process in processes:
        children.setdefault(process.parent, []).append(process)
    if children[parent.pid] != [root]:
        return []
    tree = [parent, root]
    pending = [root]
    while pending:
        ancestor = pending.pop()
        for child in children.get(ancestor.pid, []):
            if (child.image != browser or child.created <= ancestor.created
                    or not any(arg.startswith("--type=") for arg in child.args)):
                return []
            if any(arg.startswith("--user-data-dir") for arg in child.args):
                if not _profile_matches(child.args, profile):
                    return []
            tree.append(child)
            pending.append(child)
    return tree


def _verify(handle, process):
    creation = ct.c_uint64()
    unused = ct.c_uint64()
    win.check(win.kernel.GetProcessTimes(handle, ct.byref(creation), ct.byref(unused),
                                         ct.byref(unused), ct.byref(unused)), "GetProcessTimes")
    name = ct.create_unicode_buffer(32768)
    length = ct.c_uint32(len(name))
    win.check(win.kernel.QueryFullProcessImageNameW(handle, 0, name, ct.byref(length)),
              "QueryFullProcessImageNameW")
    # CIM timestamps have microsecond resolution, FILETIME uses 100 ns units.
    if creation.value // 10 != process.created // 10 or win.canonical(name.value) != process.image:
        raise BrowserUnavailable("Изменился идентификатор процесса Chrome. Очистка отменена.")


def _wait(handle, deadline):
    millis = max(0, int((deadline - time.monotonic()) * 1000))
    if win.kernel.WaitForSingleObject(handle, millis) != 0:
        raise BrowserUnavailable("Не удалось дождаться завершения процессов Chrome.")


def _terminate(tree):
    with ExitStack() as stack:
        targets = []
        for process in tree:
            rights = win.PROCESS_QUERY_LIMITED_INFORMATION | win.PROCESS_TERMINATE | win.SYNCHRONIZE
            handle = win.check(win.kernel.OpenProcess(rights, False, process.pid), "OpenProcess")
            stack.callback(win.close, handle)
            _verify(handle, process)
            targets.append((process, handle))

        if not _parent_gone(tree[0].parent):
            return 0
        count = 0
        # Wait even if a later termination fails. Keep every process handle pinned.
        with ExitStack() as waits:
            deadline = time.monotonic() + win.TIMEOUT
            for process, handle in targets:
                state = win.kernel.WaitForSingleObject(handle, 0)
                if state == 0:
                    continue
                win.check(state == win.WAIT_TIMEOUT, "WaitForSingleObject")
                _verify(handle, process)
                if win.kernel.TerminateProcess(handle, 1):
                    waits.callback(_wait, handle, deadline)
                    count += 1
                else:
                    win.check(win.kernel.WaitForSingleObject(handle, 0) == 0, "TerminateProcess")
        return count


def recover(profile, browser_path, driver_path):
    if not browser_path or not driver_path or os.path.basename(profile) != "chrome_profile":
        return 0
    browser = win.canonical(browser_path)
    driver = win.canonical(driver_path)
    if os.path.basename(browser) != "chrome.exe" or os.path.basename(driver) != "chromedriver.exe":
        return 0
    tree = confirmed_tree(inventory(), profile, browser, driver)
    return _terminate(tree) if tree else 0
