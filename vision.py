"""Local target learning. Only compact target crops and hard negatives are retained."""

from uuid import uuid4
import numpy as np
import cv2
from memory import HOME

cv2.setNumThreads(2)
TARGETS = HOME / "targets"
TARGETS.mkdir(mode=0o700, exist_ok=True)
SCALES = (1.0, 0.9, 1.1, 0.8, 1.25)


class Uncertain(ValueError):
    pass


class Ambiguous(Uncertain):
    pass


def feature(patch):
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (48, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    small -= small.mean()
    edges = cv2.Canny(gray, 45, 120)
    detail = cv2.resize(edges, (48, 24), interpolation=cv2.INTER_AREA).astype(
        np.float32
    )
    descriptor = np.stack([v / (np.linalg.norm(v) + 1e-6) for v in (small, detail)])
    return (descriptor / (np.linalg.norm(descriptor) + 1e-6)).flatten()


def peaks(img, template, limit):
    h, w = template.shape[:2]
    if min(img.shape[0] - h, img.shape[1] - w) < 0:
        return
    response = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    for _ in range(limit):
        _, score, _, (x, y) = cv2.minMaxLoc(response)
        if score < 0.25:
            break
        yield score, x, y
        response[
            max(0, y - h // 3) : y + h // 3 + 1, max(0, x - w // 3) : x + w // 3 + 1
        ] = -2


def learn_target(frame, x, y, wide=False, directory=None):
    """Train an exemplar classifier against visually similar regions in this frame."""
    directory = directory or TARGETS
    height, width = frame.shape[:2]
    rx, ry = (168, 86) if wide else (88, 42)
    left, top = max(0, x - rx), max(0, y - ry)
    patch = frame[top : y + ry, left : x + rx].copy()
    h, w = patch.shape[:2]
    if w < 36 or h < 20 or not (0 <= x < width and 0 <= y < height):
        raise Uncertain("Choose a point inside the target window.")
    name = uuid4().hex
    if not cv2.imwrite(str(directory / (name + ".png")), patch):
        raise ValueError("Cannot store learned target.")
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    tile = gray[top : top + h, left : left + w]
    negatives = []
    issue = ""
    if tile.std() < 7 or np.count_nonzero(cv2.Canny(tile, 45, 120)) < 35:
        issue = "Too little visual detail. Choose a nearby label or icon."
    else:
        for score, nx, ny in peaks(gray, tile, 8):
            if abs(nx - left) < w // 3 and abs(ny - top) < h // 3:
                continue
            if score > 0.955:
                issue = "Multiple similar targets. Choose a more distinctive point."
            negatives.append(feature(frame[ny : ny + h, nx : nx + w]))
    if issue and not wide:
        discard({"asset": name}, directory)
        return learn_target(frame, x, y, True, directory)
    np.savez_compressed(
        directory / (name + ".npz"),
        positive=feature(patch),
        negative=np.array(negatives, dtype=np.float32),
    )
    return dict(asset=name, dx=x - left, dy=y - top, issue=issue)


def discard(step, directory=None):
    directory = directory or TARGETS
    for target in (step, step.get("end", {}), *step.get("variants", [])):
        if target.get("asset"):
            for extension in (".png", ".npz"):
                (directory / (target["asset"] + extension)).unlink(missing_ok=True)


def predict(frame, step, directory=None):
    directory = directory or TARGETS
    if step.get("issue"):
        raise Uncertain(step["issue"])
    name = step["asset"]
    template = cv2.imread(str(directory / (name + ".png")))
    if template is None:
        raise Uncertain("Missing target. Record this step again.")
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    src = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    candidates = []
    for scale in SCALES:
        tile = cv2.resize(src, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        h, w = tile.shape[:2]
        for score, x, y in peaks(gray, tile, 3):
            if score > 0.77:
                candidates.append(
                    (
                        score,
                        x + round(step["dx"] * scale),
                        y + round(step["dy"] * scale),
                        x,
                        y,
                        w,
                        h,
                    )
                )
    if not candidates:
        raise Uncertain("Target not found. Restore the recorded app state and scale.")
    candidates.sort(reverse=True)
    score, px, py, x, y, w, h = candidates[0]
    if score < 0.86:
        raise Uncertain("Visual match is too weak to act.")
    if any(
        score - s < 0.065 and (abs(u - px) > 18 or abs(v - py) > 14)
        for s, u, v, *_ in candidates[1:]
    ):
        raise Ambiguous("Two controls look alike. No action taken.")
    match = frame[y : y + h, x : x + w]
    feat = feature(match)
    with np.load(directory / (name + ".npz"), allow_pickle=False) as model:
        similarity = float(feat @ model["positive"])
        rival = (
            float(np.max(model["negative"] @ feat)) if model["negative"].size else -1
        )
    delta = cv2.absdiff(match, cv2.resize(template, (w, h)))
    if similarity < 0.81 or similarity - rival < 0.025 or float(delta.mean()) > 22:
        raise Uncertain("The target appearance has changed. No action taken.")
    return px, py, round(score, 3)
