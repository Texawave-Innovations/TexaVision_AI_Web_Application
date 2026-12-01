"""Per-camera diagnostics: MAC -> IP discovery and TCP probes. Read-only, no credentials used.
Run:  .venv\\Scripts\\python.exe scripts\\diagnose.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.camera_discovery import resolve_mac, tcp_probe  # noqa: E402
from app.config import Settings, load_cameras  # noqa: E402


async def main():
    s = Settings()
    for c in load_cameras(s.cameras_file):
        ip = await resolve_mac(c.mac, c.last_known_ip, s.scan_subnet)
        print(f"\n{c.id} {c.name} ({c.model}) MAC {c.mac}")
        if not ip:
            print("  NOT FOUND on the LAN")
            continue
        print(f"  current IP: {ip}" + ("" if ip == c.last_known_ip else f"  (differs from last known {c.last_known_ip})"))
        for label, port in (("KP2P", c.kp2p_port), ("RTSP", 554), ("RTSP-alt", 8554), ("HTTP", 80)):
            print(f"  TCP {port:<5} {label:<9} {'open' if await tcp_probe(ip, port) else 'closed'}")


asyncio.run(main())
