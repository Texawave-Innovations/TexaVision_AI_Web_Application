"""READ-ONLY real-data verification of the redesigned UI, in real Chrome, for an EXISTING authorized account (e.g. the `texa` org admin).

What it does NOT do: create organizations/users, change passwords, subscriptions, alert rules, payments or camera config, bypass rate limits,
or touch the database. Safety nets:
  * exactly ONE sign-in (POST /auth/login) per run; the session is reused for every page and both viewports;
  * a browser-level guard ABORTS every non-GET request to /api/ except /auth/login and /auth/refresh, and records each attempt
    (a recorded "BLOCKED WRITE" means the UI tried to write while we were only looking -> reported, never executed);
  * forms/modals are opened and validated client-side only (empty submit = browser validation; nothing is sent), then closed.
Credentials come from the ENVIRONMENT only and are never printed or written to the report:
  TEXA_EMAIL, TEXA_PASSWORD            organization account (Dashboard ... Account, Local dashboard)
  PLATFORM_EMAIL, PLATFORM_PASSWORD    optional, ONLY if you genuinely hold an authorized Super Admin account (Super Admin page)
Optional: E2E_BASE_URL (default http://localhost:8000), VERIFY_OUT (report folder, default e2e/real_report).
Run:  set TEXA_EMAIL=...  &  set TEXA_PASSWORD=...  &  python e2e/real_data_readonly.py        (pip install playwright)
Output: <out>/report.md, <out>/report.json, <out>/shots/*.png  (screenshots contain real tenant data: do not commit/share them)."""
import json, os, re, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

UI = os.environ.get("E2E_BASE_URL", "http://localhost:8000").rstrip("/")
OUT = Path(os.environ.get("VERIFY_OUT", str(Path(__file__).resolve().parent / "real_report")))
(OUT / "shots").mkdir(parents=True, exist_ok=True)

# Fields the redesigned pages read from endpoints whose OpenAPI schema is untyped (derived from backend route code).
EXPECT = {
    r"/api/v1/analytics/summary": ["from", "to", "timezone", "seats_monitored", "cameras_total", "cameras_online", "utilization_pct", "occupied_seconds", "empty_seconds", "unknown_seconds", "vacancy_events"],
    r"/api/v1/analytics/timeseries": ["period", "items"],
    r"/api/v1/analytics/seats": ["items"], r"/api/v1/analytics/workstations": ["items"], r"/api/v1/analytics/cameras": ["items"],
    r"/api/v1/organizations/current/subscription": ["has_subscription", "plan", "status", "days_remaining", "ends_at", "limits", "usage"],
    r"/api/v1/occupancy/live": ["engine_running", "seats"],
    r"/api/v1/notifications/delivery": ["smtp_configured", "email", "recent_failures"],
    r"/api/v1/platform/stats": ["organizations", "users", "cameras", "seats", "plans", "organizations_without_subscription", "subscriptions", "email", "recent_organizations"],
    r"/api/v1/platform/usage": ["items", "total"],
}
LIST_ITEM_EXPECT = {   # first-item fields for list endpoints (only checked when the list is non-empty)
    r"/api/v1/cameras(\?|$)": ["id", "name", "status"],
    r"/api/v1/notifications(\?|$)": ["id", "subject", "body", "created_at", "is_read"],
    r"/api/v1/audit-logs": ["id", "action", "created_at"],
    r"/api/v1/employees": ["id", "full_name"], r"/api/v1/users(\?|$)": ["id", "full_name", "role"],
}
ORG_PAGES = [("dashboard", "Dashboard"), ("cameras", "Cameras"), ("analytics", "Analytics"), ("notifications", "Notifications"),
             ("alerts", "Alert rules"), ("organization", "Organization"), ("people", "People"), ("audit", "Audit"), ("account", "Account")]
BAD_TEXT = re.compile(r"\bundefined\b|\bNaN\b|\[object Object\]|\bnull\b(?! )|Infinity")
report = {"base": UI, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "login": None, "api": [], "pages": [], "blocked_writes": [], "forms": [], "local": None, "notes": []}

def keys_missing(body, wanted):
    if isinstance(body, dict): return [k for k in wanted if k not in body]
    return wanted

