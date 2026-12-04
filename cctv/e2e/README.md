# Browser E2E suites

Real-Chrome (Playwright) scripts that run against a **running** stack. They create new test organizations/users (example.com
addresses) and never delete existing data. They are not run by CI (CI has no cameras); run them before a release.

```powershell
pip install playwright            # uses the installed Chrome (channel "chrome"); set E2E_BROWSER_CHANNEL= to use bundled Chromium
$env:E2E_BASE_URL = "http://<host>:8000"

# Org/people/alerts/analytics/exports/subscription/Super Admin/suspend workflows (needs cam2 free to link, runs on the real PostgreSQL)
python e2e/workflows.py

# Secure video: needs a REAL camera linked to an organization (Super Admin -> Legacy cameras) and the real MediaMTX
$env:REAL_CAM_ADMIN_EMAIL = "admin@that-organization"; $env:REAL_CAM_ADMIN_PASSWORD = "..."
python e2e/video_auth.py
```

Both print PASS/FAIL per check and exit 1 on any failure. Note: if another application listens on 127.0.0.1:8000, use the
machine's LAN address in `E2E_BASE_URL`.
