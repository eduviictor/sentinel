import json
import subprocess
from datetime import UTC, datetime

from sentinel.core import host

TIMEOUT_S = 5


def parse_timers(text: str) -> dict[str, datetime | None]:
    return {
        timer["unit"]: datetime.fromtimestamp(timer["next"] / 1_000_000, UTC)
        if timer.get("next")
        else None
        for timer in json.loads(text)
    }


class SystemdTimers:
    def active(self) -> dict[str, datetime | None]:
        try:
            result = subprocess.run(  # nosec B607
                ["systemctl", "--user", "list-timers", "sentinel*", "--output=json"],
                capture_output=True,
                text=True,
                timeout=TIMEOUT_S,
                check=False,
            )
            return parse_timers(result.stdout) if result.returncode == 0 else {}
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
            return {}


LAUNCHD_LABELS = {
    "com.eduviictor.sentinel": "sentinel.timer",
    "com.eduviictor.sentinel-speedtest": "sentinel-speedtest.timer",
}


def parse_launchd_list(text: str) -> dict[str, datetime | None]:
    labels = {line.split()[-1] for line in text.splitlines()[1:] if line.split()}
    # launchd does not report the next run, so only "loaded" is known.
    return {timer: None for label, timer in LAUNCHD_LABELS.items() if label in labels}


class LaunchdTimers:
    def active(self) -> dict[str, datetime | None]:
        try:
            result = subprocess.run(  # nosec B603
                ["/bin/launchctl", "list"],
                capture_output=True,
                text=True,
                timeout=TIMEOUT_S,
                check=False,
            )
            return parse_launchd_list(result.stdout) if result.returncode == 0 else {}
        except (OSError, subprocess.TimeoutExpired):
            return {}


def timers() -> SystemdTimers | LaunchdTimers:
    return LaunchdTimers() if host.is_macos() else SystemdTimers()
