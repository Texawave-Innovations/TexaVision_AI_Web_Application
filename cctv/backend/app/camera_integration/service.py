"""Resolve a camera's real stream (RTSP/RTSPS directly, or via ONVIF) and probe it. Used by the connection-test
API and by the runtime, so "test" and "live" always take exactly the same path."""
from __future__ import annotations

from dataclasses import dataclass

from . import onvif
from .probe import ProbeResult, probe_rtsp
from .source import StreamTarget, TargetRejected, build_target, redact, resolve_host

SUPPORTED_PROTOCOLS = ("rtsp", "onvif")


@dataclass
class ConnParams:
    host: str
    protocol: str = "rtsp"                 # rtsp | onvif
    rtsp_port: int = 554
    rtsp_tls: bool = False
    rtsp_path: str | None = "/"
    stream_url_path: str | None = None
    manufacturer: str | None = None
    device_type: str = "camera"            # camera | nvr | dvr
    channel: int = 1
    onvif_port: int = 80
    onvif_profile_token: str | None = None
    user: str | None = None
    password: str | None = None            # decrypted plaintext; lives only for the duration of the call


@dataclass
class Resolved:
    result: ProbeResult
    ip: str | None = None
    target: StreamTarget | None = None     # host = the validated, pinned IP
    onvif: dict | None = None              # non-secret device info + profiles when protocol == onvif
    profile_token: str | None = None


def _fail(code: str, msg: str, p: ConnParams) -> Resolved:
    return Resolved(ProbeResult(False, code, redact(msg, p.password, p.user)))


async def resolve_and_probe(p: ConnParams, timeout: float = 6.0) -> Resolved:
    if p.protocol not in SUPPORTED_PROTOCOLS:
        return _fail("UNSUPPORTED", f"Protocol '{p.protocol}' is not supported for registered cameras.", p)
    try:
        ip = await resolve_host(p.host)
    except TargetRejected as e:
        return _fail("REJECTED", str(e), p)

    port, tls, path, token, info_pub = p.rtsp_port, p.rtsp_tls, None, p.onvif_profile_token, None
    if p.protocol == "onvif":
        client = onvif.OnvifClient(ip, p.onvif_port, p.user, p.password, timeout=timeout)
        try:
            info = await client.get_info()
            if not info.profiles:
                return _fail("NO_PROFILE", "ONVIF device exposes no media profiles.", p)
            chosen = next((x for x in info.profiles if x.token == token), info.profiles[0])
            token = chosen.token
            uri_port, path = await client.get_stream_uri(info.media_xaddr, token)
            port = uri_port or port
            info_pub = {"manufacturer": info.manufacturer, "model": info.model, "firmware": info.firmware,
                        "serial": info.serial,
                        "profiles": [{"token": x.token, "name": x.name, "encoding": x.encoding,
                                      "width": x.width, "height": x.height} for x in info.profiles]}
        except onvif.OnvifError as e:
            return _fail(e.code, e.message, p)
    try:
        target = build_target(host=ip, port=port, tls=tls, manufacturer=p.manufacturer, device_type=p.device_type,
                              channel=p.channel, rtsp_path=path or p.rtsp_path, path_override=None if path else p.stream_url_path)
    except TargetRejected as e:
        return _fail("REJECTED", str(e), p)
    result = await probe_rtsp(target, ip, p.user, p.password, timeout=timeout)
    return Resolved(result, ip, target, info_pub, token)
