"""The Wi-Fi password and the address of this PC, read from Windows (DXS edition).

The password is only ever shown in the island: it is not spoken, logged, kept
in the conversation or sent anywhere.
"""

from __future__ import annotations

import re
import socket
import subprocess
import sys
from typing import Callable, Optional, Tuple

_PROFILE = re.compile(r"^\s*(?:Profile|Perfil)\s*:\s*(.+?)\s*$", re.MULTILINE)
_KEY = re.compile(r"^\s*(?:Key Content|Conte.{1,3}do da Chave)\s*:\s*(.+?)\s*$", re.MULTILINE)


def _netsh(*args: str) -> str:  # pragma: no cover - Windows only
    if sys.platform != "win32":
        return ""
    done = subprocess.run(["netsh", "wlan", *args], capture_output=True, timeout=8, creationflags=0x08000000)
    return done.stdout.decode("cp850", errors="replace")


def wifi_password(netsh: Callable[..., str] = _netsh) -> Tuple[str, str]:
    """``(network, password)`` of the connection in use; "" for what is not known."""
    try:
        network = _PROFILE.search(netsh("show", "interfaces"))
        if not network:
            return "", ""
        name = network.group(1)
        key = _KEY.search(netsh("show", "profile", f"name={name}", "key=clear"))
    except (OSError, subprocess.SubprocessError):
        return "", ""
    return name, key.group(1) if key else ""


def local_address() -> Optional[str]:
    """This PC's address in the local network. Nothing is sent: UDP connect only picks the route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return None
