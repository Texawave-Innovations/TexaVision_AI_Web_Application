"""Structured logging with credential redaction."""
import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .core.observability import RequestIdFilter

_URL_CRED = re.compile(r"(rtsp|rtsps|http|https)://[^/\s:@]+:[^/\s@]+@", re.I)
_KV_SECRET = re.compile(r"(password|passwd|pwd|token|secret)\s*[=:]\s*\S+", re.I)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        msg = _URL_CRED.sub(r"\1://***:***@", msg)
        msg = _KV_SECRET.sub(lambda m: m.group(1) + "=***", msg)
        record.msg, record.args = msg, ()
        return True


def setup_logging(level: str, log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
    # 10 MB x 5 files: the log can no longer grow without bound
    handlers = [logging.StreamHandler(sys.stdout),
                RotatingFileHandler(log_dir / "backend.log", maxBytes=10_000_000, backupCount=5, encoding="utf-8")]
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level.upper())
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RequestIdFilter())
        h.addFilter(RedactFilter())
        root.addHandler(h)
    logging.getLogger("httpx").setLevel(logging.WARNING)
