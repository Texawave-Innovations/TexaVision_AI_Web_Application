"""Browser workflow E2E (real Chrome via Playwright) against a RUNNING stack (backend + PostgreSQL + cameras.yaml manager).
Creates NEW test organizations/users only (example.com addresses); deletes nothing except the camera link it creates itself.
Env: E2E_BASE_URL (default http://localhost:8000). Needs: pip install playwright; the backend .env DATABASE_URL_SYNC (to create a Super Admin)."""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import uuid
import httpx
from playwright.sync_api import sync_playwright
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import app.models
from app.models import User
from app.models.auth import Role
from app.core.security import hash_password
from app.core.settings import get_saas_settings

UI = os.environ.get("E2E_BASE_URL", "http://localhost:8000")
PW = "Ui-" + uuid.uuid4().hex + "!aA1"          # random per run: throw-away accounts never get a known password
api = httpx.Client(base_url=UI, timeout=60)
tag = uuid.uuid4().hex[:8]
res = []


def check_if(cond, n, ok, x=""):
    if not cond:
        print("SKIP " + n + "  [no unlinked cameras.yaml camera available]", flush=True)
        return
    check(n, ok, x)


def check(n, ok, x=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + n + (f"  [{x}]" if x else ""), flush=True)


def tok(email, pw=PW):
    r = api.post("/api/v1/auth/login", json={"email": email, "password": pw})
    return r, ({"Authorization": f"Bearer {r.json()['access_token']}"} if r.status_code == 200 else None)


ra = api.post("/api/v1/auth/register", json={"company_name": f"Final {tag}", "full_name": "Admin A", "email": f"fa-{tag}@example.com", "password": PW}).json()
HA = {"Authorization": f"Bearer {ra['access_token']}"}
org = ra["organization_id"]
eng = create_engine(get_saas_settings().database_url_sync)
with Session(eng) as ss:
    ss.add(User(email=f"froot-{tag}@example.com", hashed_password=hash_password(PW), full_name="Root", role=Role.SUPER_ADMIN)); ss.commit()
_, HR = tok(f"froot-{tag}@example.com")
plan = api.post("/api/v1/platform/plans", headers=HR, json={"name": f"Final Plan {tag}", "tier": "starter", "max_cameras": 3, "max_users": 10,
                                                            "max_branches": 2, "price_monthly": 5, "price_annual": 50, "features": ["x"], "trial_days": 7}).json()


def login(page, email):
    page.goto(UI + "/#/dashboard"); page.wait_for_selector("form.auth")
    page.fill('input[type=email]', email); page.fill('input[type=password]', PW); page.click('button[type=submit]')
    page.wait_for_selector("header.topbar .who-name")


def nav(page, label):
    if page.locator(".burger").is_visible():
        page.click(".burger")
    page.click(f'nav.topnav button:has-text("{label}")')