class Probe:
    def __init__(self, page):
        self.page, self.calls, self.console = page, [], []
        page.on("console", lambda m: self.console.append(m.text[:200]) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.console.append("PAGEERROR " + str(e)[:200]))
        page.on("response", self.on_resp)
    def on_resp(self, r):
        u = r.url.replace(UI, "")
        if not u.startswith("/api/"): return
        rec = {"method": r.request.method, "url": re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "<id>", u), "status": r.status}
        try:
            if "json" in (r.headers.get("content-type") or "") and r.status < 400:
                body = r.json(); rec["shape"] = sorted(body)[:25] if isinstance(body, dict) else f"list[{len(body)}]"
                for pat, wanted in EXPECT.items():
                    if re.search(pat + r"(\?|$)", u): rec["missing"] = keys_missing(body, wanted)
                for pat, wanted in LIST_ITEM_EXPECT.items():
                    if re.search(pat, u):
                        items = body.get("items") if isinstance(body, dict) else body
                        if isinstance(items, list) and items: rec["missing_item_fields"] = keys_missing(items[0], wanted)
                        rec["count"] = len(items) if isinstance(items, list) else None
        except Exception as e:
            rec["parse_error"] = str(e)[:80]
        self.calls.append(rec)

def install_write_guard(ctx):
    def guard(route):
        req = route.request
        if req.method in ("GET", "HEAD", "OPTIONS"): return route.continue_()
        if re.search(r"/api/v1/auth/(login|refresh)$", req.url): return route.continue_()
        report["blocked_writes"].append(f"{req.method} {re.sub(UI, '', req.url)}")
        route.fulfill(status=409, content_type="application/json", body='{"detail":"blocked by read-only verification"}')
    ctx.route("**/api/**", guard)

def sign_in(page, email, password, who):
    page.goto(UI + "/#/dashboard"); page.reload()
    page.wait_for_selector("form.auth input[type=email]", timeout=15000)
    page.fill("form.auth input[type=email]", email); page.fill("form.auth input[type=password]", password)
    page.click("form.auth button[type=submit]")
    try:
        page.wait_for_selector("header.topbar .who-name", timeout=20000); report["login"] = f"{who}: signed in"
        return True
    except Exception:
        err = page.locator(".banner[role=alert]").first.inner_text() if page.locator(".banner[role=alert]").count() else "no error shown"
        report["login"] = f"{who}: FAILED ({err[:120]}) - not retrying (rate limits are respected)"
        return False

def page_state(page):
    return page.evaluate("""() => {
      const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' };
      const de = document.documentElement, txt = document.body.innerText;
      return { h1: [...document.querySelectorAll('h1')].filter(vis).map(e => e.innerText.trim()), hscroll: de.scrollWidth - de.clientWidth,
        kpis: document.querySelectorAll('.kpi').length, kpiNA: [...document.querySelectorAll('.kpi-value.na')].length,
        emptyStates: [...document.querySelectorAll('.state:not(.state-error)')].filter(vis).map(e => e.innerText.trim().split('\\n')[0]),
        errorStates: [...document.querySelectorAll('.state-error, .banner[role=alert]')].filter(vis).map(e => e.innerText.trim().slice(0, 140)),
        skeletons: document.querySelectorAll('.skel').length, tables: document.querySelectorAll('table').length, rows: document.querySelectorAll('tbody tr').length,
        charts: document.querySelectorAll('svg.trend, .chart svg, svg[role=img]').length,
        small: [...document.querySelectorAll('button,a[href],select,input:not([type=checkbox]):not([type=radio])')].filter(vis).filter(e => e.getBoundingClientRect().height < 43.5)
          .map(e => `${e.tagName.toLowerCase()}${e.className ? '.' + String(e.className).trim().split(/\s+/)[0] : ''} "${(e.innerText || e.getAttribute('aria-label') || e.value || '').trim().slice(0, 24)}" ${Math.round(e.getBoundingClientRect().width)}x${Math.round(e.getBoundingClientRect().height)}`),
        badText: (txt.match(/\\bundefined\\b|\\bNaN\\b|\\[object Object\\]|Infinity/g) || []).slice(0, 5) } }""")

