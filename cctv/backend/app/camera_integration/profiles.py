"""Manufacturer stream-path templates for RTSP/NVR/DVR devices.

HONESTY RULE: every profile below is an UNTESTED TEMPLATE (`verified=False`) taken from the vendors' commonly
documented RTSP URL conventions. A brand may only be flagged `verified=True` after a successful test against real
hardware (record the evidence in docs/SAAS_IMPLEMENTATION_STATUS.md). Until then the UI/API must say "template".
The generic profile works for any standards-based RTSP/RTSPS or ONVIF device.

Placeholders: {ch} = channel number, {ch2} = zero-padded channel (01), {sub} = 0 main stream / 1 sub stream.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BrandProfile:
    key: str
    label: str
    port: int
    main_path: str
    sub_path: str
    nvr_main_path: str | None = None  # channel-addressed path when the device is an NVR/DVR
    nvr_sub_path: str | None = None
    verified: bool = False             # True only after a real-hardware test, with evidence in the status doc


PROFILES: dict[str, BrandProfile] = {p.key: p for p in (
    BrandProfile("generic", "Generic RTSP / ONVIF", 554, "/", "/"),
    BrandProfile("hikvision", "Hikvision (template)", 554, "/Streaming/Channels/101", "/Streaming/Channels/102",
                 "/Streaming/Channels/{ch}01", "/Streaming/Channels/{ch}02"),
    BrandProfile("dahua", "Dahua / Amcrest (template)", 554, "/cam/realmonitor?channel=1&subtype=0",
                 "/cam/realmonitor?channel=1&subtype=1", "/cam/realmonitor?channel={ch}&subtype=0",
                 "/cam/realmonitor?channel={ch}&subtype=1"),
    BrandProfile("tapo", "TP-Link Tapo / VIGI (template)", 554, "/stream1", "/stream2"),
    BrandProfile("reolink", "Reolink (template)", 554, "/h264Preview_01_main", "/h264Preview_01_sub",
                 "/h264Preview_{ch2}_main", "/h264Preview_{ch2}_sub"),
    BrandProfile("axis", "Axis (template)", 554, "/axis-media/media.amp", "/axis-media/media.amp?resolution=640x480"),
)}


def normalize_brand(manufacturer: str | None) -> str:
    """Map free-text manufacturer to a profile key; unknown -> generic."""
    m = (manufacturer or "").strip().lower()
    for key, aliases in (("hikvision", ("hikvision", "hik")), ("dahua", ("dahua", "amcrest", "lorex")),
                         ("tapo", ("tapo", "tp-link", "tplink", "vigi")), ("reolink", ("reolink",)), ("axis", ("axis",))):
        if any(a in m for a in aliases):
            return key
    return "generic"


def default_path(manufacturer: str | None, device_type: str = "camera", channel: int = 1, sub_stream: bool = False) -> str:
    p = PROFILES[normalize_brand(manufacturer)]
    if device_type in ("nvr", "dvr") and (p.nvr_sub_path if sub_stream else p.nvr_main_path):
        tpl = p.nvr_sub_path if sub_stream else p.nvr_main_path
    else:
        tpl = p.sub_path if sub_stream else p.main_path
    return tpl.format(ch=channel, ch2=f"{channel:02d}")


def catalog() -> list[dict]:
    return [{"key": p.key, "label": p.label, "default_port": p.port, "verified": p.verified,
             "supports_nvr_channels": p.nvr_main_path is not None} for p in PROFILES.values()]
