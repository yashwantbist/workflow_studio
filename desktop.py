"""Isolate native permissions and desktop event processing from the web server."""

import asyncio, sys, json
from memory import ROOT, MEDIA, HOME, now
from tempfile import TemporaryDirectory


async def launch(job, stop, report):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT / "desktop_host.py"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=2**21,
    )
    proc.stdin.write(json.dumps(job).encode() + b"\n")
    await proc.stdin.drain()

    async def cancel():
        await stop.wait()
        if proc.returncode is None:
            proc.stdin.write(b"stop\n")
            await proc.stdin.drain()

    monitor = asyncio.create_task(cancel())
    try:
        while raw := await proc.stdout.readline():
            event = json.loads(raw)
            if event.get("error"):
                raise ValueError(event["error"])
            if event.get("stopped"):
                raise InterruptedError()
            if event.get("done"):
                return event.get("flow")
            report(event)
        raise ValueError(
            "Desktop agent closed. Check desktop dependencies and permissions."
        )
    finally:
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)
        if proc.returncode is None:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except TimeoutError:
                proc.kill()
                await proc.wait()


class DesktopCapture:
    kind = "desktop"

    def __init__(self, name):
        self.name = name
        self.stop = asyncio.Event()
        self.events = []
        self.cancel = False
        self.status = "Starting desktop agent"

    async def run(self):
        def report(e):
            if "status" in e:
                self.status = e["status"]
                self.events = [None] * e["count"]

        try:
            flow = await launch(dict(mode="teach", name=self.name), self.stop, report)
        except InterruptedError:
            return
        if self.cancel:
            from vision import discard

            if flow:
                (MEDIA / flow["video"]).unlink(missing_ok=True)
                for s in flow["steps"]:
                    discard(s)
            return
        return flow


async def replay_desktop(flow, progress, stop, run):
    import screen_agent

    def report(event):
        if "agent" in event:
            run.setdefault("trace", []).append(
                dict(step=event["step"], message=event["agent"], at=now())
            )
            progress(event["step"])
        if "index" in event:
            progress(event["index"])
        if "score" in event:
            run.setdefault("matches", []).append(event["score"])
        if "video" in event:
            progress(None, event["video"])
        if event.get("assisted"):
            run["assisted"] = True

    with TemporaryDirectory(dir=HOME) as stage:
        interactive = run["source"] == "Manual" and run.get("assist", False)
        changes = await launch(
            dict(
                mode="replay",
                steps=flow["steps"],
                assist=interactive,
                stage=stage,
                correct=run.get("correct", 0) if interactive else 0,
            ),
            stop,
            report,
        )
        if stop.is_set():
            raise InterruptedError()
        if changes and interactive:
            updates = {
                int(i): {**target, "learned": now()} for i, target in changes.items()
            }
            retired = screen_agent.remember(flow, updates, stage)
            run["learned"] = len(updates)
            return retired
    return []
