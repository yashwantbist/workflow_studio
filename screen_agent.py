"""Live interpretation of a single reviewed application. Never sends input."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import re
import cv2
import vision


def normalized(value):
    return " ".join(value.casefold().split())


def outcome_point(lines, expected):
    text = normalized(expected)
    matches = [
        line
        for line in lines
        if line.score >= 0.90 and normalized(line.text.lstrip("✓✔• ")) == text
    ]
    if len(matches) != 1:
        return None
    line = matches[0]
    return line.x + line.w // 2, line.y + line.h // 2


def plain_button(step):
    return step["action"] == "left" and not any(
        step.get(k) for k in ("keys", "value", "needs_text", "end")
    )


def visual_match(frame, step, staged=None, folder=None):
    """All approved appearances must agree on a single location."""
    choices = (
        [(staged, "Correction", folder)]
        if staged
        else [(step, "Original", None)]
        + [(v, "Memory", None) for v in step.get("variants", [])]
    )
    hits = []
    reason = "No visual match."
    for target, method, path in choices:
        try:
            x, y, score = vision.predict(frame, target, path)
        except vision.Ambiguous:
            raise
        except vision.Uncertain as e:
            reason = str(e)
            continue
        hits.append((score, x, y, method))
    if not hits:
        raise vision.Uncertain(reason)
    score, x, y, method = max(hits)
    if any(abs(x - u) + abs(y - v) > 14 for _, u, v, _ in hits):
        raise vision.Ambiguous("Saved appearances point to different controls.")
    return x, y, score, method


@dataclass
class Proposal:
    x: int
    y: int
    sure: bool
    message: str


def on_button(frame, line):
    """Look for a contrasting, filled rectangular control enclosing the text."""
    x, y, w, h = line.x, line.y, line.w, line.h
    h0, w0 = frame.shape[:2]
    if w < 18 or h < 8 or h > 80 or x < 2 or y < 3 or x + w > w0 or y + h >= h0 - 2:
        return False
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    borders = cv2.Canny(gray, 25, 85)
    contours = cv2.findContours(borders, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    for c in contours:
        l, t, a, b = cv2.boundingRect(c)
        if not (
            w + 6 <= a <= min(600, 5 * w + 32) and h + 5 <= b <= min(145, 5 * h + 18)
        ):
            continue
        if not (l < x + 1 and t < y + 1 and l + a >= x + w - 1 and t + b >= y + h - 1):
            continue
        if (
            abs(2 * x + w - 2 * l - a) > a * 0.38
            or abs(2 * y + h - 2 * t - b) > b * 0.4
        ):
            continue
        if cv2.contourArea(c) < 0.76 * a * b:
            continue
        ink = gray[y : y + h, x : x + w]
        if int(ink.max()) - int(ink.min()) >= 75:
            return True
    return False


# Similar language helps a user find the renamed item. It never authorizes a click.
ALIASES = {
    k: v
    for v, group in enumerate(
        [
            "prepare create build generate make",
            "store save keep",
            "open view show",
            "advance next continue",
            "summary overview report",
            "download export",
            "find search",
            "add new insert",
        ]
    )
    for k in group.split()
}


def similarity(a, b):
    def words(t):
        return {ALIASES.get(w, w) for w in re.findall(r"\w+", t)}

    first, second = words(a), words(b)
    return max(
        SequenceMatcher(None, a, b).ratio(),
        len(first & second) / max(1, len(first | second)),
    )


def choose(step, frame, lines, reference, ambiguous=False):
    if not plain_button(step) or not reference:
        return None
    label = normalized(reference.text)
    if len(label) < 3:
        return None
    same = [l for l in lines if normalized(l.text) == label]
    if len(same) > 1:
        return None
    if same:
        l = same[0]
        sure = (
            not ambiguous
            and min(l.score, reference.score) >= 0.94
            and len(label) >= 5
            and on_button(frame, l)
            and not re.search(
                r"\b(delete|remove|erase|pay|buy|purchase|confirm|submit|send|transfer|publish|authorize|install|allow|approve|reset|sign|exit|close)\b",
                label,
            )
        )
        return Proposal(
            l.x + l.w // 2,
            l.y + l.h // 2,
            sure,
            "Unique button label" if sure else "Check this label",
        )
    options = sorted(
        (
            (similarity(label, normalized(l.text)), i, l)
            for i, l in enumerate(lines)
            if l.score > 0.81
        ),
        reverse=True,
    )
    if (
        not options
        or options[0][0] < 0.6
        or (len(options) > 1 and options[0][0] - options[1][0] < 0.12)
    ):
        return None
    l = options[0][2]
    return Proposal(
        l.x + l.w // 2,
        l.y + l.h // 2,
        False,
        "Possible rename · confirm the highlighted control",
    )


def propose_field(frame, lines, reference, dx, dy):
    """Anchor a labelled input to its current outline, subject to confirmation."""
    matches = [
        l
        for l in lines
        if normalized(l.text) == normalized(reference.text) and l.score > 0.85
    ]
    if len(matches) != 1:
        return None
    line = matches[0]
    boxes = set()
    edges = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 35, 95)
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if not (
            w >= 100
            and w >= 2.5 * h
            and 19 <= h <= 98
            and cv2.contourArea(c) > 0.8 * w * h
        ):
            continue
        if abs(x - line.x) > 32 or not -3 <= y - line.y - line.h <= 42:
            continue
        if not (y < line.y + dy < y + h and x < line.x + dx < x + w):
            continue
        boxes.add((x + min(max(dx, 16), w - 16), y + h // 2))
    if not boxes:
        return None
    x, y = min(boxes)
    if any(abs(u - x) + abs(v - y) > 8 for u, v in boxes):
        return None
    return Proposal(x, y, False, "Possible field · verify before typing")


class Reader:
    def __init__(self):
        from understand import local_ocr

        self.engine = local_ocr()

    def outcome(self, frame, expected):
        from understand import read_text

        lines = read_text(self.engine, frame)
        return outcome_point(lines, expected)

    def propose(self, step, frame, ambiguous=False):
        from understand import read_text, SENSITIVE

        ref = cv2.imread(str(vision.TARGETS / (step["asset"] + ".png")))
        if ref is None or step["action"] != "left":
            return None
        refs = read_text(self.engine, cv2.resize(ref, None, fx=2, fy=2))
        x, y = step["dx"] * 2, step["dy"] * 2
        if step.get("value") or step.get("needs_text"):
            labels = [
                l
                for l in refs
                if 0 < y - l.y - l.h <= 160
                and 0 < x - l.x <= 500
                and l.score > 0.85
                and not SENSITIVE.search(l.text)
            ]
            if not labels:
                return None
            field = max(labels, key=lambda l: l.y)
            return propose_field(
                frame,
                read_text(self.engine, frame),
                field,
                (x - field.x) // 2,
                (y - field.y) // 2,
            )
        refs = [
            l
            for l in refs
            if l.x - 15 <= x <= l.x + l.w + 15
            and l.y - 10 <= y <= l.y + l.h + 10
            and not SENSITIVE.search(l.text)
        ]
        if len(refs) != 1:
            return None
        line = refs[0]
        # A clipped patch may have lost part of the original label.
        if line.x <= 3 or line.x + line.w >= ref.shape[1] * 2 - 3:
            ambiguous = True
        if step.get("detected") and normalized(step["label"]) != normalized(line.text):
            line.text = step["label"]
            ambiguous = True
        return choose(step, frame, read_text(self.engine, frame), line, ambiguous)


def remember(flow, updates, stage):
    """Commit only successful supervised corrections. Keep up to three per step."""
    if not updates:
        return []
    stage = Path(stage)
    retired = []
    for i, variant in updates.items():
        step = flow["steps"][i]
        for suffix in (".png", ".npz"):
            name = variant["asset"] + suffix
            (stage / name).replace(vision.TARGETS / name)
        versions = step.setdefault("variants", [])
        versions.insert(0, variant)
        retired.extend(versions[3:])
        del versions[3:]
    return retired
