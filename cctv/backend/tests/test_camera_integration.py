"""Phase 4 camera integration tests. All device traffic is against SIMULATORS (in-process RTSP/RTSPS servers and an
ONVIF SOAP mock). These prove protocol handling, NOT compatibility with any specific manufacturer's hardware."""
import asyncio
import base64
import datetime
import hashlib
import re
import ssl

import httpx
import pytest

from app.camera_integration import onvif, probe, profiles
from app.camera_integration.source import (StreamTarget, TargetRejected, build_target, redact, resolve_host)

@pytest.fixture(autouse=True)
def _no_loopback_by_default(monkeypatch):
    monkeypatch.delenv("CAMERA_ALLOW_LOOPBACK", raising=False)


SDP = ("v=0\r\ns=sim\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n")


# ------------------------------------------------------------------ pure logic
def test_digest_matches_rfc2617_vector():
    ch = ('Digest realm="testrealm@host.com", qop="auth,auth-int", nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093", '
          'opaque="5ccc069c403ebaf9f0171e9517f40e41"')
    h = probe._digest_header("Mufasa", "Circle Of Life", "GET", "/dir/index.html", ch, cnonce="0a4f113b")
    assert 'response="6629fae49393a05397450978507c4ef1"' in h


def test_brand_templates_are_unverified_and_nvr_channels_work():
    assert all(not p.verified for p in profiles.PROFILES.values())
    assert profiles.default_path("Hikvision", "nvr", 3) == "/Streaming/Channels/301"
    assert profiles.default_path("Hikvision", "camera", 1, sub_stream=True) == "/Streaming/Channels/102"
    assert profiles.default_path("Dahua", "dvr", 4) == "/cam/realmonitor?channel=4&subtype=0"
    assert profiles.default_path("Reolink", "nvr", 2) == "/h264Preview_02_main"
    assert profiles.default_path("Unknown Corp") == "/"


def test_path_precedence_and_rtsps_url_and_redaction():
    t = build_target(host="10.0.0.5", port=322, tls=True, manufacturer="tapo", rtsp_path="/", path_override=None)
    assert t.safe_url() == "rtsps://10.0.0.5:322/stream1"
    t2 = build_target(host="10.0.0.5", port=554, manufacturer="tapo", rtsp_path="/custom", path_override="/ov?x=1")
    assert t2.path == "/ov?x=1"
    assert "p%40ss%3Aw" in t.url("admin", "p@ss:w") and "@10.0.0.5" in t.url("admin", "p@ss:w")
    assert t.safe_url().count("@") == 0
    assert "p@ss:w" not in redact("failed rtsp://admin:p%40ss%3Aw@h p@ss:w", "p@ss:w", "admin")


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::1", "bad host", "a/b", "u@h"])
async def test_ssrf_guard_rejects_dangerous_hosts(host):
    with pytest.raises(TargetRejected):
        await resolve_host(host)


async def test_private_lan_address_allowed_and_loopback_only_with_flag(monkeypatch):
    assert await resolve_host("192.168.1.50") == "192.168.1.50"
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    assert await resolve_host("127.0.0.1") == "127.0.0.1"


# ------------------------------------------------------------------ RTSP / RTSPS simulator
class RtspSim:
    """Tiny RTSP server. mode: open | digest | basic. Paths other than /live return 404."""

    def __init__(self, mode="open", user="admin", pwd="pw", tls=False):
        self.mode, self.user, self.pwd, self.tls = mode, user, pwd, tls
        self.server = None
        self.port = 0

    async def _handle(self, r, w):
        try:
            while True:
                head = await r.readuntil(b"\r\n\r\n")
                text = head.decode()
                line = text.split("\r\n")[0]
                hdr = {k.strip().lower(): v.strip() for k, v in (l.split(":", 1) for l in text.split("\r\n")[1:] if ":" in l)}
                cseq = hdr.get("cseq", "0")
                method, uri, _ = line.split(" ")

                def send(code, extra="", body=""):
                    w.write(f"RTSP/1.0 {code}\r\nCSeq: {cseq}\r\n{extra}Content-Length: {len(body)}\r\n\r\n{body}".encode())

                if not uri.endswith("/live"):
                    send("404 Not Found")
                elif self.mode != "open" and not self._authed(method, uri, hdr):
                    chal = ('WWW-Authenticate: Digest realm="sim", nonce="abc123"\r\n' if self.mode == "digest"
                            else 'WWW-Authenticate: Basic realm="sim"\r\n')
                    send("401 Unauthorized", chal)
                else:
                    send("200 OK", "Content-Type: application/sdp\r\n", SDP)
                await w.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            w.close()

    def _authed(self, method, uri, hdr):
        a = hdr.get("authorization", "")
        if self.mode == "basic":
            return a == "Basic " + base64.b64encode(f"{self.user}:{self.pwd}".encode()).decode()
        f = dict(re.findall(r'(\w+)="([^"]*)"', a))
        if f.get("username") != self.user:
            return False
        md5 = lambda s: hashlib.md5(s.encode()).hexdigest()  # noqa: E731 - independent re-implementation
        exp = md5(f"{md5(f'{self.user}:sim:{self.pwd}')}:abc123:{md5(f'{method}:{uri}')}")
        return f.get("response") == exp

    async def __aenter__(self):
        ctx = None
        if self.tls:
            ctx = _selfsigned_ctx()[0]
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0, ssl=ctx)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *a):
        self.server.close()
        await self.server.wait_closed()