def visit(page, probe, pid, label, vp):
    probe.calls.clear(); probe.console.clear()
    page.goto(f"{UI}/#/{pid}"); page.reload()
    try: page.wait_for_selector("h1", timeout=15000)
    except Exception: pass
    try: page.wait_for_function("document.querySelectorAll('.skel').length === 0", timeout=15000)
    except Exception: pass
    page.wait_for_timeout(1200)               # let count-up + polling settle
    st = page_state(page)
    page.screenshot(path=str(OUT / "shots" / f"{pid}-{vp}.png"), full_page=True)
    if pid in ("cameras", "dashboard"): page.screenshot(path=str(OUT / "shots" / f"{pid}-{vp}-viewport.png"))      # video layers are not captured reliably by full_page shots
    api = [c for c in probe.calls if c["method"] == "GET"]
    fails = [f"{c['status']} {c['url']}" for c in api if c["status"] >= 400]
    miss = [f"{c['url']}: missing {c['missing']}" for c in api if c.get("missing")] + [f"{c['url']}: first item missing {c['missing_item_fields']}" for c in api if c.get("missing_item_fields")]
    problems = []
    if len(st["h1"]) != 1: problems.append(f"expected exactly one visible h1, got {st['h1']}")
    if st["hscroll"] > 0: problems.append(f"horizontal overflow {st['hscroll']}px")
    if st["badText"]: problems.append(f"literal text in UI: {st['badText']}")
    if fails: problems.append(f"API failures: {fails}")
    if miss: problems.append(f"response fields missing: {miss}")
    if probe.console: problems.append(f"console errors: {probe.console[:3]}")
    if st["errorStates"]: problems.append(f"error state shown: {st['errorStates']}")
    kind = "error" if st["errorStates"] else "empty" if st["emptyStates"] and not st["rows"] and not st["kpis"] else "populated" if (st["rows"] or st["kpis"] or st["charts"]) else "unknown"
    report["pages"].append({"page": label, "viewport": vp, "state": kind, "h1": st["h1"], "kpis": st["kpis"], "kpiNA": st["kpiNA"], "rows": st["rows"], "empty": st["emptyStates"],
                            "touch_targets_under_44px": len(st["small"]), "small_controls": st["small"][:12], "api": [f"{c['status']} {c['url']}" + (f" count={c['count']}" if c.get("count") is not None else "") for c in api], "problems": problems})
    print(("OK   " if not problems else "FAIL ") + f"{label:<14} {vp:>4}px  state={kind:<9} kpis={st['kpis']} (N/A {st['kpiNA']}) rows={st['rows']}" + ("" if not problems else "  <- " + "; ".join(problems)), flush=True)

def form_checks(page):
    """Open each create form and inspect its required-field state WITHOUT ever clicking a submit button (nothing can be sent).
    Reports: required inputs present, how many the browser flags :invalid while empty, and whether Save/Create is disabled while empty.
    Add camera is an INLINE form (form.panel.form, toggled by the same button which then reads 'Close'); the others are modals or inline forms with aria-labels."""
    probes = [("cameras", "Add camera", "Close"), ("people", "Add employee", "Cancel|Close"), ("alerts", "Create rule|New rule", None)]
    for route, name, closer in probes:
        page.goto(f"{UI}/#/{route}"); page.wait_for_timeout(1200)
        btn = page.get_by_role("button", name=re.compile(name, re.I)).first
        info = {"route": route, "control": name.split("|")[0], "opened": False}
        if btn.count() and btn.is_visible():
            before = len(report["blocked_writes"])
            if route != "alerts": btn.click(); page.wait_for_timeout(500)     # alerts' create form is already on the page
            scope = page.locator(".modal, form.form, form[aria-label]").last
            if scope.count():
                info.update(page.evaluate("""(el) => ({ requiredFields: el.querySelectorAll('[required]').length, invalidWhileEmpty: el.querySelectorAll(':invalid').length,
                    submitDisabledWhileEmpty: (() => { const b = el.querySelector('button[type=submit]'); return b ? b.disabled : null })(),
                    heading: (el.querySelector('h3,h2')?.innerText || '').slice(0, 40) })""", scope.element_handle()))
                info["opened"] = True
            if route != "alerts":
                page.keyboard.press("Escape")
                for c in [x for x in (closer or "").split("|") if x]:
                    cb = page.get_by_role("button", name=re.compile(f"^{c}", re.I)).first
                    if cb.count() and cb.is_visible(): cb.click(); break
            info["writes_attempted_and_blocked"] = len(report["blocked_writes"]) - before
        report["forms"].append(info)
        print("form ", json.dumps(info), flush=True)

