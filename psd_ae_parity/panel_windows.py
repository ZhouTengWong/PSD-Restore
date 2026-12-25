"""Windows integration for the PSD panel. No AE automation or process control."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from uuid import UUID


def _fn(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


class _Entry(C.Structure):
    _fields_ = [
        ("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD),
        ("heap", C.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
        ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD),
        ("exe", W.WCHAR * 260),
    ]


def _processes():
    k = C.WinDLL("kernel32", use_last_error=True)
    snapshot = _fn(k, "CreateToolhelp32Snapshot", W.HANDLE, W.DWORD, W.DWORD)(2, 0)
    if snapshot in (None, C.c_void_p(-1).value):
        raise C.WinError(C.get_last_error())
    try:
        entry = _Entry()
        entry.size = C.sizeof(entry)
        first, following = [_fn(k, name, W.BOOL, W.HANDLE, C.POINTER(_Entry))
                            for name in ("Process32FirstW", "Process32NextW")]
        rows = {}
        ok = first(snapshot, C.byref(entry))
        while ok:
            rows[entry.pid] = (entry.parent, entry.exe)
            ok = following(snapshot, C.byref(entry))
        if C.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise C.WinError(C.get_last_error())
        return rows
    finally:
        _fn(k, "CloseHandle", W.BOOL, W.HANDLE)(snapshot)


def ae_pid() -> int | None:
    """Find this worker's AE ancestor, never a different GUI or headless AE."""
    try:
        rows = _processes()
    except (OSError, AttributeError):
        return None
    pid, seen = os.getpid(), set()
    while pid and pid in rows and pid not in seen:
        seen.add(pid)
        parent, name = rows[pid]
        if name.casefold() == "afterfx.exe":
            return pid
        pid = parent
    return None


def ae_exe_path(pid: int | None) -> str:
    """Full AfterFX.exe path of one verified AE process, else "".

    Used to match the headless build to the AE hosting the panel: projects
    saved by a newer AE cannot be imported into an older GUI AE.
    """
    if os.name != "nt" or type(pid) is not int or not 0 < pid <= 0xffffffff:
        return ""
    try:
        k = C.WinDLL("kernel32", use_last_error=True)
        # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        handle = _fn(k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)(0x101000, False, pid)
        if not handle:
            return ""
        try:
            path = C.create_unicode_buffer(32768)
            n = W.DWORD(len(path))
            query = _fn(k, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD,
                        W.LPWSTR, C.POINTER(W.DWORD))
            if not query(handle, 0, path, C.byref(n)):
                return ""
            if PureWindowsPath(path.value).name.casefold() != "afterfx.exe":
                return ""
            return path.value
        finally:
            _fn(k, "CloseHandle", W.BOOL, W.HANDLE)(handle)
    except (OSError, AttributeError):
        return ""


def align_headless_to_gui() -> str:
    """Match the isolated build to the AE version hosting the panel.

    AE projects are not backward compatible: a project saved by headless
    AE 2026 cannot be imported into the AE 2024 GUI that launched this
    panel. The config pins one absolute host executable machine-wide, so
    override env.afterfx_path / env.aerender_path from the real host process.
    load_config() gives PSP_* precedence over the config file. Detection
    failure is silent: keep whatever build the config selected.
    """
    try:
        exe = ae_exe_path(ae_pid()).replace("\\", "/")
        if not exe:
            return ""
        render = os.path.join(os.path.dirname(exe), "aerender.exe").replace("\\", "/")
        # Short aliases map to the same config keys. Avoid depending on the
        # order of environment variables in the worker and its CLI child.
        os.environ.pop("PSP_AFTERFX_PATH", None)
        os.environ["PSP_ENV_AFTERFX_PATH"] = exe
        if os.path.isfile(render):
            os.environ.pop("PSP_AERENDER_PATH", None)
            os.environ["PSP_ENV_AERENDER_PATH"] = render
        return "后台 AE 已对齐当前面板宿主：" + exe
    except Exception:
        return ""


def _created(k, handle):
    times = [C.c_uint64() for _ in range(4)]
    get = _fn(k, "GetProcessTimes", W.BOOL, W.HANDLE, *([C.POINTER(C.c_uint64)] * 4))
    if not get(handle, *(C.byref(t) for t in times)):
        raise C.WinError(C.get_last_error())
    return times[0].value


