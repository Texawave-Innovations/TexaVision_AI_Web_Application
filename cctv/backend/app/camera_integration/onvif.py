"""Minimal ONVIF client (Profile S style) over plain SOAP/HTTP: no paid or heavy dependencies.

Implements: GetSystemDateAndTime (clock skew), GetDeviceInformation, GetCapabilities (media XAddr),
GetProfiles, GetStreamUri, plus WS-Discovery. XML from devices is parsed with defusedxml (untrusted input).
The returned stream URI's HOST is ignored by callers (the configured host is used) so a malicious device cannot
point the server at an internal address.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import socket
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

import defusedxml.ElementTree as ET
import httpx

NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
    "wsse": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd",
    "wsu": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd",
}


class OnvifError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message  # codes: UNREACHABLE AUTH_FAILED BAD_RESPONSE NO_PROFILE


@dataclass
class OnvifProfile:
    token: str
    name: str
    encoding: str | None = None
    width: int | None = None
    height: int | None = None


@dataclass
class OnvifInfo:
    manufacturer: str = ""
    model: str = ""
    firmware: str = ""
    serial: str = ""
    media_xaddr: str | None = None
    profiles: list[OnvifProfile] = field(default_factory=list)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def security_header(user: str, password: str, skew_seconds: float = 0.0, nonce: bytes | None = None,
                    now: datetime | None = None) -> str:
    """WS-Security UsernameToken with PasswordDigest = Base64(SHA1(nonce + created + password))."""
    nonce = nonce or os.urandom(16)
    created = ((now or datetime.now(timezone.utc)).timestamp() + skew_seconds)
    created_s = datetime.fromtimestamp(created, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    digest = base64.b64encode(hashlib.sha1(nonce + created_s.encode() + password.encode()).digest()).decode()  # noqa: S324
    return (f'<wsse:Security s:mustUnderstand="1" xmlns:wsse="{NS["wsse"]}" xmlns:wsu="{NS["wsu"]}">'
            f'<wsse:UsernameToken><wsse:Username>{_esc(user)}</wsse:Username>'
            f'<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{digest}</wsse:Password>'
            f'<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f'<wsu:Created>{created_s}</wsu:Created></wsse:UsernameToken></wsse:Security>')


def envelope(body: str, header: str = "") -> str:
    h = f"<s:Header>{header}</s:Header>" if header else ""
    return f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{NS["s"]}">{h}<s:Body>{body}</s:Body></s:Envelope>'


class OnvifClient:
    def __init__(self, ip: str, port: int, user: str | None, password: str | None, timeout: float = 6.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base = f"http://{ip}:{port}"
        self.user, self.password, self.timeout = user, password, timeout
        self._transport = transport
        self.skew = 0.0

    async def _post(self, url: str, body: str, auth: bool = True) -> ET.Element:
        hdr = security_header(self.user, self.password or "", self.skew) if (auth and self.user) else ""
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as c:
                r = await c.post(url, content=envelope(body, hdr).encode(),
                                 headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        except httpx.TimeoutException as e:
            raise OnvifError("UNREACHABLE", "ONVIF service timed out") from e
        except httpx.HTTPError as e:
            raise OnvifError("UNREACHABLE", "ONVIF service is not reachable on this port") from e
        if r.status_code in (401, 403):
            raise OnvifError("AUTH_FAILED", "ONVIF credentials were rejected")
        try:
            root = ET.fromstring(r.content)
        except Exception as e:  # noqa: BLE001 - includes defusedxml security exceptions
            raise OnvifError("BAD_RESPONSE", "Device returned invalid or unsafe XML") from e
        fault = root.find(".//s:Fault", NS)
        if fault is not None:
            text = " ".join(t.text or "" for t in fault.iter() if t.text).lower()
            if "notauthorized" in text or "sender not authorized" in text or "authfailed" in text:
                raise OnvifError("AUTH_FAILED", "ONVIF credentials were rejected")
            raise OnvifError("BAD_RESPONSE", "ONVIF device returned a fault")
        if r.status_code >= 400:
            raise OnvifError("BAD_RESPONSE", f"ONVIF HTTP {r.status_code}")
        return root

    async def sync_clock(self) -> None:
        """Cameras reject WS-Security tokens whose timestamp drifts; measure the device clock offset."""
        try:
            root = await self._post(f"{self.base}/onvif/device_service",
                                    f'<tds:GetSystemDateAndTime xmlns:tds="{NS["tds"]}"/>', auth=False)
            u = root.find(".//tt:UTCDateTime", NS)
            if u is None:
                return
            g = lambda p: int(u.find(f".//tt:{p}", NS).text)  # noqa: E731
            dev = datetime(g("Year"), g("Month"), g("Day"), g("Hour"), g("Minute"), g("Second"), tzinfo=timezone.utc)
            self.skew = dev.timestamp() - time.time()
        except (OnvifError, AttributeError, TypeError, ValueError):
            self.skew = 0.0

    async def get_info(self) -> OnvifInfo:
        await self.sync_clock()
        dev = f"{self.base}/onvif/device_service"
        info = OnvifInfo()
        root = await self._post(dev, f'<tds:GetDeviceInformation xmlns:tds="{NS["tds"]}"/>')
        for tag, attr in (("Manufacturer", "manufacturer"), ("Model", "model"), ("FirmwareVersion", "firmware"),
                          ("SerialNumber", "serial")):
            el = root.find(f".//tds:{tag}", NS)
            setattr(info, attr, (el.text or "").strip() if el is not None else "")
        caps = await self._post(dev, f'<tds:GetCapabilities xmlns:tds="{NS["tds"]}"><tds:Category>Media</tds:Category></tds:GetCapabilities>')
        x = caps.find(".//tt:Media/tt:XAddr", NS)
        info.media_xaddr = self._local_xaddr(x.text) if x is not None and x.text else f"{self.base}/onvif/media_service"
        prof = await self._post(info.media_xaddr, f'<trt:GetProfiles xmlns:trt="{NS["trt"]}"/>')
        for p in prof.findall(".//trt:Profiles", NS):
            v = p.find("tt:VideoEncoderConfiguration", NS)
            enc = v.find("tt:Encoding", NS).text if v is not None and v.find("tt:Encoding", NS) is not None else None
            w = v.find("tt:Resolution/tt:Width", NS) if v is not None else None
            h = v.find("tt:Resolution/tt:Height", NS) if v is not None else None
            nm = p.find("tt:Name", NS)
            info.profiles.append(OnvifProfile(p.get("token", ""), nm.text if nm is not None else "", enc,
                                              int(w.text) if w is not None else None,
                                              int(h.text) if h is not None else None))
        return info

    def _local_xaddr(self, xaddr: str) -> str:
        """Keep the device's service path but always talk to the host:port we were told to use (no SSRF via XAddr)."""
        sp = urlsplit(xaddr)
        return f"{self.base}{sp.path or '/'}"

    async def get_stream_uri(self, media_xaddr: str, profile_token: str) -> tuple[int | None, str]:
        """Returns (rtsp_port, path_with_query). The host in the device's reply is intentionally discarded."""
        body = (f'<trt:GetStreamUri xmlns:trt="{NS["trt"]}" xmlns:tt="{NS["tt"]}"><trt:StreamSetup>'
                f'<tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>'
                f'</trt:StreamSetup><trt:ProfileToken>{_esc(profile_token)}</trt:ProfileToken></trt:GetStreamUri>')
        root = await self._post(media_xaddr, body)
        u = root.find(".//tt:Uri", NS)
        if u is None or not u.text:
            raise OnvifError("NO_PROFILE", "Device returned no stream URI for that profile")
        sp = urlsplit(u.text.strip())
        if sp.scheme not in ("rtsp", "rtsps"):
            raise OnvifError("BAD_RESPONSE", "Device returned a non-RTSP stream URI")
        path = (sp.path or "/") + (f"?{sp.query}" if sp.query else "")
        return sp.port, path


