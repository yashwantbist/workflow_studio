"""Temporal screen observations. This module never injects events or reads the live desktop."""

from dataclasses import dataclass
from functools import lru_cache
from bisect import bisect_right
import subprocess
from pathlib import Path

import cv2 as cv
import numpy as np
import imageio_ffmpeg

cv.setNumThreads(2)
HZ = 8
MAX_SECONDS = 900
MAX_ACTIONS = 80


@dataclass
class Cue:
    frame: int
    x: int
    y: int
    reason: str
    strength: int
    sound: bool = False
    action: str = "left"


def audio_cues(path):
    """Detect short isolated onsets in a mono mix. Audio never creates a click by itself."""
    fmt = "mov" if Path(path).suffix == ".mp4" else "matroska"
    try:
        proc = subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                fmt,
                "-i",
                str(path),
                "-t",
                str(MAX_SECONDS),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "8000",
                "-f",
                "s16le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=35,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    a = np.frombuffer(proc.stdout, dtype="<i2")
    if len(a) < 800:
        return None
    chunks = a[: len(a) // 80 * 80].reshape(-1, 80).astype(np.float32)
    levels = np.sqrt((chunks**2).mean(axis=1))
    floor = cv.blur(levels[:, None], (1, 25))[:, 0]
    peaks = np.flatnonzero(
        (levels > np.maximum(180, 4 * floor))
        & (levels == cv.dilate(levels[:, None], np.ones((7, 1), np.uint8))[:, 0])
    )
    return np.unique(np.rint(peaks * HZ / 100).astype(int))


def frames(path, with_original=False):
    """Bounded, sequential sampling, including WebM clips with no duration metadata."""
    cap = cv.VideoCapture(str(path), cv.CAP_FFMPEG)
    try:
        fps = cap.get(cv.CAP_PROP_FPS)
        w, h = cap.get(cv.CAP_PROP_FRAME_WIDTH), cap.get(cv.CAP_PROP_FRAME_HEIGHT)
        if not cap.isOpened() or not (
            1 <= fps <= 240
            and 80 <= w <= 7680
            and 80 <= h <= 4320
            and w * h <= 16000000
        ):
            raise ValueError(
                "Unsupported video dimensions or codec. Use a standard MP4 or WebM."
            )
        scale = min(1, 1600 / max(w, h))
        expected = cap.get(cv.CAP_PROP_FRAME_COUNT) / fps
        limit = MAX_SECONDS * HZ
        n = k = 0
        while cap.grab():
            t = cap.get(cv.CAP_PROP_POS_MSEC) / 1000
            if not np.isfinite(t) or (n > 0 and t <= 0):
                t = n / fps
            n += 1
            if t >= MAX_SECONDS or n > fps * MAX_SECONDS + 5:
                raise ValueError(
                    "Split recordings longer than 15 minutes before analysis."
                )
            if t * HZ + 0.001 < k:
                continue
            ok, im = cap.retrieve()
            if not ok:
                break
            original = im
            if scale < 1:
                im = cv.resize(
                    im, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA
                )
            while k <= min(limit - 1, int(t * HZ + 0.001)):
                total = (
                    int(min(limit, expected * HZ)) if 0 < expected <= MAX_SECONDS else 0
                )
                yield (k, im, total, original) if with_original else (k, im, total)
                k += 1
        if k < 3:
            raise ValueError("Too few frames. Use a longer clip with visible actions.")
    finally:
        cap.release()


def changes(a, b):
    delta = cv.absdiff(a, b)
    mask = cv.threshold(delta, 31, 255, cv.THRESH_BINARY)[1]
    count = cv.countNonZero(mask)
    if count < 10:
        return [], 0
    blobs = cv.findContours(
        cv.dilate(mask, np.ones((4, 4), np.uint8)),
        cv.RETR_EXTERNAL,
        cv.CHAIN_APPROX_SIMPLE,
    )[0]
    boxes = [cv.boundingRect(c) for c in blobs if cv.contourArea(c) > 28]
    boxes.sort(key=lambda b: -b[2] * b[3])
    return boxes[:80], count


@lru_cache(maxsize=1)
def pointers():
    # Curved desktop cursors vary. Only high-contrast pointer shapes become candidates.
    out = []
    for size in (16, 21, 26, 32):
        pts = (
            np.array([(2, 1), (2, 22), (7, 17), (11, 25), (15, 23), (11, 15), (19, 15)])
            * size
            / 26
        )
        pts = np.rint(pts).astype(np.int32)
        for fill in (0, 255):
            canvas = np.full((size + 2, size), 128, np.uint8)
            cv.fillPoly(canvas, [pts], fill)
            cv.polylines(canvas, [pts], True, 255 - fill, max(1, round(size / 21)))
            out.append(canvas)
    return out


def arrow(gray, x, y, w, h):
    l, t = max(0, x - 8), max(0, y - 8)
    roi = gray[t : y + h + 9, l : x + w + 9]
    best = (0.67, None)
    for pattern in pointers():
        if pattern.shape[0] > roi.shape[0] or pattern.shape[1] > roi.shape[1]:
            continue
        # Mask out the desktop background around the pointer.
        valid = pattern != 128
        r = cv.matchTemplate(
            roi, pattern, cv.TM_CCOEFF_NORMED, mask=valid.astype(np.uint8)
        )
        r[~np.isfinite(r)] = -1
        _, s, _, (px, py) = cv.minMaxLoc(r)
        if best[0] < s <= 1.001:
            obs = roi[py : py + pattern.shape[0], px : px + pattern.shape[1]]
            if obs[valid].std() > 58:
                best = (s, (l + px + 1, t + py + 1))
    return best[1]


def halo(im, boxes):
    """Find small pointer halos which expand on a click, including partially occluded rings."""
    H, W = im.shape[:2]
    seen = set()
    for x, y, w, h in boxes[:20]:
        if w > 100 or h > 88 or max(w, h) < 10:
            continue
        l, t = max(0, x - 19), max(0, y - 19)
        roi = im[t : y + h + 19, l : x + w + 19]
        blue = cv.inRange(roi, (159, 20, 45), (255, 154, 183))
        for c in cv.findContours(blue, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
            a, b, r, s = cv.boundingRect(c)
            if not (13 <= r <= 40 and abs(s - r) <= 5):
                continue
            cx, cy = round(a + (r - 1) / 2), round(b + (s - 1) / 2)
            if min(roi[cy, cx]) < 166:
                continue
            if not (0.53 < cv.contourArea(c) / (r * s) < 0.92):
                continue
            seen.add((l + cx, t + cy, r))
    return seen


def light_pointer(im, boxes):
    """Lost track on a similarly colored button? Follow the bright central tip."""
    for x, y, w, h in boxes[:16]:
        if not (8 < w < 60 and 8 < h < 58):
            continue
        l, t = max(0, x - 20), max(0, y - 20)
        roi = im[t : y + h + 21, l : x + w + 21]
        centers = cv.inRange(roi, (190, 190, 190), (255, 255, 255))
        for c in cv.findContours(centers, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)[0]:
            a, b, r, s = cv.boundingRect(c)
            if not (
                6 <= r <= 11
                and 6 <= s <= 11
                and abs(s - r) <= 2
                and cv.contourArea(c) > 23
            ):
                continue
            u, v = round(a + (r - 1) / 2), round(b + (s - 1) / 2)
            if min(u, v, roi.shape[0] - v, roi.shape[1] - u) < 16:
                continue
            for dist in [14, 7]:
                pts = np.array(
                    [
                        (u + round(np.cos(th) * dist), v + round(np.sin(th) * dist))
                        for th in np.arange(0, 6.28, 0.39)
                    ]
                )
                b0, g0, r0 = roi[pts[:, 1], pts[:, 0]].astype(float).T
                if np.mean((b0 > 222) & (g0 < 126) & (r0 > 80) & (r0 < 164)) > 0.66:
                    return l + u, t + v, dist
    return None


def scan(path, report):
    sounds = audio_cues(path)
    events = []
    expanding = []
    dwell = None
    small = []
    big = set()
    buttons = []
    fields = []
    prev = None
    textlines = []
    ticks = 0

    def add(k, x, y, reason, strength):
        sound = sounds is not None and bool(np.any(np.abs(sounds - k) <= 1))
        events.append(Cue(int(k), int(x), int(y), reason, strength, sound))

    for k, im, total in frames(path):
        if k % 16 == 0:
            report(
                "Tracking pointer and screen changes",
                int(5 + 46 * k / max(total, k + 80)),
            )
        ticks = k + 1
        gray = cv.cvtColor(im, cv.COLOR_BGR2GRAY)
        if prev is None:
            prev = gray
            continue
        boxes, count = changes(gray, prev)
        prev = gray
        if not boxes:
            continue
        if count > gray.size * 0.14:
            big.add(k)
        if len(boxes) < 10:
            # Short button state reversals and thin focus outlines can be visible
            # even in recordings which deliberately omit the OS mouse pointer.
            for x, y, w, h in boxes:
                if (
                    85 <= w <= 840
                    and 22 <= h <= 85
                    and w >= 1.65 * h
                    and y < 0.82 * gray.shape[0]
                ):
                    if k and count < 0.42 * w * h and w > 3 * h:
                        fields.append((k, x, y, w, h))
                    if w < 430 and w < 6 * h and count > 0.45 * w * h:
                        buttons.append((k, x, y, w, h))
        dot = light_pointer(im, boxes)
        if dot:
            if dot[2] == 14:
                add(k, dot[0], dot[1], "Click halo", 3)
                dwell = None
            else:
                dwell = (k, dot[0], dot[1])
        for cx, cy, r in halo(im, boxes):
            if r >= 26:
                if not any(
                    k - j < 5 and abs(cx - u) + abs(cy - v) < 9 for j, u, v in small
                ):
                    add(k, cx, cy, "Click halo", 3)
                small.append((k, cx, cy))
            elif r < 25 and dot:
                if not dwell or abs(dwell[1] - cx) + abs(dwell[2] - cy) > 10:
                    dwell = (k, cx, cy)
        small = small[-30:]
        for x, y, w, h in boxes[:22]:
            cx, cy = x + w // 2, y + h // 2
            if 12 <= w <= 58 and 0.68 * w <= h <= 1.25 * w:
                expanding.append((k, cx, cy, w))
            if 10 <= h <= 38 and 6 <= w <= 110 and len(boxes) <= 6:
                textlines.append((k, x, y, w, h))
            if (
                10 <= w <= 40
                and 14 <= h <= 45
                and 0.43 <= w / h <= 1.05
                and count < gray.size * 0.04
                and len(boxes) <= 15
            ):
                pt = arrow(gray, x, y, w, h)
                if pt and (
                    not dwell or abs(dwell[1] - pt[0]) + abs(dwell[2] - pt[1]) > 6
                ):
                    dwell = (k, *pt)
        if dwell:
            j, px, py = dwell
            if 1 <= k - j <= 10 and (
                count > 300
                or (count > 100 and sounds is not None and np.any(abs(sounds - k) <= 1))
            ):
                # A UI response near a parked pointer, not mere cursor travel.
                local = any(
                    x - 55 < px < x + w + 55
                    and y - 85 < py < y + h + 85
                    and (w >= 47 or h >= 60)
                    for x, y, w, h in boxes
                )
                if local or (count > gray.size * 0.08 and k - j <= 4):
                    add(k, px, py, "Pointer pause and interface change", 2)
        if (
            len(fields) + len(buttons) > 4000
            or len(expanding) > 25000
            or len(events) > 1200
        ):
            raise ValueError("Too many transitions. Trim the clip to one task.")
    # Three concentric, growing frames distinguish ripples from stationary icons.
    for n, (k, x, y, w) in enumerate(expanding):
        near = [
            (j, d)
            for j, u, v, d in expanding[n + 1 : n + 60]
            if 0 < j - k <= 4 and abs(u - x) + abs(v - y) <= 5 and d >= w + 2
        ]
        if len(set(j for j, _ in near)) >= 2 and max(d for _, d in near) >= w + 7:
            add(k, x, y, "Expanding click ring", 3)
    # A brief global transition can hide the start of a click animation.
    for n, (k, x, y, w) in enumerate(expanding):
        if (
            k - 1 in big
            and w < 29
            and any(
                0 < j - k <= 2 and abs(u - x) + abs(v - y) < 7 and d >= w + 3
                for j, u, v, d in expanding[n + 1 : n + 52]
            )
        ):
            add(k - 1, x, y, "Click ring at a scene change", 2)
    for i, (k, x, y, w, h) in enumerate(buttons):
        if any(
            abs(e.frame - k) <= 4
            and x - 15 <= e.x <= x + w + 15
            and y - 15 <= e.y <= y + h + 15
            for e in events
        ):
            continue
        if any(
            1 <= j - k <= 6 and abs(x - u) + abs(y - v) + abs(w - b) + abs(h - d) < 15
            for j, u, v, b, d in buttons[i + 1 : i + 16]
        ):
            add(k, x + w // 2, y + h // 2, "Button press and release", 2)
    line_times = [row[0] for row in textlines]
    for k, x, y, w, h in fields:
        if any(
            -5 <= e.frame - k <= 13
            and x - 15 <= e.x <= x + w + 15
            and y - 15 <= e.y <= y + h + 15
            for e in events
        ):
            continue
        local = textlines[
            bisect_right(line_times, k) : bisect_right(line_times, k + 18)
        ]
        if any(x <= u < x + w and y <= v <= y + h for j, u, v, b, d in local):
            add(k, x + min(60, w // 3), y + h // 2, "Field focus and new text", 2)
    # Cursorless text entry: several growing fragments along a stable text baseline.
    for i, (k, x, y, w, h) in enumerate(textlines):
        if len(events) > 1200:
            raise ValueError("Too many events. Trim this video to one task.")
        if any(
            abs(e.frame - k) <= 14 and abs(e.y - (y + h // 2)) < 45
            for e in events[-100:]
        ):
            continue
        near = [
            (j, u)
            for j, u, v, b, d in textlines[i + 1 : i + 22]
            if 1 <= j - k <= 10 and abs(v - y) < 6 and x + 5 < u < x + w + 180
        ]
        if (
            len(set(j for j, _ in near)) >= 3
            and max(u for _, u in near) > x + 16
            and w <= 35
        ):
            add(k, x + 8, y + h // 2, "Growing text line", 1)
    merged = []
    for e in sorted(events, key=lambda e: (-e.strength, e.frame)):
        if any(
            abs(e.frame - other.frame) <= 6
            and abs(e.x - other.x) + abs(e.y - other.y) <= 32
            for other in merged
        ):
            continue
        merged.append(e)
    merged.sort(key=lambda e: e.frame)
    if len(merged) > MAX_ACTIONS:
        raise ValueError(
            "More than 80 possible actions. Trim the video to a shorter task."
        )
    return merged, ticks, sounds


def region(im, x, y, rx=320, ry=128):
    l = max(0, x - rx)
    t = max(0, y - ry)
    return im[t : y + ry, l : x + rx].copy(), x - l, y - t
