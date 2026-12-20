import json
import subprocess

from sentinel.core import host

TIMEOUT_S = 5


def interface_towards(address: str) -> str | None:
    # shortcut: no interface pinning on macOS (no SO_BINDTODEVICE); a VPN's route can carry the test.
    if host.is_macos():
        return None
    try:
        result = subprocess.run(  # nosec B607
            ["ip", "-j", "route", "get", address],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        if result.returncode != 0:
            return None
        dev: str | None = json.loads(result.stdout)[0].get("dev")
        return dev
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError, KeyError):
        return None
