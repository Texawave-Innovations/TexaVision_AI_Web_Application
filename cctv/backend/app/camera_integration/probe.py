"""Connection test for RTSP / RTSPS devices: TCP reachability + a real RTSP DESCRIBE with Basic/Digest auth.

Returns a structured, credential-free result. Works against any standards-based RTSP server.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import ssl
import time
from dataclasses import asdict, dataclass
from base64 import b64encode

from .source import StreamTarget, redact


@dataclass
class ProbeResult:
    ok: bool
    code: str            # OK | UNREACHABLE | TIMEOUT | AUTH_FAILED | NOT_FOUND | TLS_ERROR | BAD_RESPONSE
    message: str
    latency_ms: int | None = None
    has_video: bool | None = None
    video_codec: str | None = None
    tls_fingerprint: str | None = None   # sha256 of the server cert (for MediaMTX sourceFingerprint)
    auth_scheme: str | None = None

    def public(self) -> dict:
        return asdict(self)


def _md5(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()  # noqa: S324 - RFC 2617 digest auth mandates MD5


def _digest_header(user: str, pwd: str, method: str, uri: str, challenge: str, cnonce: str | None = None) -> str:
    f = dict(re.findall(r'(\w+)="?([^",]*)"?', challenge))
    realm, nonce = f.get("realm", ""), f.get("nonce", "")
    ha1, ha2 = _md5(f"{user}:{realm}:{pwd}"), _md5(f"{method}:{uri}")
    if "auth" in f.get("qop", ""):
        nc, cnonce = "00000001", cnonce or _md5(str(time.time()))[:16]
        resp = _md5(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
        extra = f', qop=auth, nc={nc}, cnonce="{cnonce}"'
    else:
        resp, extra = _md5(f"{ha1}:{nonce}:{ha2}"), ""
    opaque = f', opaque="{f["opaque"]}"' if "opaque" in f else ""
    return (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{resp}"'
            f'{extra}{opaque}')


async def _exchange(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, request: str) -> tuple[int, dict, str]:
    writer.write(request.encode())
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    lines = head.decode(errors="replace").split("\r\n")
    m = re.match(r"RTSP/\d\.\d\s+(\d{3})", lines[0])
    if not m:
        raise ValueError("not an RTSP response")
    headers: dict[str, str] = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    body = b""
    n = int(headers.get("content-length", "0") or 0)
    if 0 < n <= 65536:
        body = await reader.readexactly(n)
    return int(m.group(1)), headers, body.decode(errors="replace")


def _challenge(headers: dict) -> tuple[str | None, str]:
    h = headers.get("www-authenticate", "")
    if h.lower().startswith("digest"):
        return "digest", h
    if h.lower().startswith("basic"):
        return "basic", h
    return None, h


async def probe_rtsp(target: StreamTarget, ip: str, user: str | None = None, password: str | None = None,
                     timeout: float = 6.0) -> ProbeResult:
    """`ip` must already be validated/resolved (resolve_host). `target.host` is used for the Host/URI only."""
    t0 = time.monotonic()
    ctx = None
    if target.tls:  # cameras use self-signed certs; we pin by fingerprint instead of trusting a CA
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, target.port, ssl=ctx, server_hostname=target.host if ctx else None), timeout)
    except asyncio.TimeoutError:
        return ProbeResult(False, "TIMEOUT", "Connection timed out (device off, wrong IP/port, or firewall).")
    except ssl.SSLError:
        return ProbeResult(False, "TLS_ERROR", "TLS handshake failed (is this port really RTSPS?).")
    except OSError:
        return ProbeResult(False, "UNREACHABLE", f"Cannot connect to port {target.port} (closed or host unreachable).")

    fp = None
    try:
        if target.tls:
            der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
            fp = hashlib.sha256(der).hexdigest().upper() if der else None
        uri = target.safe_url()
        cseq = 1

        def req(extra: str = "") -> str:
            nonlocal cseq
            r = (f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: {cseq}\r\nAccept: application/sdp\r\n"
                 f"User-Agent: TexaVision-Probe\r\n{extra}\r\n")
            cseq += 1
            return r

        status, headers, body = await asyncio.wait_for(_exchange(reader, writer, req()), timeout)
        scheme = None
        if status == 401:
            scheme, ch = _challenge(headers)
            if not user or scheme is None:
                return ProbeResult(False, "AUTH_FAILED", "Camera requires credentials.", auth_scheme=scheme,
                                   tls_fingerprint=fp)
            if scheme == "digest":
                auth = _digest_header(user, password or "", "DESCRIBE", uri, ch)
            else:
                auth = "Basic " + b64encode(f"{user}:{password or ''}".encode()).decode()
            status, headers, body = await asyncio.wait_for(
                _exchange(reader, writer, req(f"Authorization: {auth}\r\n")), timeout)
        ms = int((time.monotonic() - t0) * 1000)
        if status in (401, 403):
            return ProbeResult(False, "AUTH_FAILED", "Credentials were rejected by the camera.", ms,
                               auth_scheme=scheme, tls_fingerprint=fp)
        if status == 404:
            return ProbeResult(False, "NOT_FOUND", "Stream path not found on the device (check path/channel).", ms,
                               tls_fingerprint=fp)
        if status == 400:
            return ProbeResult(False, "BAD_RESPONSE", "Device rejected the request (status 400): usually a wrong stream path.",
                               ms, tls_fingerprint=fp)
        if status != 200:
            return ProbeResult(False, "BAD_RESPONSE", f"Unexpected RTSP status {status}.", ms, tls_fingerprint=fp)
        video = re.search(r"m=video .*", body)
        codec = None
        cm = re.search(r"a=rtpmap:\d+\s+([A-Za-z0-9\-]+)/", body[video.start():] if video else "")
        if cm:
            codec = cm.group(1).upper()
        return ProbeResult(True, "OK", "Stream is reachable and authenticated." if user else "Stream is reachable.",
                           ms, has_video=bool(video), video_codec=codec, tls_fingerprint=fp, auth_scheme=scheme)
    except asyncio.TimeoutError:
        return ProbeResult(False, "TIMEOUT", "Device did not answer the RTSP request in time.", tls_fingerprint=fp)
    except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
        return ProbeResult(False, "BAD_RESPONSE", "The device did not speak RTSP on this port.", tls_fingerprint=fp)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass


def sanitize_error(text: str, user: str | None, password: str | None) -> str:
    return redact(text, password, user)[:500]