def _selfsigned_ctx():
    import tempfile
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sim")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
    d = tempfile.mkdtemp()
    cp, kp = f"{d}/c.pem", f"{d}/k.pem"
    open(cp, "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(kp, "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                           serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cp, kp)
    return ctx, cert


async def _probe(sim, path="/live", user=None, pwd=None, tls=False):
    return await probe.probe_rtsp(StreamTarget("127.0.0.1", sim.port, tls, path), "127.0.0.1", user, pwd, timeout=3)


async def test_probe_open_stream_reports_video_codec():
    async with RtspSim("open") as s:
        r = await _probe(s)
    assert r.ok and r.code == "OK" and r.has_video and r.video_codec == "H264"


@pytest.mark.parametrize("mode", ["digest", "basic"])
async def test_probe_auth_success_missing_and_wrong(mode):
    async with RtspSim(mode, "admin", "pw") as s:
        assert (await _probe(s, user="admin", pwd="pw")).ok
        assert (await _probe(s)).code == "AUTH_FAILED"
        assert (await _probe(s, user="admin", pwd="WRONG")).code == "AUTH_FAILED"


async def test_probe_wrong_path_and_closed_port_and_non_rtsp():
    async with RtspSim("open") as s:
        assert (await _probe(s, path="/nope")).code == "NOT_FOUND"
        port = s.port
    r = await probe.probe_rtsp(StreamTarget("127.0.0.1", port, False, "/live"), "127.0.0.1", timeout=6)  # Windows reports RST on loopback after ~2s
    assert r.code == "UNREACHABLE"

    async def junk(r_, w):
        await r_.read(10)
        w.write(b"HTTP/1.1 200 OK\r\n\r\n")
        await w.drain()
        w.close()
    srv = await asyncio.start_server(junk, "127.0.0.1", 0)
    p = srv.sockets[0].getsockname()[1]
    try:
        assert (await probe.probe_rtsp(StreamTarget("127.0.0.1", p, False, "/live"), "127.0.0.1", timeout=2)).code == "BAD_RESPONSE"
    finally:
        srv.close()


async def test_probe_rtsps_returns_certificate_fingerprint():
    ctx, cert = _selfsigned_ctx()

    class S(RtspSim):
        async def __aenter__(self):
            self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0, ssl=ctx)
            self.port = self.server.sockets[0].getsockname()[1]
            return self
    from cryptography.hazmat.primitives import hashes
    async with S("open") as s:
        r = await _probe(s, tls=True)
    assert r.ok and r.tls_fingerprint == cert.fingerprint(hashes.SHA256()).hex().upper()


async def test_probe_result_never_contains_password():
    async with RtspSim("digest", "admin", "TopSecretPw") as s:
        r = await _probe(s, user="admin", pwd="TopSecretPw")
        bad = await _probe(s, user="admin", pwd="TopSecretPw2")
    assert "TopSecretPw" not in str(r.public()) and "TopSecretPw" not in str(bad.public())


