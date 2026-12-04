"""Video authorization E2E against a RUNNING stack with a REAL linked camera (cam1) and the REAL MediaMTX: proves that playback is
authorized at MediaMTX itself and that the Local dashboard plays video through the authenticated flow.
Env: E2E_BASE_URL, REAL_CAM_ADMIN_EMAIL + REAL_CAM_ADMIN_PASSWORD (an organization admin whose organization owns cam1).
Creates one NEW throw-away tenant (example.com); deletes nothing."""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import json, uuid, socket
from urllib.parse import urlparse
import httpx
from playwright.sync_api import sync_playwright
from app.core import media

UI = os.environ.get("E2E_BASE_URL", "http://localhost:8000")
IP = urlparse(UI).hostname
WHEP = f"http://{IP}:8889"
PW = os.environ["REAL_CAM_ADMIN_PASSWORD"]
ADMIN = os.environ["REAL_CAM_ADMIN_EMAIL"]
api = httpx.Client(base_url=UI, timeout=60)
res = []


def check(n, ok, x=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + n + (f"  [{x}]" if x else ""), flush=True)


def tok(email, pw=PW):
    r = api.post("/api/v1/auth/login", json={"email": email, "password": pw}); r.raise_for_status()
    return r.json()


A = tok(ADMIN)                      # org that owns cam1
HA = {"Authorization": f"Bearer {A['access_token']}"}
tag = uuid.uuid4().hex[:8]
rb = api.post("/api/v1/auth/register", json={"company_name": f"Other Tenant {tag}", "full_name": "Other", "email": f"other-{tag}@example.com", "password": PW}).json()
HB = {"Authorization": f"Bearer {rb['access_token']}"}

# ---- HTTP-level checks (no browser)
check("legacy list needs a token", api.get("/api/cameras").status_code == 401)
check("legacy stream needs a token", api.get("/api/cameras/cam1/stream").status_code == 401)
check("other tenant sees no cameras and gets 404 for cam1", api.get("/api/cameras", headers=HB).json() == [] and api.get("/api/cameras/cam1/stream", headers=HB).status_code == 404)
s = api.get("/api/cameras/cam1/stream", headers=HA).json()
check("owner tenant gets a playback token for cam1 while LIVE", s["available"] and s["token"] and s["whep_url"].endswith("/cam1/whep"), s["whep_url"] if s.get("whep_url") else "")
uid = A["user"]["id"]; org = A["organization_id"]
expired = media.issue_token(uid, org, "cam1", ttl=-5)
wrong_path = media.issue_token(uid, org, "cam2")
sock = socket.socket(); sock.settimeout(3)
try:
    sock.connect((IP, 8554)); rtsp_lan = True
except OSError:
    rtsp_lan = False
sock.close()
check("RTSP port 8554 is NOT reachable from the LAN address", not rtsp_lan)

