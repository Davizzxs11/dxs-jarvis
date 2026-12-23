"""Frames per second of the game in front (DXS edition).

Read from the shared memory of RivaTuner Statistics Server, the one that comes
with MSI Afterburner. Reading it needs no administrator rights and touches
neither the game nor its anti-cheat. Without it running there is no number.
"""

from __future__ import annotations

import struct
import sys
from typing import Callable, Optional

from .windows_pc import normalise_name

_NAME = "RTSSSharedMemoryV2"
_HEAD = struct.Struct("<4sIIII")        # signature, version, size, place and count of the program entries
_ENTRY = struct.Struct("<I260sIIII")    # process, path, flags, start, end, frames
FRESH_MS = 2500


def _map() -> Optional[bytes]:  # pragma: no cover - Windows only
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.windll.kernel32
    kernel.OpenFileMappingW.restype = wintypes.HANDLE
    kernel.MapViewOfFile.restype = ctypes.c_void_p
    kernel.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    kernel.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenFileMappingW(4, False, _NAME)
    if not handle:
        return None
    try:
        view = kernel.MapViewOfFile(handle, 4, 0, 0, 0)
        if not view:
            return None
        try:
            _, _, size, place, count = _HEAD.unpack(ctypes.string_at(view, _HEAD.size))
            total = place + size * count
            return ctypes.string_at(view, total) if 0 < total < 64 * 1024 * 1024 else None
        finally:
            kernel.UnmapViewOfFile(view)
    finally:
        kernel.CloseHandle(handle)


def _ticks() -> int:  # pragma: no cover - Windows only
    import ctypes

    return int(ctypes.windll.kernel32.GetTickCount()) & 0xFFFFFFFF


def fps_of(program: str, read: Callable[[], Optional[bytes]] = _map, ticks: Callable[[], int] = _ticks) -> Optional[int]:
    """FPS of the program at this path, None when nobody is measuring it."""
    data = read()
    if not data or len(data) < _HEAD.size or not program:
        return None
    signature, _version, size, place, count = _HEAD.unpack_from(data)
    if signature not in (b"SSTR", b"RTSS") or size < _ENTRY.size:
        return None
    wanted, now = normalise_name(program.replace("/", "\\").rsplit("\\", 1)[-1]), ticks()
    for i in range(count):
        at = place + i * size
        if at + _ENTRY.size > len(data):
            break
        process, name, _flags, start, end, frames = _ENTRY.unpack_from(data, at)
        path = name.split(b"\0", 1)[0].decode("mbcs" if sys.platform == "win32" else "latin-1", "replace")
        if process and normalise_name(path.rsplit("\\", 1)[-1]) == wanted and end > start and (now - end) % (1 << 32) < FRESH_MS:
            return round(1000 * frames / (end - start))
    return None
