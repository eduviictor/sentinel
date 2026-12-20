import logging
import os
import re
import subprocess
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

from sentinel.core import host

log = logging.getLogger(__name__)

REPLY_TIME = re.compile(r"time[=<]([\d.]+) ms")


def parse_rtt(output: str) -> float | None:
    match = REPLY_TIME.search(output)
    return float(match.group(1)) if match else None


MACOS_PING = "/sbin/ping"


class PingProber:
    def __init__(self, timeout_s: int = 2, workers: int = 8, interface: str | None = None) -> None:
        self._timeout_s = timeout_s
        self._workers = workers
        self._through = ["-I", interface] if interface else []

    def _command(self, target: str) -> list[str]:
        if host.is_macos():
            # macOS -W is in milliseconds, and its -I is a multicast option, not an interface pin.
            return [MACOS_PING, "-n", "-c", "1", "-W", str(self._timeout_s * 1000), target]
        return ["ping", "-n", "-c", "1", "-W", str(self._timeout_s), *self._through, target]

    def ping(self, target: str) -> float | None:
        try:
            result = subprocess.run(  # nosec B607
                self._command(target),
                capture_output=True,
                text=True,
                timeout=self._timeout_s + 3,
                check=False,
                env={**os.environ, "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("ping %s failed: %s", target, type(exc).__name__)
            return None
        return parse_rtt(result.stdout) if result.returncode == 0 else None

    def ping_many(self, targets: Sequence[str]) -> dict[str, float | None]:
        workers = max(1, min(self._workers, len(targets)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return dict(zip(targets, pool.map(self.ping, targets), strict=True))
