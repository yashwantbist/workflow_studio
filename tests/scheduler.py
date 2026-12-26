"""Exercise the live timer against a disposable local database and practice browser."""

import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone

home = tempfile.TemporaryDirectory()
os.environ["STUDIO_HOME"] = home.name
os.environ["STUDIO_TEST_HEADLESS"] = "1"
import studio
from memory import get, put, all_items, MEDIA


async def verify():
    async with studio.lifespan(studio.app):
        flow = get("flow", "sample")
        flow["auto"] = True
        # Use a fixed due time two seconds from now to avoid waiting for a wall-clock minute.
        due = (datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat(
            timespec="seconds"
        )
        flow["schedule"] = {
            "next": due,
            "time": "08:00",
            "zone": "America/Toronto",
            "frequency": "weekdays",
        }
        put("flow", flow)
        for _ in range(80):
            await asyncio.sleep(0.5)
            runs = all_items("run")
            if runs and runs[0]["status"] not in ("Queued", "Running"):
                break
        assert len(runs) == 1 and runs[0]["status"] == "Completed", runs
        assert runs[0]["source"] == "Schedule"
        assert (MEDIA / runs[0]["video"]).stat().st_size > 10000
        assert get("flow", "sample")["schedule"]["next"] > due
        print(
            "Scheduled replay completed once and saved a video. Next occurrence advanced."
        )


if __name__ == "__main__":
    asyncio.run(verify())
