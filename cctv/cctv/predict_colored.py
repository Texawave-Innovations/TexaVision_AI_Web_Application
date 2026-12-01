"""CCTV Seat Occupancy Detection - common prediction engine (images and videos).

Always draws with the permanent Roboflow class colors. Ultralytics' own plotting
(results.plot / save=True) is never used, and the trained model is never modified.

Usage (one command for everything):
    python predict_colored.py --source <image | video | folder>

Detection settings are the same as the original baseline run:
    best.pt, imgsz=640, conf=0.25, device=0 (GPU; aborts instead of falling back to CPU).
Each run writes to a NEW folder (runs/detect/predict_colored, predict_colored2, ...),
so earlier outputs are never overwritten.
"""
import argparse
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

# ---- Permanent class mapping: class id -> (name, Roboflow hex color) -------------
CLASSES = {
    0: ("EMPTY", "#FF0026"),
    1: ("OCCUPIED", "#00D747"),
    2: ("PERSON", "#2457E6"),
    3: ("UNCERTAIN", "#D7FF00"),
}
DEFAULT_MODEL = "runs/detect/runs/cctv/yolov8s_v13_baseline/weights/best.pt"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".m4v"}


def hex_to_bgr(h):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (b, g, r)


def text_color(bgr):
    """Black or white label text, whichever is readable on the class-colored background."""
    b, g, r = bgr
    return (0, 0, 0) if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else (255, 255, 255)


def draw(img, boxes):
    """Draw boxes + 'NAME 0.93' labels in the Roboflow colors onto img (BGR, in place)."""
    for box in boxes:
        name, hexcol = CLASSES[int(box.cls)]
        color = hex_to_bgr(hexcol)
        x1, y1, x2, y2 = (int(round(v)) for v in box.xyxy[0].tolist())
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        label = f"{name} {float(box.conf):.2f}"
        (tw, th), base = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        top = max(y1 - th - base - 4, 0)
        cv2.rectangle(img, (x1, top), (x1 + tw + 6, top + th + base + 4), color, -1)
        cv2.putText(img, label, (x1 + 3, top + th + 1), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    text_color(color), 1, cv2.LINE_AA)
    return img


def load_model(path, device):
    if str(device) != "cpu" and not torch.cuda.is_available():
        raise SystemExit("CUDA is not available - refusing to fall back to CPU. "
                         "Pass --device cpu explicitly if you really want CPU.")
    model = YOLO(path)
    expected = {i: n for i, (n, _) in CLASSES.items()}
    if {int(k): v for k, v in model.names.items()} != expected:
        raise SystemExit(f"Class-name mismatch: model has {model.names}, expected {expected}")
    return model


def new_output_dir(base):
    base = Path(base)
    d, n = base, 1
    while d.exists():
        n += 1
        d = base.with_name(f"{base.name}{n}")
    d.mkdir(parents=True)
    return d


def predict(model, frame_or_path, a):
    return model.predict(frame_or_path, imgsz=a.imgsz, conf=a.conf, device=a.device,
                         save=False, verbose=False)[0]


def run_image(model, path, out, a):
    r = predict(model, str(path), a)
    cv2.imwrite(str(out / path.name), draw(r.orig_img.copy(), r.boxes))
    print(f"{path.name[:40]}: " + ", ".join(
        f"{CLASSES[int(b.cls)][0]} {float(b.conf):.2f}" for b in r.boxes))


def run_video(model, path, out, a):
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dest = out / (path.stem + ".mp4")
    writer = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not writer.isOpened():
        dest = out / (path.stem + ".avi")
        writer = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
    n, counts = 0, {i: 0 for i in CLASSES}
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        r = predict(model, frame, a)
        for b in r.boxes:
            counts[int(b.cls)] += 1
        writer.write(draw(frame, r.boxes))
        n += 1
        if n % 50 == 0:
            print(f"  {path.name}: {n}/{total} frames")
    cap.release(); writer.release()
    print(f"{path.name}: {n} frames @ {fps:.1f} fps -> {dest.name}; detections " +
          ", ".join(f"{CLASSES[i][0]}={c}" for i, c in counts.items()))


def main():
    ap = argparse.ArgumentParser(description="Roboflow-colored YOLO prediction for images and videos")
    ap.add_argument("--source", required=True, help="image, video, or folder of images/videos")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--out", default="runs/detect/predict_colored", help="base output folder (a new numbered one is created per run)")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="0")
    ap.add_argument("--limit", type=int, default=0, help="only the first N files (0 = all)")
    a = ap.parse_args()

    src = Path(a.source)
    if not src.exists():
        raise SystemExit(f"Source not found: {src}")
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in IMAGE_EXT | VIDEO_EXT) if src.is_dir() else [src]
    if a.limit:
        files = files[:a.limit]
    if not files:
        raise SystemExit("No image/video files found in source.")
    bad = [p for p in files if p.suffix.lower() not in IMAGE_EXT | VIDEO_EXT]
    if bad:
        raise SystemExit(f"Unsupported file type: {bad[0].suffix}")

    model = load_model(a.model, a.device)
    out = new_output_dir(a.out)
    print(f"Output folder: {out}")
    for p in files:
        (run_video if p.suffix.lower() in VIDEO_EXT else run_image)(model, p, out, a)


if __name__ == "__main__":
    main()