# ---------------------------------------------------------------- WS-Discovery
WSD_ADDR, WSD_PORT = "239.255.255.250", 3702


def _probe_message() -> bytes:
    return (f'<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            f'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
            f'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>'
            f'<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
            f'<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header><e:Body><d:Probe>'
            f'<d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>').encode()


def parse_probe_match(data: bytes, source_ip: str) -> dict | None:
    try:
        root = ET.fromstring(data)
    except Exception:  # noqa: BLE001
        return None
    d = "{http://schemas.xmlsoap.org/ws/2005/04/discovery}"
    m = root.find(f".//{d}ProbeMatch")
    if m is None:
        return None
    xaddrs = (m.findtext(f"{d}XAddrs") or "").split()
    scopes = (m.findtext(f"{d}Scopes") or "").split()

    def scope(prefix: str) -> str | None:
        for s in scopes:
            if s.lower().startswith(f"onvif://www.onvif.org/{prefix}/"):
                return s.rsplit("/", 1)[-1].replace("%20", " ")
        return None

    port = None
    for x in xaddrs:
        try:
            port = urlsplit(x).port or 80
            break
        except ValueError:
            continue
    return {"ip": source_ip, "onvif_port": port or 80, "name": scope("name"), "hardware": scope("hardware"),
            "location": scope("location"), "xaddrs": xaddrs}


def _discover_blocking(timeout: float, bind_ip: str | None) -> list[dict]:
    found: dict[str, dict] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        if bind_ip:
            s.bind((bind_ip, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind_ip))
        s.settimeout(0.5)
        for _ in range(2):  # UDP is lossy: send twice
            s.sendto(_probe_message(), (WSD_ADDR, WSD_PORT))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, (ip, _port) = s.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            item = parse_probe_match(data, ip)
            if item:
                found[ip] = item
    finally:
        s.close()
    return list(found.values())


async def discover(timeout: float = 3.0, bind_ip: str | None = None) -> list[dict]:
    """WS-Discovery on the server's own LAN segment (multicast does not cross routers)."""
    return await asyncio.get_running_loop().run_in_executor(None, _discover_blocking, timeout, bind_ip)
