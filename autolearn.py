"""Single local analysis queue. A media import can only create an unapproved draft."""

import asyncio, json, os, sys, shutil, tempfile
from pathlib import Path
from uuid import uuid4
import memory as db
from memory import ROOT, HOME, MEDIA, now

TASKS = {}
SERIAL = None


def initialize():
    global SERIAL
    SERIAL = asyncio.Semaphore(1)
    for clip in db.all_items("flow"):
        if clip.get("analysis", {}).get("status") in ("working", "queued"):
            update(
                clip["id"],
                "failed",
                "Analysis interrupted. Retry from the video library.",
            )


def update(key, status, stage, percent=0, **extra):
    clip = db.get("flow", key)
    if clip:
        clip["analysis"] = dict(status=status, stage=stage, percent=percent, **extra)
        db.put("flow", clip)


def start(key):
    if key in TASKS:
        return
    update(key, "queued", "Waiting for the local analyzer")
    task = asyncio.create_task(process(key))
    TASKS[key] = task

    def finished(t):
        if TASKS.get(key) == t:
            TASKS.pop(key, None)
        if t.cancelled():
            update(key, "cancelled", "Analysis cancelled")

    task.add_done_callback(finished)


async def stop(key):
    if key in TASKS:
        task = TASKS[key]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def shutdown():
    for key in list(TASKS):
        await stop(key)


async def infer(key, file, stage):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT / "understand.py"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=2**20,
    )
    try:
        proc.stdin.write(json.dumps(dict(path=str(file), stage=stage)).encode() + b"\n")
        await proc.stdin.drain()
        proc.stdin.close()
        previous = -1
        while raw := await proc.stdout.readline():
            msg = json.loads(raw)
            if "error" in msg:
                raise ValueError(msg["error"])
            if "result" in msg:
                return msg["result"]
            if msg["percent"] != previous:
                update(key, "working", msg["stage"], msg["percent"])
                previous = msg["percent"]
        raise ValueError(
            "Analyzer exited. Reinstall the local OCR and video dependencies."
        )
    finally:
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), 0.6)
            except TimeoutError:
                proc.kill()
                await proc.wait()


async def process(key):
    async with SERIAL:
        clip = db.get("flow", key)
        if not clip:
            return
        source = MEDIA / clip["video"]
        installed = []
        try:
            update(key, "working", "Loading local models", 1)
            with tempfile.TemporaryDirectory(dir=HOME) as folder:
                result = await asyncio.wait_for(infer(key, source, folder), 1200)
                steps = result["steps"]
                if not steps:
                    update(
                        key,
                        "empty",
                        "No reliable action sequence found. Try a clip with a visible cursor or click effects.",
                        100,
                    )
                    return
                targets = HOME / "targets"
                targets.mkdir(exist_ok=True, mode=0o700)
                for step in steps:
                    for ext in (".png", ".npz"):
                        filename = step["asset"] + ext
                        os.replace(Path(folder) / filename, targets / filename)
                        installed.append(targets / filename)
                video = uuid4().hex + source.suffix
                try:
                    os.link(source, MEDIA / video)
                except OSError:
                    shutil.copyfile(source, MEDIA / video)
                installed.append(MEDIA / video)
                draft = dict(
                    id=uuid4().hex,
                    name=Path(clip["name"]).stem[:80] or "Imported task",
                    kind="desktop",
                    video=video,
                    created=now(),
                    steps=steps,
                    approved=False,
                    auto=False,
                    tested=False,
                    source_clip=key,
                    insights=result["summary"],
                )
                db.put("flow", draft)
                installed.clear()
                update(key, "ready", "Review detected steps", 100, draft=draft["id"])
        except TimeoutError:
            update(
                key,
                "failed",
                "Analysis timed out. Trim the recording into shorter sections.",
            )
        except Exception as exc:
            update(
                key,
                "failed",
                str(exc)[:170]
                if isinstance(exc, ValueError)
                else "Analysis failed. Check video and local dependencies.",
            )
        finally:
            for p in installed:
                p.unlink(missing_ok=True)


def match_open(steps):
    """One explicit, in-memory desktop comparison. Never simulate input here."""
    from windowscope import Windows, top, valid
    from mss import MSS
    import numpy as np
    import cv2
    import vision

    desktop = Windows()
    windows = desktop.all()
    with MSS() as screen:
        primary = next(m for m in screen.monitors[1:] if m["left"] == m["top"] == 0)
        im = np.asarray(screen.grab(primary))[:, :, :3].copy()
        size = (primary["width"], primary["height"])
        if im.shape[:2] != size[::-1]:
            im = cv2.resize(im, size)
    matches = {}
    for i, s in enumerate(steps):
        if s.get("issue"):
            continue
        try:
            x, y, _ = vision.predict(im, s)
        except vision.Uncertain:
            continue
        w = top(windows, x, y)
        if (
            valid(w)
            and "AI Workflow Studio" not in w.title
            and sum(row.scope == w.scope for row in windows) == 1
        ):
            matches[str(i)] = w.scope
    return matches
