"""MAC -> IP resolution. Cameras are DHCP clients, so IPs are never trusted permanently.

Order: (1) ARP cache, (2) last-known IP hint verified by MAC, (3) subnet ping sweep to
refresh the ARP cache, then re-read ARP. Windows-only (uses `arp -a` / `ping`).
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket

from .config import normalize_mac

log = logging.getLogger("discovery")
_ARP_RE = re.compile(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-f]{2}(?:-[0-9a-f]{2}){5})", re.I)


async def _run(*cmd: str, timeout: float = 10) -> str:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return ""
    return out.decode(errors="replace")


async def arp_table() -> dict[str, str]:
    """Returns {MAC: IP} from the OS ARP cache."""
    out = await _run("arp", "-a")
    return {normalize_mac(m.group(2)): m.group(1) for m in _ARP_RE.finditer(out)}


def local_ip() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no packet is sent for UDP connect
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


async def _ping(ip: str, sem: asyncio.Semaphore) -> None:
    async with sem:
        await _run("ping", "-n", "1", "-w", "400", ip, timeout=3)


async def sweep(subnet: str | None = None) -> None:
    """Ping every host in the subnet to refresh the ARP cache (/24 default from local IP)."""
    if not subnet:
        ip = local_ip()
        if not ip:
            return
        subnet = str(ipaddress.ip_network(f"{ip}/24", strict=False))
    sem = asyncio.Semaphore(64)
    hosts = [str(h) for h in ipaddress.ip_network(subnet, strict=False).hosts()]
    log.info("Subnet sweep %s (%d hosts)", subnet, len(hosts))
    await asyncio.gather(*[_ping(h, sem) for h in hosts])


async def resolve_mac(mac: str, hint_ip: str | None = None, subnet: str | None = None, allow_sweep: bool = True) -> str | None:
    """Return the current IP for a MAC, or None if the device is not on the LAN."""
    mac = normalize_mac(mac)
    table = await arp_table()
    if mac in table:
        return table[mac]
    if hint_ip:  # poke the hint to populate ARP, then re-check; MAC match is still required
        await _ping(hint_ip, asyncio.Semaphore(1))
        table = await arp_table()
        if mac in table:
            return table[mac]
    if allow_sweep:
        await sweep(subnet)
        table = await arp_table()
        if mac in table:
            return table[mac]
    return None


async def tcp_probe(ip: str, port: int, timeout: float = 2.0) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        w.close()
        return True
    except (OSError, asyncio.TimeoutError):
        return False
