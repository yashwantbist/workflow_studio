import unittest
import tempfile
from datetime import datetime
from pathlib import Path
import os
from unittest.mock import patch

os.environ["STUDIO_TEST_HEADLESS"] = "1"
from fastapi.testclient import TestClient
import studio
import memory
from engine import PRACTICE, origin, browser_session, accept
from memory import get, put, learn, next_time


class MemoryTests(unittest.TestCase):
    def test_idle_and_focus(self):
        steps = learn(
            [
                {"kind": "scroll", "y": 10, "ms": 0},
                {"kind": "scroll", "y": 300, "ms": 20},
                {"kind": "click", "target": "name", "ms": 60},
                {"kind": "fill", "target": "name", "ms": 100},
            ]
        )
        self.assertEqual([s["kind"] for s in steps], ["scroll", "fill"])
        self.assertEqual(steps[0]["y"], 300)

    def test_strip_fields(self):
        step = accept(
            {
                "kind": "fill",
                "value": "not kept",
                "target": {"id": "field", "value": "not kept"},
            },
            5,
        )
        self.assertNotIn("not kept", str(step))

    def test_origin(self):
        for url in [
            "file:///tmp",
            "http://site.test",
            "https://user:abc@site.test",
            "javascript:alert()",
        ]:
            with self.assertRaises(ValueError):
                origin(url)

    def test_timezones(self):
        spec = {"frequency": "weekdays", "time": "08:00", "zone": "America/Toronto"}
        self.assertEqual(
            next_time(spec, datetime.fromisoformat("2026-12-25T13:00:00+00:00")),
            "2026-12-28T13:00:00+00:00",
        )
        spec.update(frequency="daily", time="02:30")
        self.assertEqual(
            next_time(spec, datetime.fromisoformat("2026-03-08T05:30:00+00:00")),
            "2026-03-09T06:30:00+00:00",
        )
        spec.update(time="01:30")
        self.assertEqual(
            next_time(spec, datetime.fromisoformat("2026-11-01T05:31:00+00:00")),
            "2026-11-02T06:30:00+00:00",
        )

    def test_permission_cycle(self):
        # Discovery may have imported memory through the video tests already.
        # Never reuse the real store or a sample edited by a previous test.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        media = path / "videos"
        media.mkdir()
        with (
            patch.multiple(memory, HOME=path, DB=path / "store.db", MEDIA=media),
            patch.multiple(studio, HOME=path, KEY=path / "k", MEDIA=media),
            patch.multiple(studio.autolearn, HOME=path, MEDIA=media),
            TestClient(studio.app, base_url=studio.BASE) as c,
        ):
            headers = {"X-Studio": "local"}
            bridge = {"Authorization": "Bearer " + studio.KEY.read_text()}
            self.assertEqual(c.get("/bridge/list").status_code, 403)
            self.assertEqual(c.get("/bridge/list", headers=bridge).json(), [])
            self.assertEqual(
                c.post("/bridge/run/sample", headers=bridge).status_code, 409
            )
            self.assertEqual(c.post("/api/run/sample").status_code, 403)
            self.assertEqual(
                c.get(
                    "/api/state", headers={"Origin": "https://elsewhere.test"}
                ).status_code,
                403,
            )
            self.assertEqual(
                c.post("/api/access/sample?enabled=true", headers=headers).status_code,
                200,
            )
            self.assertEqual(len(c.get("/bridge/list", headers=bridge).json()), 1)
            spec = {"time": "08:00", "frequency": "daily", "zone": "America/Toronto"}
            self.assertEqual(
                c.post(
                    "/bridge/schedule/sample", json=spec, headers=bridge
                ).status_code,
                200,
            )
            flow = get("flow", "sample")
            flow["schedule"]["next"] = studio.now()
            put("flow", flow)
            with patch.object(studio, "enqueue") as enqueue:
                studio.tick()
                studio.tick()
                enqueue.assert_called_once()
            response = c.post(
                "/api/review/sample",
                headers=headers,
                json={"name": "Test", "keep": [1, 3]},
            )
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["auto"])
            self.assertNotIn("schedule", response.json())
            self.assertEqual(
                c.post("/api/access/sample?enabled=true", headers=headers).status_code,
                409,
            )
            self.assertEqual(
                c.post("/bridge/run/sample", headers=bridge).status_code, 409
            )


class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_learn_and_reject_ambiguous(self):
        events = []
        async with browser_session(
            PRACTICE, False, lambda source, event, ms: events.append(event)
        ) as p:
            await p.get_by_text("Generate report").click()
            await p.wait_for_timeout(200)
            target = events[0]["target"]
            self.assertGreater(target["weights"]["label"], 0)
            await p.evaluate("document.querySelector('#done').style.display='none'")
            await p.evaluate(
                "document.body.prepend(document.querySelector('button.primary'))"
            )
            self.assertTrue(await p.evaluate("t=>!!window.__studioLocate(t)", target))
            await p.evaluate(
                "document.body.prepend(document.querySelector('button.primary').cloneNode(true))"
            )
            self.assertFalse(await p.evaluate("t=>!!window.__studioLocate(t)", target))


if __name__ == "__main__":
    unittest.main()
