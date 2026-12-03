"""YOLO seat-occupancy detector shared by all cameras.

Frames (small JPEGs, ~5/s) are pushed by the camera adapters. One worker thread runs the trained model
on the NEWEST frame only (stale frames are dropped, so detection never lags behind the live video).
Results are normalized (0-1) so the browser can draw them over the WebRTC video at any size.
The model is never modified; it is loaded read-only.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from ..config import BACKEND_DIR

log = logging.getLogger("detector")

ROOT = BACKEND_DIR.parent
DEFAULT_MODEL = ROOT / "runs" / "detect" / "runs" / "cctv" / "yolov8s_v13_baseline" / "weights" / "best.pt"
# Same class ids/colors as predict_colored.py
CLASSES = {0: ("EMPTY", "#FF0026"), 1: ("OCCUPIED", "#00D747"), 2: ("PERSON", "#2457E6"), 3: ("UNCERTAIN", "#D7FF00")}


class Detector:
    def __init__(self) -> None:
        self.model_path = Path(os.getenv("DETECT_MODEL") or DEFAULT_MODEL)
        self.conf = float(os.getenv("DETECT_CONF", "0.25"))
        self.imgsz = int(os.getenv("DETECT_IMGSZ", "640"))
        self.enabled = os.getenv("DETECT_ENABLED", "1") != "0"
        self.status = "loading AI model... (1-3 min after start)"
        self.device = "cpu"
        self._model = None
        self._cv2 = self._np = None
        self._active: set[str] = set()  # cameras with detection switched ON (default: all OFF)
        self._pending: dict[str, bytes] = {}
        self._results: dict[str, dict] = {}
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self._listeners: list = []  # Phase 5: callbacks (cam_id, boxes, monotonic_ts, jpeg) per inference result

    def add_listener(self, cb) -> None:
        """Additive hook (Phase 5): get every inference result. cb runs on the detector thread; it must be fast and
        must hand work to another thread/loop. Exceptions in a listener never affect detection."""
        if cb not in self._listeners:
            self._listeners.append(cb)

    def remove_listener(self, cb) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    def start(self) -> None:
        if not self.enabled:
            self.status = "disabled (DETECT_ENABLED=0)"
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="detector")
        self._thread.start()

    def _load(self) -> bool:
        if not self.model_path.is_file():
            self.status = f"model not found: {self.model_path}"
            return False
        try:
            import cv2
            import numpy as np
            import torch
            from ultralytics import YOLO
        except Exception as e:
            self.status = f"AI libraries missing ({type(e).__name__}): pip install ultralytics torch"
            return False
        self._cv2, self._np = cv2, np
        self.device = 0 if torch.cuda.is_available() else "cpu"
        self._model = YOLO(str(self.model_path))
        # warm-up so the first live frame is not slow
        self._model.predict(np.zeros((self.imgsz, self.imgsz, 3), np.uint8), imgsz=self.imgsz, device=self.device, verbose=False)
        self.status = f"running on {'GPU' if self.device == 0 else 'CPU'}"
        log.info("Model %s loaded; %s", self.model_path.name, self.status)
        return True

    def submit(self, cam_id: str, jpeg: bytes) -> None:
        if not self._thread or cam_id not in self._active:
            return
        with self._cv:
            self._pending[cam_id] = jpeg  # overwrite: only the newest frame matters
            self._cv.notify()

    def set_enabled(self, cam_id: str, on: bool) -> None:
        if on:
            self._active.add(cam_id)
        else:
            self._active.discard(cam_id)
            self.clear(cam_id)

    def is_enabled(self, cam_id: str) -> bool:
        return cam_id in self._active

    def latest(self, cam_id: str) -> dict:
        if cam_id not in self._active:
            return {"status": self.status, "enabled": False, "fresh": False, "boxes": [], "counts": {}}
        r = self._results.get(cam_id)
        if not r or time.monotonic() - r["_t"] > 3:
            return {"status": self.status, "enabled": True, "fresh": False, "boxes": [], "counts": {}}
        return {k: v for k, v in r.items() if k != "_t"} | {"status": self.status, "enabled": True, "fresh": True}

    def clear(self, cam_id: str) -> None:
        self._results.pop(cam_id, None)
        self._pending.pop(cam_id, None)

    def _run(self) -> None:
        try:
            if not self._load():
                return
            cv2, np = self._cv2, self._np
            while True:
                with self._cv:
                    while not self._pending:
                        self._cv.wait()
                    cam_id, jpeg = next(iter(self._pending.items()))
                    del self._pending[cam_id]
                try:
                    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                    if frame is None:
                        continue
                    h, w = frame.shape[:2]
                    res = self._model.predict(frame, imgsz=self.imgsz, conf=self.conf, device=self.device, verbose=False)[0]
                    boxes, counts = [], {}
                    for b in res.boxes:
                        cid = int(b.cls)
                        name, color = CLASSES.get(cid, (str(cid), "#FFFFFF"))
                        x1, y1, x2, y2 = b.xyxy[0].tolist()
                        boxes.append({"name": name, "color": color, "conf": round(float(b.conf), 3),
                                      "box": [x1 / w, y1 / h, x2 / w, y2 / h]})
                        counts[name] = counts.get(name, 0) + 1
                    ts = time.monotonic()
                    self._results[cam_id] = {"boxes": boxes, "counts": counts, "_t": ts}
                    for cb in list(self._listeners):
                        try:
                            cb(cam_id, boxes, ts, jpeg)
                        except Exception:  # a listener must never break detection
                            log.exception("detector listener failed")
                except Exception as e:
                    self.status = f"inference error: {type(e).__name__}: {str(e)[:120]}"
                    log.exception("inference failed")
        except Exception as e:
            self.status = f"detector crashed: {type(e).__name__}: {str(e)[:120]}"
            log.exception("detector crashed")


DETECTOR = Detector()

