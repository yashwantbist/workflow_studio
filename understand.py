"""Learn a review-only workflow from a video, without access to desktop input."""

import json, re, sys
from dataclasses import dataclass
from pathlib import Path
import cv2 as cv
import numpy as np
import vision
from perception import HZ, frames, scan, region

SENSITIVE = re.compile(
    r"password|passcode|credit.?card|cvv|secret|token|verification code|one.time|\bpin\b|\botp\b|api.?key|••|\*\*|(?:\d[ -]?){6,}",
    re.I,
)
KEYS = {
    "return": "enter",
    "enter": "enter",
    "tab": "tab",
    "space": "space",
    "home": "home",
    "end": "end",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
}


@dataclass
class Line:
    text: str
    score: float
    x: int
    y: int
    w: int
    h: int


def read_text(engine, im):
    if min(im.shape[:2]) < 12:
        return []
    result = engine(im, use_cls=False)
    if result.txts is None or result.boxes is None:
        return []
    lines = []
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        if score < 0.65:
            continue
        text = " ".join(text.split()).strip()
        if not text:
            continue
        x, y, w, h = cv.boundingRect(box.astype(np.int32))
        lines.append(Line(text[:250], float(score), x, y, w, h))
    return lines


def label_distance(line, x, y):
    return abs(line.y + line.h // 2 - y) + 0.3 * max(0, line.x - x, x - line.x - line.w)


def line_at(lines, x, y):
    best = min(lines, key=lambda row: label_distance(row, x, y), default=None)
    return best if best and label_distance(best, x, y) < 30 else None


def edit_box(crop, x, y):
    """Search for long horizontal input borders on both sides of the pointer."""
    gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(gray, 40, 120)
    horiz = cv.morphologyEx(edges, cv.MORPH_OPEN, np.ones((1, 62), np.uint8))
    ys = []
    for c in cv.findContours(horiz, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)[0]:
        l, t, w, h = cv.boundingRect(c)
        if l <= x <= l + w and abs(y - t) < 57 and w >= 100:
            ys.append(t)
    return any(15 < b - a < 78 and a < y < b for a in ys for b in ys)


def normalize_value(text):
    return text.strip().strip("|┃").strip()


def infer_text(engine, pre, post, x, y, lines, cue):
    """Confirm a visible text change against a pre-action image and editable-area geometry."""
    prev = line_at(lines, x, y)
    a, b = cv.cvtColor(pre, cv.COLOR_BGR2GRAY), cv.cvtColor(post, cv.COLOR_BGR2GRAY)
    if a.shape != b.shape:
        return False, "", []
    diff = cv.absdiff(a, b)
    strip = diff[max(0, y - 18) : y + 18, :]
    if np.count_nonzero(strip > 38) < 40:
        return False, "", []
    field = (
        edit_box(pre, x, y) or edit_box(post, x, y) or cue.reason == "Growing text line"
    )
    if not field or np.mean(diff > 32) > 0.28:
        return False, "", []
    after = read_text(engine, post)
    row = line_at(after, x, y)
    if not row or abs(row.y + row.h / 2 - y) > 20:
        return False, "", []
    value = normalize_value(row.text)
    before = normalize_value(prev.text) if prev else ""
    if value == before or not value or value in ("I", "l", "O", "0", "o", "1"):
        return False, "", []
    if any(normalize_value(l.text) == value and abs(l.y - row.y) < 24 for l in lines):
        return False, "", []
    if (
        prev
        and cue.reason != "Growing text line"
        and abs(prev.y + prev.h // 2 - y) < 19
    ):
        # A selected dropdown option or a renamed button is not proof of typing.
        if not re.search(
            r"search|type|enter|write|find|filter|name|email|\.\.\.", before, re.I
        ):
            return False, "", []
    ink = strip[:, max(0, row.x) : row.x + row.w]
    if np.count_nonzero(ink > 40) < 40:
        return False, "", []
    if (
        SENSITIVE.search(" ".join([l.text for l in lines] + [value]))
        or row.score < 0.88
        or not any(c.isalnum() for c in value)
    ):
        return True, "", ["Text entry detected · supply a safe value"]
    return True, value, ["New text in a field"]


def find_key_badges(engine, im, old):
    """Only new, isolated on-screen key indicators count. Generic UI text cannot emit shortcuts."""
    if im.shape != old.shape:
        return []
    delta = cv.absdiff(im, old)
    g = cv.cvtColor(delta, cv.COLOR_BGR2GRAY)
    mask = cv.morphologyEx(
        (g > 42).astype(np.uint8), cv.MORPH_CLOSE, np.ones((8, 10), np.uint8)
    )
    keys = []
    for c in sorted(
        cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0],
        key=cv.contourArea,
        reverse=True,
    )[:5]:
        x, y, w, h = cv.boundingRect(c)
        if not (
            32 <= w <= 210
            and 21 <= h <= 82
            and 1.2 <= w / h <= 6
            and cv.contourArea(c) > w * h * 0.68
        ):
            continue
        patch = im[max(0, y - 4) : y + h + 4, max(0, x - 4) : x + w + 4]
        new = read_text(engine, patch)
        if len(new) != 1 or new[0].score < 0.86:
            continue
        m = re.fullmatch(
            r"(?:\[|⟨|key\s*[:·]?\s*)(enter|tab|return|left|right|up|down|space|home|end)(?:\]|⟩)?",
            new[0].text.strip(),
            re.I,
        )
        if m:
            keys.append(KEYS[m.group(1).lower()])
    return keys


def contexts(path, events, ticks):
    """One sequential pass. Store short crops, never a movie's worth of frames."""
    requested = {}
    for i, e in enumerate(events):
        start = max(0, e.frame - 5, events[i - 1].frame + 2 if i else 0)
        start = min(start, max(0, e.frame - 1))
        end = min(
            ticks - 1,
            events[i + 1].frame - 1 if i + 1 < len(events) else ticks - 1,
            e.frame + 48,
        )
        requested.setdefault(start, []).append((i, False))
        requested.setdefault(end, []).append((i, True))
    data = [{} for _ in events]
    previous = None
    key_regions = []
    for k, im, _, original in frames(path, with_original=True):
        for i, after in requested.get(k, []):
            e = events[i]
            data[i][after] = region(im, e.x, e.y)
            # Keep a native-resolution exemplar for desktop matching. OCR and
            # pointer analysis use the same downsampled coordinates on both passes.
            if not after and im is not original:
                x = round((e.x + 0.5) * original.shape[1] / im.shape[1] - 0.5)
                y = round((e.y + 0.5) * original.shape[0] / im.shape[0] - 0.5)
                data[i]["native"] = region(original, x, y)

        bottom = im[int(im.shape[0] * 0.78) :]
        if (
            previous is not None
            and previous.shape == bottom.shape
            and len(key_regions) < 100
        ):
            d = cv.absdiff(
                cv.cvtColor(previous, cv.COLOR_BGR2GRAY),
                cv.cvtColor(bottom, cv.COLOR_BGR2GRAY),
            )
            if 600 <= cv.countNonZero((d > 40).astype(np.uint8)) <= 20000:
                # Store only the changed area, not the entire strip.
                bx, by, bw, bh = cv.boundingRect((d > 40).astype(np.uint8))
                if 30 < bw <= 220 and 17 < bh <= 88:
                    part = np.s_[
                        max(0, by - 6) : by + bh + 6, max(0, bx - 6) : bx + bw + 6
                    ]
                    key_regions.append((k, bottom[part].copy(), previous[part].copy()))
        previous = bottom.copy()
    return data, key_regions


def local_ocr():
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            "Global.log_level": "error",
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
    )


