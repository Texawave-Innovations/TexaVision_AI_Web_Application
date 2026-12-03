"""Turns a camera record + decrypted credentials into a stream URL, with SSRF protection and credential redaction."""
from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import quote

from .profiles import default_path, normalize_brand


class TargetRejected(ValueError):
    """Host is not an acceptable camera address (SSRF guard)."""


def allow_loopback() -> bool:
    """Dev/test only: lets the simulators on 127.0.0.1 be used. Never enable in production."""
    return os.getenv("CAMERA_ALLOW_LOOPBACK", "0") == "1"


def _check_ip(ip: ipaddress._BaseAddress) -> None:
    if ip.is_loopback and allow_loopback():
        return
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise TargetRejected("That address is not allowed for a camera (loopback, link-local, multicast or reserved)")
    # cloud metadata endpoints live in link-local space (169.254.0.0/16, fd00:ec2::254) and are covered above


async def resolve_host(host: str) -> str:
    """Validate and resolve once; callers connect to the returned IP so a DNS change cannot redirect them."""
    host = (host or "").strip()
    if not host or len(host) > 253 or any(c in host for c in "/@?# \t\r\n\\"):
        raise TargetRejected("Invalid host")
    try:
        ip = ipaddress.ip_address(host)
        _check_ip(ip)
        return str(ip)
    except ValueError as e:
        if isinstance(e, TargetRejected):
            raise
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise TargetRejected("Host name could not be resolved") from e
    ips = [ipaddress.ip_address(i[4][0]) for i in infos]
    for ip in ips:
        _check_ip(ip)
    return str(ips[0])


def redact(text: str, *secrets: str | None) -> str:
    """Remove any secret (and URL-encoded form) from text before it is stored, logged or returned."""
    for s in secrets:
        if s:
            text = text.replace(s, "***").replace(quote(s, safe=""), "***")
    return text


@dataclass(frozen=True)
class StreamTarget:
    host: str
    port: int
    tls: bool
    path: str  # begins with '/', may include a query string

    @property
    def scheme(self) -> str:
        return "rtsps" if self.tls else "rtsp"

    def safe_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}{self.path}"

    def url(self, user: str | None = None, password: str | None = None) -> str:
        """URL WITH credentials. Only for passing to MediaMTX/ffmpeg; never log, store or return it."""
        auth = f"{quote(user, safe='')}:{quote(password or '', safe='')}@" if user else ""
        return f"{self.scheme}://{auth}{self.host}:{self.port}{self.path}"


def build_target(*, host: str, port: int | None, tls: bool = False, manufacturer: str | None = None,
                 device_type: str = "camera", channel: int = 1, rtsp_path: str | None = None,
                 path_override: str | None = None, sub_stream: bool = False) -> StreamTarget:
    """Path precedence: explicit override > explicit non-default rtsp_path > brand template > '/'."""
    if path_override:
        path = path_override
    elif rtsp_path and rtsp_path != "/":
        path = rtsp_path
    else:
        path = default_path(manufacturer, device_type, channel, sub_stream)
    if not path.startswith("/"):
        path = "/" + path
    if any(c in path for c in " \r\n\t"):
        raise TargetRejected("Invalid stream path")
    if port is None:
        port = 554
    if not 1 <= port <= 65535:
        raise TargetRejected("Invalid port")
    return StreamTarget(host=host, port=port, tls=tls, path=path)


__all__ = ["StreamTarget", "TargetRejected", "build_target", "redact", "resolve_host", "normalize_brand"]
