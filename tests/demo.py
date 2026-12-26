"""Generate the bundled sample by demonstrating real interactions against the practice page."""

import asyncio
import json
import shutil
from engine import Capture, PRACTICE, MEDIA, ROOT, replay


async def demo():
    capture = Capture("Weekly sales report", PRACTICE)
    task = asyncio.create_task(capture.run())
    while not capture.page:
        if task.done():
            await task
        await asyncio.sleep(0.1)
    page = capture.page
    for name in [
        "Last 30 days",
        "Last 7 days",
        "All regions",
        "Canada",
        "Generate report",
    ]:
        await asyncio.sleep(1.2)
        await page.get_by_role("button", name=name).click()
    await asyncio.sleep(1.5)
    assert await page.locator("#done").is_visible()
    capture.stop.set()
    flow = await task
    assert len(flow["steps"]) == 5, flow
    shutil.copyfile(MEDIA / flow["video"], ROOT / "sample.webm")
    flow.update(id="sample", video="sample.webm", approved=True, tested=True)

    def progress(i, video=None):
        if video:
            assert (MEDIA / video).stat().st_size > 5000
        print(i, video)

    await replay(flow, progress, asyncio.Event())
    (ROOT / "sample.json").write_text(json.dumps(flow, indent=2), encoding="utf8")


if __name__ == "__main__":
    asyncio.run(demo())
