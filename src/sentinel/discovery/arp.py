import re
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from sentinel.core import host
from sentinel.core.models import ScannedDevice
from sentinel.core.ports import Prober
from sentinel.discovery.oui import OUI_FILE, load_vendors, vendor_for

ARP_TABLE = Path("/proc/net/arp")
# launchd agents have a bare PATH, so macOS tools are called by full path.
MACOS_ARP = "/usr/sbin/arp"
ARP_TIMEOUT_S = 5
MACOS_ENTRY = re.compile(r"\((?P<ip>[\d.]+)\) at (?P<mac>[0-9a-f:]+) on \S+(?P<rest>.*)", re.I)
COMPLETE = 0x2
EMPTY_MAC = "00:00:00:00:00:00"
BROADCAST_MAC = "ff:ff:ff:ff:ff:ff"
AVAHI_TIMEOUT_S = 2


def parse_arp_table(text: str, subnet: IPv4Network) -> dict[str, str]:
    neighbours: dict[str, str] = {}
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        ip, _, flags, mac = fields[:4]
        if not int(flags, 16) & COMPLETE or mac == EMPTY_MAC:
            continue
        if IPv4Address(ip) in subnet:
            neighbours[ip] = mac.lower()
    return neighbours


def parse_arp_command(text: str, subnet: IPv4Network) -> dict[str, str]:
    """`arp -an` on macOS: no leading zeros in the MAC, and this host shows up as permanent."""
    neighbours: dict[str, str] = {}
    for line in text.splitlines():
        match = MACOS_ENTRY.search(line)
        if not match or "permanent" in match["rest"]:
            continue
        octets = match["mac"].lower().split(":")
        mac = ":".join(octet.zfill(2) for octet in octets)
        if len(octets) != 6 or mac in (EMPTY_MAC, BROADCAST_MAC):
            continue
        if IPv4Address(match["ip"]) in subnet:
            neighbours[match["ip"]] = mac
    return neighbours


def read_macos_neighbours(subnet: IPv4Network) -> dict[str, str]:
    try:
        result = subprocess.run(  # nosec B603
            [MACOS_ARP, "-an"],
            capture_output=True,
            text=True,
            timeout=ARP_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_arp_command(result.stdout, subnet)


def parse_avahi(output: str) -> str | None:
    fields = output.split()
    # Só nome .local vem do mDNS: com VPN, o avahi também consulta o DNS comum e
    # devolve nomes da rede do trabalho para IPs de casa.
    if len(fields) >= 2 and fields[1].endswith(".local"):
        return fields[1]
    return None


def resolve_name(ip: str) -> str | None:
    try:
        result = subprocess.run(  # nosec B607
            ["avahi-resolve", "-a", ip],
            capture_output=True,
            text=True,
            timeout=AVAHI_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_avahi(result.stdout) if result.returncode == 0 else None


class ArpScanner:
    def __init__(
        self,
        subnet: IPv4Network,
        prober: Prober,
        *,
        arp_table: Path | None = None,
        oui_file: Path = OUI_FILE,
        resolve: Callable[[str], str | None] = resolve_name,
        workers: int = 32,
    ) -> None:
        self._subnet = subnet
        self._prober = prober
        self._arp_table = arp_table
        self._oui_file = oui_file
        self._resolve = resolve
        self._workers = workers

    def _neighbours(self) -> dict[str, str]:
        if self._arp_table is None and host.is_macos():
            return read_macos_neighbours(self._subnet)
        table = self._arp_table or ARP_TABLE
        return parse_arp_table(table.read_text(), self._subnet)

    def scan(self) -> list[ScannedDevice]:
        # The sweep only fills the kernel ARP table; the ping answers themselves don't matter.
        self._prober.ping_many([str(host) for host in self._subnet.hosts()])
        neighbours = self._neighbours()
        vendors = load_vendors(self._oui_file)
        with ThreadPoolExecutor(max_workers=self._workers) as pool:
            names = dict(zip(neighbours, pool.map(self._resolve, neighbours), strict=True))
        return [
            ScannedDevice(mac=mac, ip=ip, vendor=vendor_for(mac, vendors), mdns_name=names[ip])
            for ip, mac in neighbours.items()
        ]
