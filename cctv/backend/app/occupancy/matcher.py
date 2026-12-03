"""Seat matcher: turns one frame of YOLO boxes into ONE observation for ONE seat region.

Classes come from the existing detector (EMPTY, OCCUPIED, PERSON, UNCERTAIN); nothing else is assumed.
The rule is deliberately lopsided: a false "vacant" alert is worse than a missed one, so any confident
OCCUPIED/PERSON evidence inside the seat wins over EMPTY, and anything uncertain is UNKNOWN (never EMPTY).
"""
from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Iterable, Sequence


class Obs(str, enum.Enum):
    EMPTY = "EMPTY"
    OCCUPIED = "OCCUPIED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class MatchConfig:
    min_conf_empty: float = 0.5      # EMPTY box must be at least this confident to count
    min_conf_occupied: float = 0.35  # OCCUPIED/PERSON evidence counts at a lower bar (fail-safe)
    min_iou: float = 0.3             # box <-> ROI overlap (IoU) that also counts as "inside"


Roi = tuple[float, float, float, float]  # normalized x1,y1,x2,y2


def _inter(a: Sequence[float], b: Sequence[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _area(a: Sequence[float]) -> float:
    return max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])


def box_in_roi(box: Sequence[float], roi: Roi, min_iou: float) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    if roi[0] <= cx <= roi[2] and roi[1] <= cy <= roi[3]:
        return True
    inter = _inter(box, roi)
    union = _area(box) + _area(roi) - inter
    return union > 0 and inter / union >= min_iou


def classify_seat(boxes: Iterable[dict], roi: Roi, cfg: MatchConfig = MatchConfig()) -> tuple[Obs, float | None]:
    """boxes: detector dicts {"name", "conf", "box":[x1,y1,x2,y2] normalized}. Returns (observation, confidence)."""
    best_occ = best_empty = 0.0
    for b in boxes:
        try:
            if not box_in_roi(b["box"], roi, cfg.min_iou):
                continue
            name, conf = str(b["name"]).upper(), float(b["conf"])
        except (KeyError, IndexError, TypeError, ValueError):
            continue  # malformed box -> ignore, never guess
        if name in ("OCCUPIED", "PERSON") and conf >= cfg.min_conf_occupied:
            best_occ = max(best_occ, conf)
        elif name == "EMPTY" and conf >= cfg.min_conf_empty:
            best_empty = max(best_empty, conf)
        # UNCERTAIN, unknown classes and low-confidence boxes contribute no evidence
    if best_occ > 0:
        return Obs.OCCUPIED, best_occ
    if best_empty > 0:
        return Obs.EMPTY, best_empty
    return Obs.UNKNOWN, None