def local_dashboard(page, probe):
    page.goto(f"{UI}/#/local"); page.reload()
    try: page.wait_for_selector(".cc-card, .cc-empty", timeout=20000)
    except Exception: pass
    page.wait_for_timeout(6000)
    info = page.evaluate("""() => ({ cards: document.querySelectorAll('.cc-card:not(.cc-skeleton)').length, empty: !!document.querySelector('.cc-empty'),
      videos: [...document.querySelectorAll('video')].map(v => ({ w: v.videoWidth, h: v.videoHeight, ready: v.readyState, playing: !v.paused })) })""")
    report["local"] = info
    print("local dashboard:", json.dumps(info), flush=True)

def run_org(browser, email, password):
    for vp, (w, h) in (("1366", (1366, 900)), ("390", (390, 844))):
        pass
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}); install_write_guard(ctx)
    page = ctx.new_page(); probe = Probe(page)
    if not sign_in(page, email, password, "organization"): ctx.close(); return
    perms = page.evaluate("document.querySelector('header.topbar') ? [...document.querySelectorAll('nav.topnav button')].map(b => b.innerText) : []")
    report["notes"].append("nav items visible to this account: " + ", ".join(perms))
    for vp, (w, h) in (("1366", (1366, 900)), ("390", (390, 844))):
        page.set_viewport_size({"width": w, "height": h})
        if vp == "1366": local_dashboard(page, probe)
        for pid, label in ORG_PAGES: visit(page, probe, pid, label, vp)
        if vp == "1366": form_checks(page)
    ctx.close()

def run_platform(browser, email, password):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}); install_write_guard(ctx)
    page = ctx.new_page(); probe = Probe(page)
    if not sign_in(page, email, password, "platform"): ctx.close(); return
    for vp, (w, h) in (("1366", (1366, 900)), ("390", (390, 844))):
        page.set_viewport_size({"width": w, "height": h}); visit(page, probe, "platform", "Super Admin", vp)
        for tab in ("Organizations", "Plans", "Legacy cameras", "Audit log"):
            t = page.get_by_role("tab", name=tab)
            if t.count(): t.click(); page.wait_for_timeout(1200); st = page_state(page); print(f"     super admin tab {tab}: rows={st['rows']} errors={st['errorStates']}")
    ctx.close()

def write_report():
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    L = [f"# Real-data read-only verification\n\nBase: {UI}  |  started {report['started']}  |  {report['login']}\n", "## Pages\n", "| page | viewport | data state | KPIs (N/A) | rows | problems |", "|---|---|---|---|---|---|"]
    for p in report["pages"]:
        L.append(f"| {p['page']} | {p['viewport']} | {p['state']} | {p['kpis']} ({p['kpiNA']}) | {p['rows']} | {'; '.join(p['problems']) or 'none'} |")
    L += ["", "## Forms (client-side validation only)", *[f"- {f}" for f in report["forms"]], "", "## Local dashboard", f"{report['local']}",
          "", "## Writes the UI tried to make while read-only (all BLOCKED)", *([f"- {w}" for w in report["blocked_writes"]] or ["- none"]), "", "## Notes", *[f"- {n}" for n in report["notes"]]]
    (OUT / "report.md").write_text("\n".join(L), encoding="utf-8")
    print(f"\nreport: {OUT / 'report.md'}")

if __name__ == "__main__":
    em, pw = os.environ.get("TEXA_EMAIL"), os.environ.get("TEXA_PASSWORD")
    pe, pp = os.environ.get("PLATFORM_EMAIL"), os.environ.get("PLATFORM_PASSWORD")
    if not ((em and pw) or (pe and pp)):
        sys.exit("Set TEXA_EMAIL/TEXA_PASSWORD (and optionally PLATFORM_EMAIL/PLATFORM_PASSWORD). Nothing was run.")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        if em and pw: run_org(b, em, pw)
        if pe and pp: run_platform(b, pe, pp)
        else: report["notes"].append("Super Admin NOT verified: no PLATFORM_EMAIL/PLATFORM_PASSWORD supplied.")
        b.close()
    write_report()
