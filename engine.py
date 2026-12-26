"""One ephemeral Chromium context per lesson or run."""

from pathlib import Path
import asyncio
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import async_playwright
from memory import ROOT, MEDIA, learn, now

SCRIPT = (ROOT / "capture.js").read_text(encoding="utf8")
PRACTICE = "https://practice.studio.invalid/"
SIZE = {"width": 1280, "height": 800}


def origin(url):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or "\\" in url:
        raise ValueError("Use a secure https:// address without credentials.")
    return p.scheme, p.hostname, p.port or 443


def accept(raw, ms):
    kind = raw.get("kind")
    if kind not in {"click", "select", "fill", "scroll", "enter"}:
        return None
    step = {"kind": kind, "ms": ms, "path": str(raw.get("path", ""))[:2048]}
    if kind == "scroll":
        step.update(y=max(0, min(int(raw["y"]), 1000000)), label="Scroll down the page")
        return step
    f = raw["target"]
    target = {
        k: str(f.get(k, ""))[:96]
        for k in ("label", "name", "id", "tag", "test", "role")
    }
    target["weights"] = {
        k: round(min(4.0, max(0.0, float(f.get("weights", {}).get(k, 0)))), 3)
        for k in ("label", "name", "id", "test")
    }
    label = (
        target["label"]
        or target["name"]
        or target["test"]
        or target["id"]
        or "Unlabelled control"
    )
    step.update(target=target, label=label)
    if kind == "select":
        step["choice"] = str(raw["choice"])[:96]
    return step


@asynccontextmanager
async def browser_session(url, live, receiver=None):
    allowed = origin(url)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=not live or os.getenv("STUDIO_TEST_HEADLESS") == "1",
            executable_path=os.getenv("STUDIO_CHROMIUM") or None,
        )
        try:
            ctx = await browser.new_context(
                viewport=SIZE,
                record_video_dir=MEDIA,
                record_video_size=SIZE,
                accept_downloads=False,
                service_workers="block",
            )
            page = await ctx.new_page()
            opened = time.monotonic()
            page.set_default_timeout(5000)

            async def guard(route):
                req = route.request
                if url == PRACTICE and req.url == PRACTICE:
                    return await route.fulfill(
                        path=str(ROOT / "practice.html"), content_type="text/html"
                    )
                if url == PRACTICE:
                    return await route.abort()
                if req.is_navigation_request():
                    try:
                        if req.frame != page.main_frame or origin(req.url) != allowed:
                            return await route.abort()
                    except Exception:
                        return await route.abort()
                await route.continue_()

            await ctx.route("**/*", guard)
            ctx.on(
                "page",
                lambda other: (
                    asyncio.create_task(other.close()) if other != page else None
                ),
            )
            if receiver:

                def deliver(source, event):
                    return receiver(
                        source, event, int((time.monotonic() - opened) * 1000)
                    )

                await page.expose_binding("__studioEvent", deliver)
            await page.add_init_script(script=SCRIPT)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                yield page
            finally:
                await ctx.close()
        finally:
            await browser.close()


class Capture:
    def __init__(self, name, url):
        self.name, self.url = name, url
        self.stop = asyncio.Event()
        self.cancel = False
        self.events = []
        self.status = "Opening Chromium"
        self.page = None

    def receive(self, source, data, ms):
        if (
            not self.page
            or self.stop.is_set()
            or source["frame"] != self.page.main_frame
            or origin(source["frame"].url) != origin(self.url)
        ):
            return
        if data.get("kind") == "stop":
            self.stop.set()
            return
        step = accept(data, ms)
        if step:
            self.events.append(step)
        if len(self.events) >= 200:
            self.stop.set()

    async def run(self):
        async with browser_session(self.url, True, self.receive) as page:
            self.page = page
            self.status = "Recording"
            page.on("close", lambda: self.stop.set())
            video = page.video
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=900)
            except TimeoutError:
                pass
            self.status = "Saving video"
            if not page.is_closed():
                await asyncio.sleep(0.45)
        path = Path(await video.path())
        if self.cancel:
            path.unlink(missing_ok=True)
            return
        return {
            "id": uuid4().hex,
            "name": self.name,
            "url": self.url,
            "created": now(),
            "video": path.name,
            "steps": learn(self.events),
            "events": len(self.events),
            "approved": False,
            "tested": False,
            "auto": False,
            "kind": "browser",
        }


async def locate(page, step):
    for _ in range(24):
        try:
            handle = await page.evaluate_handle(
                "(s)=>location.pathname===s.path && window.__studioLocate(s.target)",
                step,
            )
            if handle.as_element():
                return handle.as_element()
            await handle.dispose()
        except Exception:
            if page.is_closed():
                raise
        await asyncio.sleep(0.25)
    raise ValueError(
        "No unique matching control on the expected page. Review or record again."
    )


async def perform(page, step, stop):
    if step["kind"] == "scroll":
        if urlsplit(page.url).path != step["path"]:
            raise ValueError("Unexpected page during scrolling.")
        await page.evaluate("y=>window.scrollTo(0,y)", step["y"])
        return
    el = await locate(page, step)
    await el.scroll_into_view_if_needed()
    box = await el.bounding_box()
    if not box:
        raise ValueError("Control disappeared.")
    await page.evaluate("b=>window.__studioPulse(b.x+b.width/2,b.y+b.height/2)", box)
    await asyncio.sleep(0.23)
    if stop.is_set():
        raise InterruptedError("Stopped")
    if step["kind"] == "click":
        await el.click()
    elif step["kind"] == "select":
        await el.select_option(label=step["choice"])
    elif step["kind"] == "fill":
        await el.fill(step["value"])
    elif step["kind"] == "enter":
        await el.press("Enter")
    else:
        raise ValueError("Unsupported action")


async def replay(flow, progress, stop):
    video = None
    try:
        async with browser_session(flow["url"], False) as page:
            video = page.video
            for i, step in enumerate(flow["steps"], 1):
                progress(i)
                await asyncio.sleep(0.75)
                if stop.is_set():
                    raise InterruptedError("Stopped")
                await perform(page, step, stop)
            await asyncio.sleep(1.55)
            if stop.is_set():
                raise InterruptedError("Stopped")
    finally:
        if video:
            progress(None, Path(await video.path()).name)