with sync_playwright() as p:
    b = p.chromium.launch(channel=os.environ.get("E2E_BROWSER_CHANNEL", "chrome"), headless=True)
    ctx = b.new_context(viewport={"width": 1366, "height": 850})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # ---- direct WHEP attempts from the browser, straight at MediaMTX (this is what an attacker on the LAN would do)
    page.goto(UI + "/")
    page.wait_for_selector(".topbar")
    probe = """async ([url, token]) => {
        const pc = new RTCPeerConnection({iceServers: []}); pc.addTransceiver('video', {direction: 'recvonly'});
        const offer = await pc.createOffer(); await pc.setLocalDescription(offer);
        await new Promise(r => { if (pc.iceGatheringState === 'complete') return r(); const t = setTimeout(r, 1500); pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); r() } } });
        const h = {'Content-Type': 'application/sdp'}; if (token) h.Authorization = 'Bearer ' + token;
        const r = await fetch(url, {method: 'POST', headers: h, body: pc.localDescription.sdp});
        pc.close(); return r.status; }"""
    code = lambda url, t=None: page.evaluate(probe, [url, t])
    check("MediaMTX: WHEP with NO token is refused (401)", code(f"{WHEP}/cam1/whep") == 401)
    check("MediaMTX: garbage token refused", code(f"{WHEP}/cam1/whep", "not-a-token") == 401)
    check("MediaMTX: expired token refused", code(f"{WHEP}/cam1/whep", expired) == 401)
    check("MediaMTX: token for another path (cam2) cannot open cam1", code(f"{WHEP}/cam1/whep", wrong_path) == 401)
    check("MediaMTX: a normal API access token is not accepted as a media token", code(f"{WHEP}/cam1/whep", A["access_token"]) == 401)
    check("MediaMTX: WHIP publish to cam1 from the LAN is refused", page.evaluate("""async (u) => (await fetch(u, {method:'POST', headers:{'Content-Type':'application/sdp'}, body:'v=0'})).status""", f"{WHEP}/cam1/whip") == 401)
    check("MediaMTX: the built-in HTML player page needs auth too", page.evaluate("async (u) => (await fetch(u)).status", f"{WHEP}/cam1/") == 401)
    ok = code(f"{WHEP}/cam1/whep", s["token"])
    check("MediaMTX: a valid short-lived token opens cam1 (201 answer)", ok == 201, str(ok))

    # ---- original dashboard: sign-in required, then the live video plays through the authenticated flow
    page.goto(UI + "/#/local"); page.wait_for_selector("form.auth")
    check("Local dashboard asks for sign-in first", page.locator("form.auth").count() == 1 and page.locator("video").count() == 0)
    page.fill('input[type=email]', ADMIN); page.fill('input[type=password]', PW); page.click('button[type=submit]')
    page.wait_for_selector("video", timeout=15000)
    page.wait_for_function("() => { const v = document.querySelector('video'); return v && v.videoWidth > 0 && v.currentTime > 0.5 }", timeout=30000)
    w = page.evaluate("() => { const v = document.querySelector('video'); return [v.videoWidth, v.videoHeight] }")
    t1 = page.evaluate("() => document.querySelector('video').currentTime"); page.wait_for_timeout(2000)
    t2 = page.evaluate("() => document.querySelector('video').currentTime")
    check("Local dashboard plays REAL cam1 video through authenticated WebRTC", w[0] > 0 and t2 > t1, f"{w[0]}x{w[1]}, t {t1:.1f}->{t2:.1f}")
    check("only the organization's own camera tile is shown (cam1, not cam2)", page.locator("video").count() == 1)

    # ---- other tenant sees an explanatory empty state and no video
    ctx2 = b.new_context(viewport={"width": 1366, "height": 850}); p2 = ctx2.new_page()
    p2.goto(UI + "/#/local"); p2.wait_for_selector("form.auth")
    p2.fill('input[type=email]', f"other-{tag}@example.com"); p2.fill('input[type=password]', PW); p2.click('button[type=submit]')
    p2.wait_for_selector("text=No cameras are assigned", timeout=15000)
    check("other tenant: no cameras, no video on the local dashboard", p2.locator("video").count() == 0)

    # ---- account pages: forgot password UI + change password through the browser
    p3 = b.new_context().new_page()
    p3.goto(UI + "/#/dashboard"); p3.wait_for_selector("form.auth")
    p3.click("text=Forgot your password?"); p3.fill('input[type=email]', f"nobody-{tag}@example.com"); p3.click('button:has-text("E-mail me a reset link")')
    p3.wait_for_selector("text=If an account exists")
    check("forgot-password UI shows the neutral confirmation", True)
    p3.goto(UI + "/#/reset-password?token=" + "x" * 43); p3.wait_for_selector("form[aria-label='Reset password']")
    p3.fill("form[aria-label='Reset password'] input >> nth=0", "Fresh-Password-123!"); p3.fill("form[aria-label='Reset password'] input >> nth=1", "Fresh-Password-123!")
    p3.click('button:has-text("Set new password")'); p3.wait_for_selector("form[aria-label='Reset password'] [role=alert]")
    check("reset page rejects an invalid token with a clear message", "invalid or has expired" in p3.inner_text("form[aria-label='Reset password']"))
    check("no uncaught browser errors", not errors, "; ".join(errors[:3]))
    b.close()

# change password through the API for the throwaway tenant, then confirm the old access token is dead
r = api.post("/api/v1/auth/change-password", headers=HB, json={"current_password": PW, "new_password": "Changed-Pass-2026!"})
check("change-password works and ends the old access token", r.status_code == 200 and api.get("/api/v1/auth/me", headers=HB).status_code == 401)
print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
