import logging
import subprocess

from sentinel.core import host

log = logging.getLogger(__name__)


OSASCRIPT = [
    "/usr/bin/osascript",
    "-e",
    "on run argv",
    "-e",
    "display notification (item 2 of argv) with title (item 1 of argv)",
    "-e",
    "end run",
]


def notify_command(title: str, body: str) -> list[str]:
    if host.is_macos():
        # Text goes as argv, never into the script, so it cannot inject AppleScript.
        return [*OSASCRIPT, title, body]
    return ["notify-send", "-a", "sentinel", "-i", "network-wired", "--", title, body]


class DesktopNotifier:
    def notify(self, title: str, body: str) -> None:
        try:
            subprocess.run(  # nosec B603 B607
                notify_command(title, body),
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning(
                "notification failed: %s %s",
                type(exc).__name__,
                getattr(exc, "stderr", None) or "",
            )
