"""Which sessions are open right now, according to Claude Code's own files.

The format of these files is undocumented, so anything unexpected means "unknown", never "closed".
"""
import ctypes
import json
from ctypes import wintypes
from dataclasses import dataclass

QUERY_LIMITED_INFORMATION, SYNCHRONIZE = 0x1000, 0x100000
WAIT_TIMEOUT = 258

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4


@dataclass(frozen=True)
class Snapshot:
    names: dict[str, str]  # id of an open session -> its name
    complete: bool  # False: some sessions may be missing


def process_started(pid):
    """Creation time as a Windows FILETIME number, or None if the process does not run."""
    handle = _kernel32.OpenProcess(QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
    if not handle:
        return None
    try:
        # Not GetExitCodeProcess: it reports the end before the process has released its files.
        if _kernel32.WaitForSingleObject(handle, 0) != WAIT_TIMEOUT:
            return None
        created, *others = (wintypes.FILETIME() for _ in range(4))
        if not _kernel32.GetProcessTimes(handle, ctypes.byref(created), *map(ctypes.byref, others)):
            return None
        return (created.dwHighDateTime << 32) | created.dwLowDateTime
    finally:
        _kernel32.CloseHandle(handle)


def read(folder, started=process_started):
    try:
        files = [path for path in folder.iterdir() if path.suffix == ".json" and path.stem.isdecimal()]
    except OSError:
        return Snapshot({}, False)
    names, complete = {}, True
    for path in files:
        start = started(int(path.stem))
        if start is None:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            session_id, recorded, name = data["sessionId"], str(data.get("procStart")), data.get("name")
        except (OSError, ValueError, KeyError, TypeError):
            complete = False  # for example, the file is being rewritten
            continue
        if recorded.isdecimal() and int(recorded) != start:
            continue  # another program got the same pid
        names[session_id] = str(name or "")
    return Snapshot(names, complete)