def understand(path, report):
    report("Listening for input sounds", 2)
    events, ticks, sounds = scan(path, report)
    meta = dict(
        duration_ms=int(ticks * 1000 / HZ),
        audio=sounds is not None,
        model="PP-OCRv6 + visual and audio timing",
        fps=HZ,
    )
    if not events:
        return dict(steps=[], summary=meta)
    report("Comparing before and after frames", 55)
    data, badges = contexts(path, events, ticks)
    engine = local_ocr()
    keys = [[] for _ in events]
    for at, im, old in badges:
        which = next(
            (j for j in reversed(range(len(events))) if events[j].frame <= at), None
        )
        if which is not None and len(keys[which]) < 8:
            keys[which].extend(find_key_badges(engine, im, old))
    steps = []
    for i, (e, regions) in enumerate(zip(events, data)):
        report(
            f"Reading control {i + 1} of {len(events)}", 60 + int(37 * i / len(events))
        )
        pre, x, y = regions[False]
        post = regions[True][0]
        lines = read_text(engine, pre)
        target = line_at(lines, x, y)
        typing, value, why = infer_text(engine, pre, post, x, y, lines, e)
        if e.reason in ("Growing text line", "Field focus and new text") and not typing:
            continue
        if typing and not target:
            options = [l for l in lines if 10 < y - l.y < 100 and abs(l.x - x) < 260]
            target = min(options, key=lambda l: abs(l.y - y), default=None)
        name = (
            target.text
            if target and not SENSITIVE.search(target.text)
            else ("Text field" if typing else "Visual control")
        )
        hints = [e.reason]
        if e.sound:
            hints.append("Sound at the same time")
        if target:
            hints.append("Label read from video")
        hints.extend(why)
        if keys[i]:
            hints.append("Visible key indicator")
        item = vision.learn_target(*regions.get("native", regions[False]))
        confidence = (
            "Strong"
            if e.strength >= 3 and target or (e.sound and target)
            else "Possible"
            if e.strength == 1 or not target
            else "Likely"
        )
        steps.append(
            dict(
                kind="desktop",
                action=e.action,
                label=name[:72],
                scope={"app": "", "title": ""},
                ms=round(e.frame * 1000 / HZ),
                keys=keys[i][:8],
                value=value,
                needs_text=typing,
                detected=True,
                evidence=hints,
                confidence=confidence,
                **item,
            )
        )
    return dict(steps=steps, summary=meta)


def main():
    job = json.loads(sys.stdin.readline())
    vision.TARGETS = Path(job["stage"])

    def notify(label, percent):
        print(json.dumps(dict(stage=label, percent=percent)), flush=True)

    try:
        result = understand(Path(job["path"]), notify)
        print(json.dumps({"result": result}), flush=True)
    except ValueError as exc:
        print(json.dumps({"error": str(exc)[:150]}), flush=True)
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        print(
            json.dumps(
                {
                    "error": "Could not analyze this recording. Check the codec and local OCR installation."
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