def _wait(k, handle):
    path = C.create_unicode_buffer(32768)
    n = W.DWORD(len(path))
    query = _fn(k, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD,
                W.LPWSTR, C.POINTER(W.DWORD))
    if not query(handle, 0, path, C.byref(n)) or PureWindowsPath(path.value).name.casefold() != "afterfx.exe":
        return False
    # A process that started after this watcher cannot have launched it (PID reuse).
    if _created(k, handle) > _created(k, _fn(k, "GetCurrentProcess", W.HANDLE)()):
        return False
    if _fn(k, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)(handle, 0xffffffff) != 0:
        return False
    code = W.DWORD()
    status = _fn(k, "GetExitCodeProcess", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
    return bool(status(handle, C.byref(code)) and code.value == 0)


def wait_for_exit(pid: int) -> bool:
    """Wait on one verified process handle. Only an observed clean exit qualifies."""
    if os.name != "nt" or type(pid) is not int or not 0 < pid <= 0xffffffff:
        return False
    try:
        k = C.WinDLL("kernel32", use_last_error=True)
        # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        handle = _fn(k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)(0x101000, False, pid)
        if not handle:
            return False
        try:
            return _wait(k, handle)
        finally:
            _fn(k, "CloseHandle", W.BOOL, W.HANDLE)(handle)
    except (OSError, AttributeError):
        return False


_MRU = re.compile(r'^\s*"MRU Project Path ID # \d+, File Path"\s*=\s*(.*)$')
_CONTINUED = re.compile(r'\\[ \t]*\r?\n[ \t]*')


def _parse_mru(raw: bytes) -> set[Path] | None:
    """AE mixes quoted literals and unquoted hex-encoded UTF-8 bytes."""
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    paths = set()
    known = False
    for line in _CONTINUED.sub("", text).splitlines():
        if re.fullmatch(r'\s*"Number of Project Menu Entries"\s*=\s*0\s*', line):
            known = True
        match = _MRU.match(line)
        if not match:
            if '"MRU Project Path ID #' in line and ', File Path"' in line:
                raise ValueError("Incomplete MRU key")
            continue
        value = match[1].strip()
        pieces = value.split('"')
        if len(pieces) < 3 or len(pieces) % 2 != 1:
            raise ValueError("Incomplete MRU value")
        filename = b"".join(part.encode("utf-8") if i % 2 else bytes.fromhex(part)
                            for i, part in enumerate(pieces)).decode("utf-8")
        if not PureWindowsPath(filename).is_absolute() or "\x00" in filename:
            raise ValueError("Invalid MRU path")
        paths.add(Path(filename))
        known = True
    return paths if known else None


def recent_projects() -> set[Path] | None:
    """Read versioned AE preferences, including localized filenames. Unknown != empty."""
    base = os.environ.get("APPDATA")
    if not base:
        return None
    paths = set()
    found = False
    try:
        for version in (Path(base) / "Adobe" / "After Effects").iterdir():
            if not re.fullmatch(r"\d+\.\d+", version.name) or not version.is_dir():
                continue
            for file in version.glob("Adobe After Effects *.txt"):
                # Secondary preferences have names like '设置-indep-output.txt'.
                if re.search(r"-(?:indep-\w+|effects|paint|text)\.txt$", file.name, re.I):
                    continue
                items = _parse_mru(file.read_bytes())
                if items is not None:
                    paths.update(items)
                    found = True
                elif re.search(r"(?:Prefs|设置)\.txt$", file.name, re.I):
                    return None
    except (OSError, ValueError):
        return None
    return paths if found else None


def _guid(text):
    return C.create_string_buffer(UUID(text).bytes_le, 16)


def _shell_recycle(path):
    """Use Windows 8+ IFileOperation recycle semantics. No permanent-delete fallback."""
    ptr = C.c_void_p
    ole, shell = C.OleDLL("ole32"), C.OleDLL("shell32")
    ole.CoInitializeEx(None, 2)  # apartment threaded
    op, item = ptr(), ptr()

    def invoke(obj, slot, *args):
        vtable = C.cast(obj, C.POINTER(C.POINTER(ptr)))[0]
        fn = C.WINFUNCTYPE(C.HRESULT, ptr, *(type(a) for a in args))(vtable[slot])
        return fn(obj, *args)

    try:
        ole.CoCreateInstance(_guid("3ad05575-8857-4850-9277-11b85bdb8e09"), None, 1,
                             _guid("947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8"), C.byref(op))
        shell.SHCreateItemFromParsingName(C.c_wchar_p(str(path)), None,
                                          _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), C.byref(item))
        # FOFX_RECYCLEONDELETE | FOFX_EARLYFAILURE | FOF_NOERRORUI | FOF_SILENT.
        # In particular, never automatically confirm a permanent deletion.
        invoke(op, 5, W.DWORD(0x00080000 | 0x00100000 | 0x400 | 0x4))
        invoke(op, 18, item, ptr())  # DeleteItem
        invoke(op, 21)  # PerformOperations
        aborted = W.BOOL()
        invoke(op, 22, C.pointer(aborted))  # GetAnyOperationsAborted
        if aborted.value:
            raise OSError("Windows cancelled recycling")
    finally:
        for obj in (item, op):
            if obj.value:
                invoke(obj, 2)  # IUnknown::Release
        C.WinDLL("ole32").CoUninitialize()


def recycle(root: Path) -> None:
    """Only accept an ordinary local directory, never a root, link or UNC path."""
    path = Path(root)
    if (os.name != "nt" or not path.is_absolute() or path.parent == path
            or len(path.drive) != 2 or ".." in path.parts or not path.is_dir()
            or path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError("Cannot recycle this local directory")
    if C.WinDLL("kernel32").GetDriveTypeW(C.c_wchar_p(path.anchor)) != 3:
        raise OSError("Recycling requires a fixed local drive")
    _shell_recycle(path)
    if path.exists():
        raise OSError("The directory was not recycled")