# ------------------------------------------------------------------ ONVIF simulator (httpx MockTransport)
def _onvif_transport(user="admin", pwd="pw", skew=0, rtsp_uri="rtsp://10.9.9.9:8554/onvif/profile1?token=x"):
    def verify(xml: str) -> bool:
        m = re.search(r"<wsse:Username>(.*?)</wsse:Username>.*?<wsse:Password[^>]*>(.*?)</wsse:Password>.*?"
                      r"<wsse:Nonce[^>]*>(.*?)</wsse:Nonce>\s*<wsu:Created>(.*?)</wsu:Created>", xml, re.S)
        if not m or m.group(1) != user:
            return False
        exp = base64.b64encode(hashlib.sha1(base64.b64decode(m.group(3)) + m.group(4).encode() + pwd.encode()).digest()).decode()
        created = datetime.datetime.strptime(m.group(4), "%Y-%m-%dT%H:%M:%S.000Z").replace(tzinfo=datetime.timezone.utc)
        device_now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=skew)
        return m.group(2) == exp and abs((created - device_now).total_seconds()) < 5   # strict clock check, like real cameras

    def wrap(body):
        return httpx.Response(200, content=(
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
            'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" xmlns:tt="http://www.onvif.org/ver10/schema">'
            f'<s:Body>{body}</s:Body></s:Envelope>').encode())

    def handler(req: httpx.Request):
        xml = req.content.decode()
        if "GetSystemDateAndTime" in xml:
            d = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=skew)
            return wrap(f"<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:UTCDateTime><tt:Time><tt:Hour>{d.hour}</tt:Hour>"
                        f"<tt:Minute>{d.minute}</tt:Minute><tt:Second>{d.second}</tt:Second></tt:Time><tt:Date><tt:Year>{d.year}</tt:Year>"
                        f"<tt:Month>{d.month}</tt:Month><tt:Day>{d.day}</tt:Day></tt:Date></tt:UTCDateTime></tds:SystemDateAndTime>"
                        "</tds:GetSystemDateAndTimeResponse>")
        if not verify(xml):
            return httpx.Response(400, content=b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><s:Fault>'
                                                b'<s:Code><s:Subcode><s:Value>ter:NotAuthorized</s:Value></s:Subcode></s:Code></s:Fault></s:Body></s:Envelope>')
        if "GetDeviceInformation" in xml:
            return wrap("<tds:GetDeviceInformationResponse><tds:Manufacturer>SimCorp</tds:Manufacturer><tds:Model>SIM-1</tds:Model>"
                        "<tds:FirmwareVersion>1.0</tds:FirmwareVersion><tds:SerialNumber>S123</tds:SerialNumber></tds:GetDeviceInformationResponse>")
        if "GetCapabilities" in xml:   # device advertises an INTERNAL host; client must keep using the configured one
            return wrap("<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media><tt:XAddr>http://10.9.9.9:80/onvif/media</tt:XAddr>"
                        "</tt:Media></tds:Capabilities></tds:GetCapabilitiesResponse>")
        if "GetProfiles" in xml:
            return wrap('<trt:GetProfilesResponse><trt:Profiles token="profile1"><tt:Name>main</tt:Name><tt:VideoEncoderConfiguration>'
                        '<tt:Encoding>H264</tt:Encoding><tt:Resolution><tt:Width>1920</tt:Width><tt:Height>1080</tt:Height></tt:Resolution>'
                        '</tt:VideoEncoderConfiguration></trt:Profiles></trt:GetProfilesResponse>')
        if "GetStreamUri" in xml:
            return wrap(f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>{rtsp_uri}</tt:Uri></trt:MediaUri></trt:GetStreamUriResponse>")
        return httpx.Response(500)
    return httpx.MockTransport(handler), None


async def test_onvif_full_flow_with_clock_skew_and_host_pinning():
    tr, _ = _onvif_transport(skew=-3600)        # camera clock one hour behind: WS-Security would fail without sync
    c = onvif.OnvifClient("192.168.1.20", 80, "admin", "pw", transport=tr)
    info = await c.get_info()
    assert (info.manufacturer, info.model, info.serial) == ("SimCorp", "SIM-1", "S123")
    assert info.media_xaddr == "http://192.168.1.20:80/onvif/media"      # internal host from device was NOT used
    assert info.profiles[0].token == "profile1" and info.profiles[0].width == 1920
    port, path = await c.get_stream_uri(info.media_xaddr, "profile1")
    assert (port, path) == (8554, "/onvif/profile1?token=x")             # host discarded, path+query kept


async def test_onvif_wrong_password_is_auth_failed():
    tr, _ = _onvif_transport()
    c = onvif.OnvifClient("192.168.1.20", 80, "admin", "WRONG", transport=tr)
    with pytest.raises(onvif.OnvifError) as e:
        await c.get_info()
    assert e.value.code == "AUTH_FAILED" and "WRONG" not in e.value.message


async def test_onvif_rejects_xml_entity_bomb_and_non_rtsp_uri():
    bomb = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><s:Envelope '
            b'xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>&b;</s:Body></s:Envelope>')
    c = onvif.OnvifClient("192.168.1.20", 80, None, None, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=bomb)))
    with pytest.raises(onvif.OnvifError) as e:
        await c._post("http://192.168.1.20/x", "<a/>", auth=False)
    assert e.value.code == "BAD_RESPONSE"
    tr, _ = _onvif_transport(rtsp_uri="http://evil/x")
    c2 = onvif.OnvifClient("192.168.1.20", 80, "admin", "pw", transport=tr)
    with pytest.raises(onvif.OnvifError):
        await c2.get_stream_uri("http://192.168.1.20/onvif/media", "profile1")


def test_ws_discovery_probe_match_parsing():
    xml = (b'<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
           b'<e:Body><d:ProbeMatches><d:ProbeMatch><d:Scopes>onvif://www.onvif.org/name/Front%20Door onvif://www.onvif.org/hardware/X1 '
           b'onvif://www.onvif.org/location/hall</d:Scopes><d:XAddrs>http://192.168.1.7:8080/onvif/device_service</d:XAddrs>'
           b'</d:ProbeMatch></d:ProbeMatches></e:Body></e:Envelope>')
    m = onvif.parse_probe_match(xml, "192.168.1.7")
    assert m["name"] == "Front Door" and m["hardware"] == "X1" and m["onvif_port"] == 8080
    assert onvif.parse_probe_match(b"<not-xml", "1.1.1.1") is None
