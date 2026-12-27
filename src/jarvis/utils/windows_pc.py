"""Control of the user's own PC for the DXS edition (Windows).

One small backend shared by the voice tools and the desktop notch:

* media keys (play/pause, next, previous) that every player listens to,
  Spotify included, without any account or API;
* master and per-application volume through the Windows audio session API
  (``pycaw``);
* the Spotify desktop window title, which holds "Artist - Song" while music
  plays;
* opening URIs (``whatsapp://``, ``spotify:``) with the registered app.

Everything Windows-specific is imported lazily, so the module imports on
every platform. ``get_pc_backend()`` returns an object that reports
"unsupported" outside Windows, and tests substitute their own backend.
"""

from __future__ import annotations

import os
import sys
import time
import unicodedata
import webbrowser
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from ..debug import debug_log

# Virtual-key codes for the media keys.
_VK = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
}
_KEYEVENTF_KEYUP = 0x0002

# Common spoken names -> executable stems.
APP_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "navegador": "chrome",
    "edge": "msedge", "microsoft edge": "msedge",
    "firefox": "firefox", "opera": "opera", "opera gx": "opera",
    "spotify": "spotify", "discord": "discord", "obs": "obs64",
    "steam": "steam", "whatsapp": "whatsapp", "youtube": "chrome",
    "vlc": "vlc", "teams": "ms-teams", "excel": "excel", "word": "winword", "powerpoint": "powerpnt",
    "bloco de notas": "notepad", "explorador": "explorer", "pasta": "explorer", "vs code": "code", "vscode": "code",
    "visual studio": "devenv", "blender": "blender", "outlook": "outlook", "claude": "claude", "telegram": "telegram",
}


class PcControlError(RuntimeError):
    """A PC action could not be completed; the message is user-facing."""


@dataclass
class VolumeResult:
    target: str      # "master" or the matched process names
    level: int       # resulting level 0-100
    muted: bool


