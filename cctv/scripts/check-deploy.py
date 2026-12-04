"""Static checks of the deployment files (no Docker needed). Exit code 1 on any problem. Run: python scripts/check-deploy.py

This does NOT start containers. It catches typos and inconsistencies (missing services, undefined variables, nginx upstream
mismatch, secrets committed into the example file). A real `docker compose up --build` on a Docker host is still required."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
problems: list[str] = []


def need(cond: bool, msg: str) -> None:
    if not cond:
        problems.append(msg)


compose_path = ROOT / "deploy" / "docker-compose.yml"
text = compose_path.read_text(encoding="utf-8")
doc = yaml.safe_load(text)
services = doc.get("services", {})
need({"db", "mediamtx", "backend", "proxy"} <= set(services), "compose must define db, mediamtx, backend and proxy")

# every ${VAR} used without a default must be documented in the example env file
example = (ROOT / "deploy" / ".env.production.example").read_text(encoding="utf-8")
documented = {m.group(1) for m in re.finditer(r"^([A-Z0-9_]+)=", example, re.M)}
for var in sorted(set(re.findall(r"\$\{([A-Z0-9_]+)(?::\?[^}]*)?\}", text))):
    need(var in documented, f"compose uses ${{{var}}} but deploy/.env.production.example does not define it")

# the example file must not contain real-looking secrets: every secret-ish value must be empty or an obvious placeholder
for m in re.finditer(r"^([A-Z0-9_]*(PASSWORD|SECRET|KEY)[A-Z0-9_]*)=(.+)$", example, re.M):
    need(False, f"deploy/.env.production.example sets a value for {m.group(1)} (must be empty)")

# the proxy must point at the backend service and port, and mediamtx must be reachable by the backend
nginx = (ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
need("backend:8000" in nginx, "nginx.conf must proxy to backend:8000")
need("ssl_certificate" in nginx and "Strict-Transport-Security" in nginx, "nginx.conf must terminate TLS and send HSTS")
backend_env = services.get("backend", {}).get("environment", {})
need("mediamtx:9997" in str(backend_env.get("MEDIAMTX_API", "")), "backend MEDIAMTX_API must point at mediamtx:9997")
mtx_env = services.get("mediamtx", {}).get("environment", {})
need("backend:8000/api/v1/media/auth" in str(mtx_env.get("MTX_AUTHHTTPADDRESS", "")), "mediamtx must authorize through the backend media auth endpoint")
need(not any("8554" in str(p) or "9997" in str(p) for p in services.get("mediamtx", {}).get("ports", [])), "mediamtx RTSP/API ports must NOT be published")

# mediamtx.yml must keep authentication on
mtx = yaml.safe_load((ROOT / "mediamtx" / "mediamtx.yml").read_text(encoding="utf-8"))
need(mtx.get("authMethod") == "http", "mediamtx.yml must use authMethod: http")
need(str(mtx.get("rtspAddress", "")).startswith("127.0.0.1"), "native mediamtx.yml must bind RTSP to 127.0.0.1")

dockerfile = (ROOT / "deploy" / "Dockerfile").read_text(encoding="utf-8")
need("alembic upgrade head" in dockerfile and "HEALTHCHECK" in dockerfile, "Dockerfile must run migrations at start and define a healthcheck")
for src in re.findall(r"^COPY (?:--from=\S+ )?(\S+)", dockerfile, re.M):
    if not src.startswith("/") and "*" not in src:
        need((ROOT / src).exists() or src in ("frontend/dist",), f"Dockerfile COPY source missing: {src}")

if problems:
    print("Deployment checks FAILED:\n - " + "\n - ".join(problems))
    sys.exit(1)
print("Deployment file checks passed (static only; containers were not started).")
