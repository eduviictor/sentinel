import subprocess
from typing import Any, NoReturn

import pytest

from sentinel.system.network import interface_towards
from sentinel.system.systemd import SystemdTimers, timers

OUTPUT = '[{"dst":"192.168.0.1","dev":"enp37s0"}]'


def run_with(
    monkeypatch: pytest.MonkeyPatch, stdout: str, returncode: int = 0
) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:  # noqa: ANN401
        seen.append(kwargs)
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return seen


def test_route_lookup_is_captured_with_a_short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = run_with(monkeypatch, OUTPUT)
    assert interface_towards("192.168.0.1") == "enp37s0"
    assert seen == [{"capture_output": True, "text": True, "timeout": 5, "check": False}]


def test_a_route_without_a_device_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    run_with(monkeypatch, '[{"dst":"192.168.0.1"}]')
    assert interface_towards("192.168.0.1") is None


@pytest.mark.parametrize("stdout", ["not json", "[]"])
def test_an_unreadable_route_is_none(monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    run_with(monkeypatch, stdout)
    assert interface_towards("192.168.0.1") is None


def test_a_missing_ip_binary_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: object, **kwargs: object) -> NoReturn:
        raise FileNotFoundError("ip")

    monkeypatch.setattr(subprocess, "run", missing)
    assert interface_towards("192.168.0.1") is None


def test_linux_still_uses_systemd() -> None:
    assert isinstance(timers(), SystemdTimers)