def normalise_name(text: str) -> str:
    """Lowercase and strip accents, for matching spoken names."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower().strip()


def resolve_app_stem(app: str) -> str:
    """Map a spoken app name ("Google Chrome") to an executable stem ("chrome")."""
    key = normalise_name(app)
    if key.endswith(".exe"):
        key = key[:-4]
    return APP_ALIASES.get(key, key.replace(" ", ""))


def clamp_level(value: float) -> int:
    return max(0, min(100, int(round(value))))


@dataclass(frozen=True)
class FrontWindow:
    """The program window in front: title and place in physical pixels."""
    title: str
    left: int
    top: int
    right: int
    bottom: int


def spot_rect(spot: str, area: tuple) -> tuple:
    """Where a window goes inside the work area (left, top, right, bottom)."""
    left, top, right, bottom = area
    middle_x, middle_y = (left + right) // 2, (top + bottom) // 2
    if spot == "centre":
        dx, dy = (right - left) * 15 // 100, (bottom - top) * 10 // 100
        return left + dx, top + dy, right - dx, bottom - dy
    return {"left": (left, top, middle_x, bottom), "right": (middle_x, top, right, bottom),
            "top": (left, top, right, middle_y), "bottom": (left, middle_y, right, bottom)}[spot]


class PcBackend:
    """Interface. The default implementation supports nothing."""

    supported = False

    def media_key(self, action: str) -> None:
        raise PcControlError("Controle de mídia só funciona no Windows.")

    def set_volume(self, app: Optional[str], level: Optional[int],
                   change: Optional[int], mute: Optional[bool]) -> VolumeResult:
        raise PcControlError("Controle de volume só funciona no Windows.")

    def now_playing(self) -> Optional[str]:
        return None

    def open_uri(self, uri: str) -> bool:
        """Open ``uri`` with its registered app. False when nothing handles it."""
        try:
            return bool(webbrowser.open(uri))
        except Exception:
            return False

    def foreground_is_fullscreen(self) -> bool:
        return False

    def keep_on_top(self, handle: int) -> None:
        """Put a window above all others again, without giving it the keyboard."""

    def pass_clicks(self, handle: int, on: bool) -> None:
        """Let the mouse go through a window to what is under it."""

    def close_tab(self, query: Optional[str], browser: Optional[str] = None) -> Optional[str]:
        raise PcControlError("Fechar abas só funciona no Windows.")

    def close_app(self, name: str) -> int:
        raise PcControlError("Fechar programas só funciona no Windows.")

    def place_window(self, app: str, spot: str) -> bool:
        """Move the program's window; False when it has none open."""
        raise PcControlError("Arrumar janelas só funciona no Windows.")

    def show_desktop(self) -> None:
        raise PcControlError("Arrumar janelas só funciona no Windows.")

    def front_window(self) -> Optional[FrontWindow]:
        return None

    def foreground_program(self) -> str:
        """Path of the program in front, "" when unknown."""
        return ""

    def video(self):
        """The ``VideoReader`` of what plays outside Spotify, None when there is no way to know."""
        return None

    def sound_meter(self, app: str) -> Callable[[], Optional[float]]:
        """A function that tells how loud the program sounds now, 0 to 1. Call both on the same thread."""
        return lambda: None

    def speakers(self) -> Optional[Callable[[], Tuple[float, bool, float]]]:
        """A function that reads (volume of the PC 0 to 1, muted, how loud it sounds now). Call both on the same thread."""
        return None

    def duck(self, programs: List[str], factor: float) -> List[list]:
        """Lower the sound of the programs; returns what ``unduck`` needs: [process, before, after]."""
        return []

    def unduck(self, lowered: List[list]) -> None:
        """Give the sound back, unless the user changed it meanwhile."""

    def recycle(self, paths: List[str]) -> int:
        """Send files to the recycle bin; returns how many are gone."""
        return 0

    def power_off(self, seconds: int) -> bool:
        """Turn the PC off after ``seconds``."""
        return False

    def cancel_power_off(self) -> bool:
        return False

    def open_url(self, url: str, browser: Optional[str] = None) -> bool:
        """Open a web page, in ``browser`` when it is installed."""
        try:
            if browser:
                controller = webbrowser.get(browser)
                return bool(controller.open(url))
        except webbrowser.Error:
            pass
        return self.open_uri(url)


