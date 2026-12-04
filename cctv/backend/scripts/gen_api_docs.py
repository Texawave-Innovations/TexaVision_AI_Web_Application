import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import json
from app.main import app
spec = app.openapi()
out = ["# TexaVision AI - API reference", "",
 "Generated from the running application's OpenAPI schema (`python scripts/gen_api_docs.py`). Interactive docs are served at `/docs` (Swagger UI) and `/openapi.json` when the backend runs.",
 "", "All `/api/v1` endpoints except those marked **public** require `Authorization: Bearer <access token>` (from `POST /api/v1/auth/login`). Organization data is automatically scoped to the caller's organization; another tenant's records return 404. Errors are JSON `{\"detail\": ...}`; list endpoints return `{items,total}` unless noted.", ""]
PUBLIC = {"/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout", "/api/v1/health/db", "/api/v1/health/live", "/api/v1/health/ready"}
groups = {}
for path, ops in spec["paths"].items():
    if not path.startswith("/api/v1"): continue
    for m, op in ops.items():
        if m.upper() not in ("GET","POST","PUT","PATCH","DELETE"): continue
        tag = (op.get("tags") or ["other"])[0]
        params = ", ".join(p["name"] for p in op.get("parameters", []) if p["in"] == "query")
        groups.setdefault(tag, []).append((path, m.upper(), (op.get("summary") or "").strip(), params, path in PUBLIC))
for tag in sorted(groups):
    out += [f"## {tag}", "", "| Method | Path | Query parameters | Access |", "|---|---|---|---|"]
    for path, m, summ, params, pub in sorted(groups[tag]):
        out.append(f"| {m} | `{path}` | {params or ''} | {'public' if pub else 'auth'} |")
    out.append("")
open("../docs/API_REFERENCE.md", "w", encoding="utf-8").write("\n".join(out))
print(sum(len(v) for v in groups.values()), "operations")
