import subprocess
from collections.abc import Sequence
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any, NoReturn

import pytest

from sentinel.discovery.arp import ArpScanner, parse_arp_command, read_macos_neighbours
from sentinel.notify.desktop import DesktopNotifier
from sentinel.probing.ping import PingProber
from sentinel.system.network import interface_towards
from sentinel.system.systemd import LaunchdTimers, parse_launchd_list, timers

FIXTURES = Path(__file__).parent / "fixtures"
HOME = IPv4Network("192.168.0.0/24")
ARP_AN = (FIXTURES / "arp_an_macos.txt").read_text()

KWARGS: list[dict[str, Any]] = []
CAPTURED = {"capture_output": True, "text": True, "check": False}

pytestmark = pytest.mark.usefixtures("macos_host")


class NoSweep:
    def ping_many(self, targets: Sequence[str]) -> dict[str, float | None]:
        return dict.fromkeys(targets)


def record_runs(
    monkeypatch: pytest.MonkeyPatch, stdout: str = "", returncode: int = 0
) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:  # noqa: ANN401
        calls.append(argv)
        KWARGS.append(kwargs)
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


@pytest.fixture(autouse=True)
def clean_kwargs() -> None:
    KWARGS.clear()


def missing_binary(*args: object, **kwargs: object) -> NoReturn:
    raise FileNotFoundError("missing")


def test_arp_an_keeps_only_complete_neighbours_and_pads_the_mac() -> None:
    assert parse_arp_command(ARP_AN, HOME) == {
        "192.168.0.1": "d8:44:89:11:22:33",
        "192.168.0.4": "d2:04:b1:96:23:fa",
    }


def test_the_scanner_reads_arp_an(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record_runs(monkeypatch, ARP_AN)
    scanner = ArpScanner(
        HOME, NoSweep(), oui_file=FIXTURES / "oui_sample.txt", resolve=lambda _: None
    )
    assert {device.ip for device in scanner.scan()} == {"192.168.0.1", "192.168.0.4"}
    assert ["/usr/sbin/arp", "-an"] in calls


def test_a_missing_arp_is_an_empty_table(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", missing_binary)
    scanner = ArpScanner(HOME, NoSweep(), resolve=lambda _: None)
    assert scanner._neighbours() == {}


def test_ping_uses_the_macos_binary_with_milliseconds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record_runs(monkeypatch, "time=1.5 ms")
    assert PingProber(timeout_s=2, interface="en0").ping("192.168.0.1") == 1.5
    assert calls == [["/sbin/ping", "-n", "-c", "1", "-W", "2000", "192.168.0.1"]]


def test_the_notification_text_travels_as_arguments_not_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = record_runs(monkeypatch)
    DesktopNotifier().notify('a" & quit', "b")
    assert calls[0][0] == "/usr/bin/osascript"
    assert calls[0][-2:] == ['a" & quit', "b"]
    assert all("quit" not in part for part in calls[0][:-2])


def test_macos_pins_no_interface() -> None:
    assert interface_towards("192.168.0.1") is None


def test_launchd_list_maps_loaded_agents_to_the_timer_names() -> None:
    text = "PID\tStatus\tLabel\n-\t0\tcom.eduviictor.sentinel\n123\t0\tcom.apple.Finder\n"
    assert parse_launchd_list(text) == {"sentinel.timer": None}


def test_launchd_is_used_on_macos() -> None:
    assert isinstance(timers(), LaunchdTimers)


def test_launchctl_failure_means_nothing_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", missing_binary)
    assert LaunchdTimers().active() == {}


def test_arp_runs_captured_with_a_short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    record_runs(monkeypatch, ARP_AN)
    assert read_macos_neighbours(HOME) == parse_arp_command(ARP_AN, HOME)
    assert KWARGS == [{**CAPTURED, "timeout": 5}]


def test_a_hung_arp_is_an_empty_table(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(*args: object, **kwargs: object) -> NoReturn:
        raise subprocess.TimeoutExpired("arp", 5)

    monkeypatch.setattr(subprocess, "run", hang)
    assert read_macos_neighbours(HOME) == {}


def test_ping_runs_captured_in_the_c_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    record_runs(monkeypatch, "time=1.5 ms")
    PingProber(timeout_s=2).ping("192.168.0.1")
    [kwargs] = KWARGS
    assert {k: kwargs[k] for k in CAPTURED} == CAPTURED
    assert kwargs["timeout"] == 5
    assert kwargs["env"]["LC_ALL"] == "C"


def test_a_failed_macos_ping_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    record_runs(monkeypatch, "time=1.5 ms", returncode=2)
    assert PingProber().ping("192.168.0.250") is None


def test_a_missing_ping_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", missing_binary)
    assert PingProber().ping("192.168.0.1") is None


def test_notification_runs_captured_with_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    record_runs(monkeypatch)
    DesktopNotifier().notify("t", "b")
    assert KWARGS == [{"check": True, "capture_output": True, "text": True, "timeout": 5}]


def test_the_notification_script_reads_title_then_body(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = record_runs(monkeypatch)
    DesktopNotifier().notify("t", "b")
    assert calls == [
        [
            "/usr/bin/osascript",
            "-e",
            "on run argv",
            "-e",
            "display notification (item 2 of argv) with title (item 1 of argv)",
            "-e",
            "end run",
            "t",
            "b",
        ]
    ]


def test_a_failed_notification_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*args: object, **kwargs: object) -> NoReturn:
        raise subprocess.CalledProcessError(1, "osascript", stderr="not allowed")

    monkeypatch.setattr(subprocess, "run", fail)
    DesktopNotifier().notify("t", "b")
    assert "notification failed" in caplog.text
    assert "not allowed" in caplog.text


def test_launchctl_is_asked_for_the_loaded_agents(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "PID\tStatus\tLabel\n-\t0\tcom.eduviictor.sentinel-speedtest\n-\t0\tcom.eduviictor.sentinel\n"
    calls = record_runs(monkeypatch, text)
    assert LaunchdTimers().active() == {"sentinel.timer": None, "sentinel-speedtest.timer": None}
    assert calls == [["/bin/launchctl", "list"]]
    assert KWARGS == [{**CAPTURED, "timeout": 5}]


def test_a_failing_launchctl_means_nothing_active(monkeypatch: pytest.MonkeyPatch) -> None:
    record_runs(monkeypatch, "PID\tStatus\tLabel\n-\t0\tcom.eduviictor.sentinel\n", returncode=1)
    assert LaunchdTimers().active() == {}


def test_a_hung_launchctl_means_nothing_active(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(*args: object, **kwargs: object) -> NoReturn:
        raise subprocess.TimeoutExpired("launchctl", 5)

    monkeypatch.setattr(subprocess, "run", hang)
    assert LaunchdTimers().active() == {}


def test_other_agents_do_not_count_as_sentinel_timers() -> None:
    assert parse_launchd_list("PID\tStatus\tLabel\n-\t0\tcom.apple.Finder\n") == {}