# Spoken browser names -> install locations on Windows.
BROWSER_PATHS = {
    "chrome": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
               r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
               r"%LocalAppData%\Google\Chrome\Application\chrome.exe"],
    "edge": [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
             r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"],
    "firefox": [r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
                r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe"],
    "opera": [r"%LocalAppData%\Programs\Opera GX\launcher.exe",
              r"%LocalAppData%\Programs\Opera\launcher.exe"],
    "brave": [r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
              r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"],
}
BROWSER_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "edge", "microsoft edge": "edge",
    "firefox": "firefox", "opera": "opera", "opera gx": "opera", "brave": "brave",
}


# Window-title endings of each browser (Edge uses a zero-width space).
BROWSER_TITLE_SUFFIXES = {
    "chrome": (" - Google Chrome",),
    "edge": (" - Microsoft\u200b Edge", " - Microsoft Edge"),
    "firefox": (" — Mozilla Firefox", " - Mozilla Firefox"),
    "opera": (" - Opera",),
    "brave": (" - Brave",),
}


def browser_of_title(title: str) -> Optional[str]:
    for key, endings in BROWSER_TITLE_SUFFIXES.items():
        if any(title.endswith(end) for end in endings):
            return key
    return None


def title_matches(title: str, query: Optional[str]) -> bool:
    if not query:
        return True
    words = normalise_name(query).split()
    plain = normalise_name(title)
    return all(word in plain for word in words)


def cycle_and_close(get_title, next_tab, close_current, query: Optional[str],
                    max_tabs: int = 40) -> Optional[str]:
    """Walk the tabs of one browser window and close the first that matches.

    Only the active tab's title is visible, so the window is cycled with
    Ctrl+Tab until a title matches or the first title comes back around.
    Returns the closed tab's title.
    """
    first = get_title()
    if title_matches(first, query):
        close_current()
        return first
    for _ in range(max_tabs):
        next_tab()
        title = get_title()
        if title == first:
            return None
        if title_matches(title, query):
            close_current()
            return title
    return None


def find_browser(name: str) -> Optional[str]:
    key = BROWSER_ALIASES.get(normalise_name(name))
    if not key:
        return None
    for template in BROWSER_PATHS[key]:
        path = os.path.expandvars(template)
        if "%" not in path and os.path.exists(path):
            return path
    import shutil
    return shutil.which({"chrome": "chrome", "edge": "msedge"}.get(key, key))


class WindowsPcBackend(PcBackend):
    supported = True
    _video = False  # not looked for yet

    # ── media ────────────────────────────────────────────────────────
    def media_key(self, action: str) -> None:
        vk = _VK.get(action)
        if vk is None:
            raise PcControlError(f"Ação de mídia desconhecida: {action}")
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        debug_log(f"media key sent: {action}", "pc")

    # ── volume ───────────────────────────────────────────────────────
    def set_volume(self, app, level, change, mute) -> VolumeResult:
        try:
            import comtypes
            from pycaw.pycaw import AudioUtilities
        except ImportError as exc:
            raise PcControlError("Falta o pacote pycaw para controlar o volume.") from exc

        comtypes.CoInitialize()
        try:
            if not app:
                endpoint = AudioUtilities.GetSpeakers().EndpointVolume
                current = endpoint.GetMasterVolumeLevelScalar() * 100
                target = _target_level(current, level, change)
                if target is not None:
                    endpoint.SetMasterVolumeLevelScalar(target / 100, None)
                if mute is not None:
                    endpoint.SetMute(1 if mute else 0, None)
                return VolumeResult(
                    "master",
                    clamp_level(endpoint.GetMasterVolumeLevelScalar() * 100),
                    bool(endpoint.GetMute()),
                )

            stem = resolve_app_stem(app)
            matched: List[str] = []
            result_level, result_muted = 0, False
            for session in AudioUtilities.GetAllSessions():
                proc = session.Process
                if proc is None:
                    continue
                name = proc.name()
                if stem not in normalise_name(name):
                    continue
                vol = session.SimpleAudioVolume
                current = vol.GetMasterVolume() * 100
                target = _target_level(current, level, change)
                if target is not None:
                    vol.SetMasterVolume(target / 100, None)
                if mute is not None:
                    vol.SetMute(1 if mute else 0, None)
                result_level = clamp_level(vol.GetMasterVolume() * 100)
                result_muted = bool(vol.GetMute())
                matched.append(name)
            if not matched:
                raise PcControlError(
                    f"Não achei som tocando no programa '{app}'. Ele precisa estar aberto e "
                    "tocando algo para aparecer no mixer do Windows."
                )
            return VolumeResult(", ".join(sorted(set(matched))), result_level, result_muted)
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass

    # ── Spotify now playing ──────────────────────────────────────────
    def now_playing(self) -> Optional[str]:
        try:
            import ctypes
            from ctypes import wintypes
            import psutil
        except ImportError:
            return None
        pids = set()
        for proc in psutil.process_iter(["pid", "name"]):
            if (proc.info.get("name") or "").lower() == "spotify.exe":
                pids.add(proc.info["pid"])
        if not pids:
            return None
        user32 = ctypes.windll.user32
        titles: List[str] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd, _lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    titles.append(buf.value)
            return True

        user32.EnumWindows(_enum, 0)
        return spotify_track_from_titles(titles)

    # ── URIs ─────────────────────────────────────────────────────────
    def open_url(self, url: str, browser: Optional[str] = None) -> bool:
        exe = find_browser(browser) if browser else None
        if exe:
            import subprocess
            try:
                subprocess.Popen([exe, url], close_fds=True)
                return True
            except OSError as exc:
                debug_log(f"browser launch failed ({type(exc).__name__})", "pc")
        return self.open_uri(url)

    def open_uri(self, uri: str) -> bool:
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False

    # ── windows: tabs and programs ───────────────────────────────────
    def _top_windows(self):
        """Visible top-level windows as (hwnd, title, pid), front to back."""
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    found.append((hwnd, buf.value, pid.value))
            return True

        user32.EnumWindows(_enum, 0)
        return found

    @staticmethod
    def _window_title(hwnd) -> str:
        import ctypes

        user32 = ctypes.windll.user32
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    @staticmethod
    def _focus(hwnd) -> None:
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(0x12, 0, 0, 0)  # Alt tap lets this process move focus
        user32.keybd_event(0x12, 0, _KEYEVENTF_KEYUP, 0)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)

    @staticmethod
    def _chord(*keys: int) -> None:
        import ctypes

        user32 = ctypes.windll.user32
        for key in keys:
            user32.keybd_event(key, 0, 0, 0)
        for key in reversed(keys):
            user32.keybd_event(key, 0, _KEYEVENTF_KEYUP, 0)
        time.sleep(0.16)

    def close_tab(self, query: Optional[str], browser: Optional[str] = None) -> Optional[str]:
        """Close the first browser tab whose title matches ``query``.

        Without a query the active tab of the front browser window closes.
        """
        wanted = BROWSER_ALIASES.get(normalise_name(browser)) if browser else None
        windows = [(h, t) for h, t, _p in self._top_windows()
                   if browser_of_title(t) and (wanted is None or browser_of_title(t) == wanted)]
        if not windows:
            raise PcControlError("Não achei nenhuma janela de navegador aberta.")
        for hwnd, title in windows:  # an active tab that already matches wins
            if query and title_matches(title, query):
                self._focus(hwnd)
                self._chord(0x11, 0x57)  # Ctrl+W
                return title
        for hwnd, _title in windows:
            self._focus(hwnd)
            closed = cycle_and_close(
                lambda h=hwnd: self._window_title(h),
                lambda: self._chord(0x11, 0x09),  # Ctrl+Tab
                lambda: self._chord(0x11, 0x57),  # Ctrl+W
                query,
            )
            if closed:
                return closed
            if not query:
                break
        return None

    def close_app(self, name: str) -> int:
        """Ask every window of a program to close (like clicking its X)."""
        import ctypes
        import psutil

        stem = resolve_app_stem(name)
        names = {}
        for proc in psutil.process_iter(["pid", "name"]):
            names[proc.info["pid"]] = normalise_name(proc.info.get("name") or "")
        user32 = ctypes.windll.user32
        closed = 0
        for hwnd, _title, pid in self._top_windows():
            exe = names.get(pid, "")
            if exe and stem in exe:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                closed += 1
        return closed

    # ── windows: places ──────────────────────────────────────────────
    @staticmethod
    def _frame(hwnd) -> tuple:
        """The window as seen, without the invisible border Windows keeps around it."""
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)):
            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def _program_windows(self):
        """Windows a person sees as open programs, front to back: (hwnd, title, pid)."""
        import ctypes
        from ctypes import wintypes

        user32, found = ctypes.windll.user32, []
        name = ctypes.create_unicode_buffer(64)
        for hwnd, title, pid in self._top_windows():
            hidden = wintypes.DWORD()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(hidden), 4)
            user32.GetClassNameW(wintypes.HWND(hwnd), name, 64)
            if pid != os.getpid() and not hidden.value and name.value not in ("Progman", "WorkerW", "Shell_TrayWnd"):
                found.append((hwnd, title, pid))
        return found

    def place_window(self, app: str, spot: str) -> bool:
        import ctypes
        from ctypes import wintypes

        import psutil

        stem = resolve_app_stem(app)
        def program(pid: int) -> str:
            try:
                return normalise_name(psutil.Process(pid).name())
            except psutil.Error:
                return ""

        user32, windows = ctypes.windll.user32, self._program_windows()
        matches = ([h for h, _t, pid in windows if program(pid).startswith(stem)]
                   or [h for h, title, _p in windows if title_matches(title, app)])
        if not matches:
            return False
        target = wintypes.HWND(matches[0])
        if spot in ("full", "hidden"):
            user32.ShowWindow(target, 3 if spot == "full" else 6)
            return True
        if user32.IsIconic(target) or user32.IsZoomed(target):
            user32.ShowWindow(target, 9)
            time.sleep(0.25)  # its size is only right after the animation

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(MonitorInfo)
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW(wintypes.HMONITOR(user32.MonitorFromWindow(target, 2)), ctypes.byref(info))
        work = info.rcWork
        left, top, right, bottom = spot_rect(spot, (work.left, work.top, work.right, work.bottom))
        outer, seen = wintypes.RECT(), self._frame(target.value)
        user32.GetWindowRect(target, ctypes.byref(outer))
        borders = [border if 0 <= border <= 20 else usual  # other scales give numbers that do not compare
                   for border, usual in zip((seen[0] - outer.left, seen[1] - outer.top, outer.right - seen[2], outer.bottom - seen[3]), (7, 0, 7, 7))]
        left, top, right, bottom = left - borders[0], top - borders[1], right + borders[2], bottom + borders[3]
        user32.SetWindowPos(target, None, left, top, right - left, bottom - top, 0x0044)  # no z-order change, show
        self._focus(target.value)
        return True

    def show_desktop(self) -> None:
        self._chord(0x5B, 0x44)  # Win+D

    def front_window(self) -> Optional[FrontWindow]:
        import ctypes

        for hwnd, title, _pid in self._program_windows():
            left, top, right, bottom = self._frame(hwnd)
            if not ctypes.windll.user32.IsIconic(hwnd) and right - left > 220 and bottom - top > 140:
                return FrontWindow(title, left, top, right, bottom)
        return None

    def foreground_program(self) -> str:
        import ctypes
        from ctypes import wintypes

        user32, kernel = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetForegroundWindow.restype, kernel.OpenProcess.restype = wintypes.HWND, wintypes.HANDLE
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(user32.GetForegroundWindow()), ctypes.byref(pid))
        # only the right to ask for its name: games that protect themselves still give that
        handle = kernel.OpenProcess(0x1000, False, pid.value) if pid.value else None
        if not handle:
            return ""
        try:
            path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            return path.value if kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, path, ctypes.byref(size)) else ""
        finally:
            kernel.CloseHandle(wintypes.HANDLE(handle))

    def video(self):
        if self._video is False:
            from .media_sessions import open_reader

            self._video = open_reader()
        return self._video

    def sound_meter(self, app: str) -> Callable[[], Optional[float]]:
        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        comtypes.CoInitialize()
        stem, found = resolve_app_stem(app), {"meters": [], "at": -10.0}

        def level() -> Optional[float]:
            now = time.monotonic()
            if now - found["at"] > 4.0:  # a program opens and closes its sound as it likes
                found["at"] = now
                found["meters"] = [s._ctl.QueryInterface(IAudioMeterInformation) for s in AudioUtilities.GetAllSessions()
                                   if s.Process is not None and stem in normalise_name(s.Process.name())]
            return max((float(meter.GetPeakValue()) for meter in found["meters"]), default=None)

        return level

    def speakers(self) -> Optional[Callable[[], Tuple[float, bool, float]]]:
        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        comtypes.CoInitialize()
        device = AudioUtilities.GetSpeakers()
        volume = device.EndpointVolume
        meter = device._dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioMeterInformation)
        return lambda: (float(volume.GetMasterVolumeLevelScalar()), bool(volume.GetMute()), float(meter.GetPeakValue()))

    @staticmethod
    def _sound_sessions():
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        return [s for s in AudioUtilities.GetAllSessions() if s.Process is not None]

    def duck(self, programs: List[str], factor: float) -> List[list]:
        lowered = []
        for session in self._sound_sessions():
            if any(stem and stem in normalise_name(session.Process.name()) for stem in programs):
                before = float(session.SimpleAudioVolume.GetMasterVolume())
                session.SimpleAudioVolume.SetMasterVolume(before * factor, None)
                lowered.append([session.ProcessId, before, before * factor])
        return lowered

    def unduck(self, lowered: List[list]) -> None:
        known = {process: (before, after) for process, before, after in lowered}
        for session in self._sound_sessions():
            before, after = known.get(session.ProcessId, (0.0, -1.0))
            if abs(float(session.SimpleAudioVolume.GetMasterVolume()) - after) < 0.02:
                session.SimpleAudioVolume.SetMasterVolume(before, None)

    def recycle(self, paths: List[str]) -> int:
        import ctypes
        from ctypes import wintypes

        class FileOperation(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]

        before = [path for path in paths if os.path.isfile(path)]
        for path in before:  # delete, undoable, no questions, but warn when a file is too big for the bin
            names = ctypes.create_unicode_buffer(path + "\0")
            job = FileOperation(None, 3, ctypes.cast(names, wintypes.LPCWSTR), None, 0x0040 | 0x0010 | 0x0004 | 0x4000, False, None, None)
            ctypes.windll.shell32.SHFileOperationW(ctypes.byref(job))
        return sum(not os.path.exists(path) for path in before)

    @staticmethod
    def _shutdown(*args: str) -> bool:
        import subprocess

        return subprocess.run(["shutdown", *args], creationflags=0x08000000, check=False).returncode == 0

    def power_off(self, seconds: int) -> bool:
        return self._shutdown("/s", "/t", str(int(seconds)))

    def cancel_power_off(self) -> bool:
        return self._shutdown("/a")

    # ── fullscreen detection ─────────────────────────────────────────
    def keep_on_top(self, handle: int) -> None:
        import ctypes
        from ctypes import wintypes

        # not moved, not resized, not activated
        ctypes.windll.user32.SetWindowPos(wintypes.HWND(handle), wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def pass_clicks(self, handle: int, on: bool) -> None:
        import ctypes
        from ctypes import wintypes

        user32, through = ctypes.windll.user32, 0x20
        style = user32.GetWindowLongW(wintypes.HWND(handle), -20)
        wanted = style | through if on else style & ~through
        if wanted != style:
            user32.SetWindowLongW(wintypes.HWND(handle), -20, wanted)

    def foreground_is_fullscreen(self) -> bool:
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return False
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd or hwnd in (user32.GetDesktopWindow(), user32.GetShellWindow()):
            return False
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return False
        if user32.IsZoomed(hwnd) and user32.GetWindowLongW(hwnd, -16) & (0x00C00000 | 0x00040000):
            return False  # an ordinary maximised window: it covers the whole screen when the taskbar hides itself
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        monitor = user32.MonitorFromWindow(hwnd, 2)

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return False
        m = info.rcMonitor
        return (rect.left <= m.left and rect.top <= m.top
                and rect.right >= m.right and rect.bottom >= m.bottom)


def _target_level(current: float, level: Optional[int], change: Optional[int]) -> Optional[int]:
    if level is not None:
        return clamp_level(level)
    if change is not None:
        return clamp_level(current + change)
    return None


def spotify_track_from_titles(titles: List[str]) -> Optional[str]:
    """Pick "Artist - Song" out of Spotify's window titles.

    Spotify names its main window after the playing track and falls back to
    "Spotify", "Spotify Free" or "Spotify Premium" while paused.
    """
    for title in titles:
        clean = title.strip()
        if not clean or normalise_name(clean).startswith("spotify"):
            continue
        if " - " in clean:
            return clean
    return None


_backend: Optional[PcBackend] = None


def get_pc_backend() -> PcBackend:
    global _backend
    if _backend is None:
        _backend = WindowsPcBackend() if sys.platform == "win32" else PcBackend()
    return _backend


def set_pc_backend(backend: Optional[PcBackend]) -> None:
    """Replace the backend (tests) or reset it with ``None``."""
    global _backend
    _backend = backend
