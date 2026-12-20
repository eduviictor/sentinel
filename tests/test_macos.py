import subprocess
from collections.abc import Sequence
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any, NoReturn

import pytest

from sentinel.discovery.arp import ArpScanner, parse_arp_command
from sentinel.notify.desktop import DesktopNotifier
from sentinel.probing.ping import PingProber
from sentinel.system.network import interface_towards
from sentinel.system.systemd import LaunchdTimers, parse_launchd_list, timers

FIXTURES = Path(__file__).parent / "fixtures"
HOME = IPv4Network("192.168.0.0/24")
ARP_AN = (FIXTURES / "arp_an_macos.txt").read_text()

pytestmark = pytest.mark.usefixtures("macos_host")


class NoSweep:
    def ping_many(self, targets: Sequence[str]) -> dict[str, float | None]:
        return dict.fromkeys(targets)


def record_runs(monkeypatch: pytest.MonkeyPatch, stdout: str = "") -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:  # noqa: ANN401
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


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