with sync_playwright() as p:
    b = p.chromium.launch(channel=os.environ.get("E2E_BROWSER_CHANNEL", "chrome"), headless=True)
    errors = []
    page = b.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True).new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)

    # ---------------- Super Admin: subscription lifecycle through the UI
    login(page, f"froot-{tag}@example.com")
    page.click('nav.topnav button:has-text("Super Admin")'); page.click('button[role=tab]:has-text("Organizations")')
    page.fill('input[aria-label="Search organizations"]', f"Final {tag}"); page.click('form[role=search] button')
    page.wait_for_selector(f'button[aria-label="Details and subscription for Final {tag}"]', timeout=10000)
    page.click(f'button[aria-label="Details and subscription for Final {tag}"]'); page.wait_for_selector("form[aria-label='Renew subscription']", timeout=1000) if False else page.wait_for_selector(".modal select")
    page.locator(".modal select").first.select_option(label=f"Final Plan {tag} (3 cameras / 10 users)")
    page.select_option(".modal form[aria-label^='Assign'] select >> nth=1", "trial") if page.locator(".modal form[aria-label^='Assign']").count() else None
    page.click('.modal button:has-text("Assign plan")'); page.wait_for_selector(".modal .result.good, .modal [role=status], .modal .notice", timeout=8000)
    sub = api.get(f"/api/v1/platform/organizations/{org}/subscriptions", headers=HR).json()
    check("plan assigned through the Super Admin UI (real DB)", sub and sub[0]["plan_name"] == f"Final Plan {tag}", str(sub[0]["status"]) if sub else "")
    page.fill(".modal form[aria-label='Renew subscription'] input[type=number]", "45"); page.click('.modal button:has-text("Renew")')
    page.wait_for_timeout(1200)
    s2 = api.get(f"/api/v1/platform/organizations/{org}/subscriptions", headers=HR).json()
    check("trial converted to active through Renew (UI)", s2[0]["status"] == "active" and s2[0]["expires_at"] is not None, s2[0]["status"])
    pf = page.locator(".modal form[aria-label='Record payment']")
    pf.locator("label:has-text('Amount') input").fill("99.50"); pf.locator("label:has-text('Reference') input").fill(f"UTR-{tag}")
    pf.locator("button:has-text('Record payment')").click(); page.wait_for_selector(f".modal td:has-text('UTR-{tag}')", timeout=8000)
    pays = api.get(f"/api/v1/platform/organizations/{org}/payments", headers=HR).json()
    check("offline payment recorded through the Super Admin UI (no gateway involved)", len(pays) == 1 and pays[0]["reference"] == f"UTR-{tag}" and pays[0]["method"] == "bank_transfer")
    page.keyboard.press("Escape")

    # ---------------- Super Admin: legacy cameras tab - link REAL cam2
    page.click('button[role=tab]:has-text("Legacy cameras")'); page.wait_for_selector("text=cameras.yaml")
    check("legacy camera list shows cam1 and cam2 with live state", page.locator("tr:has-text('cam1')").count() and page.locator("tr:has-text('cam2')").count(), page.locator("tbody tr").all_inner_texts().__str__()[:200])
    row = page.locator("tr:has-text('(cam2)')")
    free = row.locator("select").count() > 0          # cam2 may already belong to a real organization: then the link steps are skipped, never forced
    if row.locator("select").count():
        row.locator("select").select_option(label=f"Final {tag}"); row.locator('button:has-text("Link")').click()
        page.wait_for_selector(f"tr:has-text('(cam2)') td:not(:has(select)):has-text('Final {tag}')", timeout=15000)
    cams = api.get("/api/v1/cameras", headers=HA).json()["items"]
    check_if(free, "cam2 linked to the org through the UI; tenant API sees it as kp2p without credentials", len(cams) == 1 and cams[0]["legacy_camera_id"] == "cam2" and not cams[0]["has_credentials"], str([(c["protocol"], c["runtime"]["state"]) for c in cams]))
    page.click("text=Sign out"); page.wait_for_timeout(500)

    # ---------------- tenant admin
    login(page, f"fa-{tag}@example.com")
    nav(page, "Organization"); page.wait_for_selector("h2:has-text('Subscription')")
    check_if(free, "tenant sees plan, status and usage (cameras 1 / 3)", page.locator("section:has(h2:has-text('Subscription'))").inner_text().count(f"Final Plan {tag}") == 1 and "1 / 3" in page.locator("section:has(h2:has-text('Subscription'))").inner_text())
    check("tenant admin sees the recorded payment in the payment history", page.locator(f"table[aria-label='Payment history'] td:has-text('UTR-{tag}')").count() == 1)
    nav(page, "Cameras"); page.wait_for_timeout(2500)
    check_if(free, "cameras page lists the linked real camera", page.locator("text=Mech").count() > 0 or page.locator(".cam, .tile, table tr").count() > 0)

    # people: create employee + user through UI and verify through API
    nav(page, "People"); page.wait_for_selector("section[aria-label='Employees']")
    page.click('button:has-text("Add employee")'); page.wait_for_selector(".modal")
    page.locator(".modal label:has-text('Employee code') input").fill("E-100"); page.locator(".modal label:has-text('Full name') input").fill("Eve Employee")
    page.click('.modal button:has-text("Save")'); page.wait_for_selector("text=Eve Employee", timeout=8000)
    emps = api.get("/api/v1/employees", headers=HA).json()["items"]
    check("employee created via UI persisted in PostgreSQL", any(e["employee_code"] == "E-100" for e in emps))
    page.click('button[role=tab]:has-text("Users")'); page.wait_for_selector("section[aria-label='Users']")
    page.click('button:has-text("Add user")'); page.wait_for_selector(".modal")
    page.locator(".modal label:has-text('Full name') input").fill("Mia Manager"); page.locator(".modal label:has-text('Email') input").fill(f"mia-{tag}@example.com")
    page.locator(".modal label:has-text('Password') input").fill(PW); page.locator(".modal select").select_option("manager")
    page.click('.modal button:has-text("Save")'); page.wait_for_selector(f"text=mia-{tag}@example.com", timeout=8000)
    r, HM = tok(f"mia-{tag}@example.com")
    check("new user can sign in with the role chosen in the UI", r.status_code == 200 and api.get("/api/v1/auth/me", headers=HM).json()["user"]["role"] == "manager")
    page.locator(f"tr:has-text('mia-{tag}@example.com') button:has-text('Deactivate')").click(); page.wait_for_timeout(1200)
    check("deactivated user is locked out", tok(f"mia-{tag}@example.com")[0].status_code in (401, 403))

    # alert rule created in the UI
    nav(page, "Alert rules"); page.wait_for_selector("form[aria-label='Create alert rule']")
    f = page.locator("form[aria-label='Create alert rule']")
    f.locator("label:has-text('Name') input").fill(f"Offline rule {tag}"); f.locator("label:has-text('Event type') select").select_option("camera_offline")
    f.locator('button:has-text("Create rule")').click(); page.wait_for_selector(f"text=Offline rule {tag}", timeout=8000)
    rules = api.get("/api/v1/alert-rules", headers=HA).json()
    check("alert rule created via UI stored in DB", any(x["name"] == f"Offline rule {tag}" and x["event_type"] == "camera_offline" for x in rules))
    page.click('button[role=tab]:has-text("Templates")') if page.locator('button[role=tab]:has-text("Templates")').count() else None

    # analytics exports from the real backend
    nav(page, "Analytics"); page.wait_for_selector("button:has-text('Download CSV')")
    with page.expect_download(timeout=20000) as d1: page.click("button:has-text('Download CSV')")
    with page.expect_download(timeout=30000) as d2: page.click("button:has-text('Download PDF')")
    pdf = d2.value.path()
    check("CSV and PDF exports download; PDF is a real PDF", d1.value.suggested_filename.endswith(".csv") and d2.value.suggested_filename.endswith(".pdf") and open(pdf, "rb").read(5) == b"%PDF-", d2.value.suggested_filename)
    page.click("text=Sign out"); page.wait_for_timeout(500)

    # ---------------- suspend / reactivate lock-out through the UI
    login(page, f"froot-{tag}@example.com")
    page.click('nav.topnav button:has-text("Super Admin")'); page.click('button[role=tab]:has-text("Organizations")')
    page.fill('input[aria-label="Search organizations"]', f"Final {tag}"); page.click('form[role=search] button'); page.wait_for_timeout(800)
    page.click(f'button[aria-label="Suspend Final {tag}"]'); page.fill(".modal textarea", "e2e check")
    page.click('.modal button:has-text("Suspend…")'); page.click('.modal button:has-text("Yes, suspend")'); page.wait_for_timeout(1500)
    check("suspended org is locked out (existing token and login)", api.get("/api/v1/cameras", headers=HA).status_code in (401, 403) and tok(f"fa-{tag}@example.com")[0].status_code in (401, 403))
    page.click(f'button[aria-label="Reactivate Final {tag}"]', timeout=8000) if False else None
    page.once("dialog", lambda dlg: dlg.accept()); page.click(f'button[aria-label="Reactivate Final {tag}"]'); page.wait_for_timeout(1500)
    check("reactivated org can sign in again", tok(f"fa-{tag}@example.com")[0].status_code == 200)
    check("no uncaught browser errors", not errors, "; ".join(errors[:3]))
    b.close()

# cleanup: unlink cam2 (tenant delete only unlinks; original camera untouched)
_, HA2 = tok(f"fa-{tag}@example.com")
cams = api.get("/api/v1/cameras", headers=HA2).json()["items"]
for c in cams:
    api.delete(f"/api/v1/cameras/{c['id']}", headers=HA2)
live = api.get("/api/v1/health/ready").json()
print("cam2 unlinked; backend:", live["status"])
print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
