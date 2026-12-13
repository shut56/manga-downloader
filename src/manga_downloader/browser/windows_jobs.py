"""Windows 10+ process and profile ownership primitives. No handles are inherited."""
import ctypes as ct
import hashlib
import os
import subprocess
import time
from contextlib import contextmanager
from ctypes import wintypes as w

from manga_downloader.exceptions import BrowserUnavailable

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_NO_WINDOW = 0x08000000
WAIT_ABANDONED = 0x80
WAIT_TIMEOUT = 258
SYNCHRONIZE = 0x100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 1
TIMEOUT = 5


class BasicLimits(ct.Structure):
    _fields_ = [
        ("ProcessTime", ct.c_int64), ("JobTime", ct.c_int64), ("LimitFlags", w.DWORD),
        ("MinWorkingSet", ct.c_size_t), ("MaxWorkingSet", ct.c_size_t),
        ("ActiveProcessLimit", w.DWORD), ("Affinity", ct.c_size_t),
        ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD),
    ]


class ExtendedLimits(ct.Structure):
    _fields_ = [("Basic", BasicLimits), ("IoCounters", ct.c_uint64 * 6),
                ("MemoryLimits", ct.c_size_t * 4)]


class Accounting(ct.Structure):
    _fields_ = [("Times", ct.c_int64 * 4), ("PageFaults", w.DWORD),
                ("Total", w.DWORD), ("Active", w.DWORD), ("Terminated", w.DWORD)]


class StartupInfoEx(ct.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("strings", w.LPWSTR * 3), ("settings", w.DWORD * 8),
        ("showWindow", w.WORD), ("reservedSize", w.WORD), ("reserved", ct.c_void_p),
        ("streams", w.HANDLE * 3), ("attributes", ct.c_void_p),
    ]


class ProcessInfo(ct.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE),
                ("pid", w.DWORD), ("tid", w.DWORD)]


def _kernel():
    dll = ct.WinDLL("kernel32", use_last_error=True)
    ptr = ct.c_void_p

    def bind(name, result, *args):
        fn = getattr(dll, name)
        fn.argtypes = args
        fn.restype = result

    bind("CreateMutexW", w.HANDLE, ptr, w.BOOL, w.LPCWSTR)
    bind("ReleaseMutex", w.BOOL, w.HANDLE)
    bind("CreateJobObjectW", w.HANDLE, ptr, w.LPCWSTR)
    bind("SetInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, ptr, w.DWORD)
    bind("QueryInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, ptr, w.DWORD, ptr)
    bind("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
    bind("InitializeProcThreadAttributeList", w.BOOL, ptr, w.DWORD, w.DWORD, ptr)
    bind("UpdateProcThreadAttribute", w.BOOL, ptr, w.DWORD, ct.c_size_t, ptr, ct.c_size_t, ptr, ptr)
    bind("DeleteProcThreadAttributeList", None, ptr)
    bind("CreateProcessW", w.BOOL, w.LPCWSTR, w.LPWSTR, ptr, ptr, w.BOOL, w.DWORD,
         ptr, w.LPCWSTR, ptr, ptr)
    bind("CloseHandle", w.BOOL, w.HANDLE)
    bind("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    bind("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    bind("GetProcessTimes", w.BOOL, w.HANDLE, ptr, ptr, ptr, ptr)
    bind("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ptr)
    bind("TerminateProcess", w.BOOL, w.HANDLE, w.UINT)
    bind("LocalFree", w.HANDLE, ptr)
    return dll


kernel = _kernel() if os.name == "nt" else None


def check(result, operation):
    if not result:
        code = ct.get_last_error() if os.name == "nt" else 0
        raise BrowserUnavailable(f"Ошибка Windows при выполнении {operation} (код {code}).")
    return result


def close(handle):
    check(kernel.CloseHandle(handle), "CloseHandle")


def canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path), strict=True))


@contextmanager
def profile_lock(profile):
    digest = hashlib.sha256(profile.encode("utf-8")).hexdigest()
    mutex = check(kernel.CreateMutexW(None, False, "Global\\MangaDownloader-" + digest), "CreateMutexW")
    try:
        result = kernel.WaitForSingleObject(mutex, 0)
        if result == WAIT_TIMEOUT:
            raise BrowserUnavailable("Профиль Chrome занят другим экземпляром Manga Downloader.")
        check(result in (0, WAIT_ABANDONED), "WaitForSingleObject")
        try:
            yield
        finally:
            check(kernel.ReleaseMutex(mutex), "ReleaseMutex")
    finally:
        close(mutex)


def create_job():
    job = check(kernel.CreateJobObjectW(None, None), "CreateJobObjectW")
    try:
        limits = ExtendedLimits()
        limits.Basic.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        check(kernel.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                             ct.byref(limits), ct.sizeof(limits)),
              "SetInformationJobObject")
        return job
    except BaseException:
        close(job)
        raise


def launch(job, path, args):
    """Job assignment is part of CreateProcessW, before any driver code runs."""
    size = ct.c_size_t()
    kernel.InitializeProcThreadAttributeList(None, 1, 0, ct.byref(size))
    check(size.value, "InitializeProcThreadAttributeList")
    storage = ct.create_string_buffer(size.value)
    check(kernel.InitializeProcThreadAttributeList(storage, 1, 0, ct.byref(size)),
          "InitializeProcThreadAttributeList")
    info = ProcessInfo()
    try:
        handle = w.HANDLE(job)
        check(kernel.UpdateProcThreadAttribute(storage, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST,
                                               ct.byref(handle), ct.sizeof(handle), None, None),
              "UpdateProcThreadAttribute(JOB_LIST)")
        startup = StartupInfoEx()
        startup.cb = ct.sizeof(startup)
        startup.attributes = ct.addressof(storage)
        command = ct.create_unicode_buffer(subprocess.list2cmdline([path, *args]))
        try:
            check(kernel.CreateProcessW(path, command, None, None, False,
                                        EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW,
                                        None, None, ct.byref(startup), ct.byref(info)),
                  "CreateProcessW(JOB_LIST)")
        finally:
            if info.thread:
                close(info.thread)
        return info.process
    except BaseException:
        if info.process:
            close(info.process)
        raise
    finally:
        kernel.DeleteProcThreadAttributeList(storage)


def stop_job(job, process):
    """Drain the private job before a retry or a switch to interactive Chrome."""
    try:
        if process:
            check(kernel.TerminateJobObject(job, 1), "TerminateJobObject")
            deadline = time.monotonic() + TIMEOUT
            stats = Accounting()
            while True:
                check(kernel.QueryInformationJobObject(job, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
                                                       ct.byref(stats), ct.sizeof(stats), None),
                      "QueryInformationJobObject")
                if not stats.Active:
                    break
                if time.monotonic() >= deadline:
                    raise BrowserUnavailable("Не удалось дождаться завершения процессов браузера.")
                time.sleep(0.05)
    finally:
        try:
            close(job)
        finally:
            if process:
                close(process)
