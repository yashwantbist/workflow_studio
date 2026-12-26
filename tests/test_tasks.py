"""Planner, permission boundaries and sequence execution with in-memory test drivers."""

import copy, json, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient
import task_agent as agent
import studio, memory


def recordings():
    data = []
    for key, name, window, labels in [
        ("orders", "Weekly order summary", "Orders", ["Prepare summary"]),
        ("draft", "Save notes draft", "Notes", ["Draft title", "Save draft"]),
    ]:
        steps = [
            dict(
                kind="desktop",
                action="left",
                scope={"app": window, "title": window},
                label=label,
                value="Weekly report" if label == "Draft title" else "",
                keys=[],
            )
            for label in labels
        ]
        data.append(
            dict(
                id=key,
                name=name,
                kind="desktop",
                approved=True,
                steps=steps,
                auto=False,
                tested=False,
                created=memory.now(),
            )
        )
    return data


REQUEST = 'Prepare the weekly summary in Orders, then save a draft in Notes titled "Friday review"'


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.flows = recordings()
        self.plans = agent.Plans()

    async def build(self, prompt, **kw):
        return await self.plans.build(
            prompt,
            self.flows,
            kw.get("choices", {}),
            kw.get("fields", {}),
            kw.get("model", False),
        )

    async def test_reversed_order_and_quotes(self):
        q = await self.build(
            "Save a draft in Notes titled ‘Check then file’ after creating the weekly order summary"
        )
        self.assertTrue(q["ready"])
        self.assertEqual([r["id"] for r in q["items"]], ["orders", "draft"])
        self.assertIn("Check then file", q["items"][1]["steps"][0]["text"])

    async def test_only_approved_and_no_partial_execution(self):
        self.flows[-1]["approved"] = False
        p = await self.build(REQUEST)
        self.assertFalse(p["ready"])
        self.assertNotIn("token", p)
        self.assertNotIn("draft", p["parts"][1]["options"])
        with self.assertRaises(ValueError):
            await self.build(REQUEST, choices={"1": "draft"})

    async def test_ambiguity_and_teaching(self):
        self.flows.append(dict(self.flows[0], id="other"))
        p = await self.build("weekly order summary")
        self.assertFalse(p["ready"])
        self.assertTrue(
            (await self.build("weekly order summary", choices={"0": "other"}))["ready"]
        )
        self.flows[0]["phrases"] = ["Start the shift handover"]
        self.assertEqual(
            (await self.build("start the shift handover"))["items"][0]["id"], "orders"
        )

    async def test_two_fields_must_be_resolved(self):
        self.flows[-1]["steps"].append(
            dict(self.flows[-1]["steps"][0], label="Other field")
        )
        p = await self.build(REQUEST)
        self.assertFalse(p["ready"])
        self.assertFalse((await self.build(REQUEST, fields={"1": 1}))["ready"])
        self.assertTrue((await self.build(REQUEST, fields={"1": 2}))["ready"])

    async def test_coalesces_single_cross_app_workflow(self):
        single = dict(self.flows[0], name="Weekly report draft")
        single["steps"] += self.flows[1]["steps"]
        self.flows = [single]
        p = await self.build(REQUEST)
        self.assertEqual(len(p["items"]), 1)
        self.assertEqual(p["items"][0]["apps"], ["Orders", "Notes"])

    async def test_negation_and_missing_constraints(self):
        for prompt in [
            "don't run the weekly order summary",
            "weekly order summary tomorrow",
            "repeat weekly order summary twice",
            'save notes draft titled "password: xyz"',
        ]:
            with self.assertRaises(ValueError):
                await self.build(prompt)
        for p in [
            "weekly order summary then email it to Mars",
            "weekly order summary for Norway",
            "save notes draft then delete orders",
        ]:
            self.assertFalse((await self.build(p))["ready"])

    async def test_stale_and_single_use(self):
        q = await self.build(REQUEST)
        self.flows[1]["steps"][0]["value"] = "Changed"
        lookup = lambda k: next(f for f in self.flows if f["id"] == k)
        with self.assertRaises(ValueError):
            self.plans.consume(q["token"], lookup)
        q = await self.build(REQUEST)
        self.assertEqual(len(self.plans.consume(q["token"], lookup)), 2)
        with self.assertRaises(ValueError):
            self.plans.consume(q["token"], lookup)

    async def test_model_limits_and_fallback(self):
        class Reply:
            def raise_for_status(self):
                pass

            def json(self):
                return {"choices": [{"message": {"content": json.dumps(payload)}}]}

        post = AsyncMock(return_value=Reply())
        with (
            patch.object(agent, "MODEL", "mock"),
            patch.object(agent.httpx.AsyncClient, "post", post),
        ):
            payload = {"matches": [[1, 2]]}
            plan = await self.build("handle end of shift", model=True)
            self.assertTrue(plan["expanded"])
            self.assertEqual([i["id"] for i in plan["items"]], ["orders", "draft"])
            self.assertNotIn("Weekly report", str(post.await_args))
            for payload in [
                {"matches": [[99]]},
                {"matches": [[True]]},
                {"matches": [[1, 1]]},
                {"matches": [[1]], "shell": "anything"},
            ]:
                out = await self.build("handle end of shift", model=True)
                self.assertFalse(out["ready"])
                self.assertIn("invalid", out["warning"])


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack

        st = ExitStack()
        self.addCleanup(st.close)
        path = Path(st.enter_context(tempfile.TemporaryDirectory()))
        media = path / "videos"
        media.mkdir()
        st.enter_context(patch.multiple(memory, HOME=path, DB=path / "db", MEDIA=media))
        st.enter_context(
            patch.multiple(studio, HOME=path, KEY=path / "key", MEDIA=media)
        )
        self.client = st.enter_context(
            TestClient(studio.app, base_url=studio.BASE, headers={"X-Studio": "local"})
        )
        self.items = recordings()
        memory.put_many("flow", self.items)
        self.plan = self.client.post("/api/agent/plan", json={"prompt": REQUEST}).json()
        self.assertTrue(self.plan["ready"])
        self.assertEqual(memory.all_items("run"), [])

    def start(self, approve=True):
        return self.client.post(
            "/api/agent/start",
            json=dict(token=self.plan["token"], approve=approve, remember=True),
        )

    def finish(self, resp):
        self.assertEqual(resp.status_code, 200, resp.text)
        for _ in range(250):
            runs = [memory.get("run", k) for k in resp.json()["runs"]]
            if not studio.active and not studio.bundles:
                return [x["status"] for x in runs]
            time.sleep(0.01)
        self.fail("Timed out")

    def test_user_authority_and_order(self):
        calls = []

        async def simulate(f, progress, stop, run):
            calls.append((f["id"], f["steps"][0]["value"]))
            if f["id"] == "draft":
                f["steps"][0]["variants"] = [{"asset": "new"}]
                run["learned"] = 1
                run["assisted"] = True
            return []

        with patch.object(studio, "replay_desktop", simulate):
            self.assertEqual(self.start(False).status_code, 403)
            self.assertEqual(self.finish(self.start()), ["Completed", "Completed"])
            self.assertEqual(self.start().status_code, 409)
        self.assertEqual(calls, [("orders", ""), ("draft", "Friday review")])
        draft = memory.get("flow", "draft")
        self.assertEqual(draft["steps"][0]["value"], "Weekly report")
        self.assertEqual(draft["steps"][0]["variants"][0]["asset"], "new")
        self.assertNotIn("Friday review", str(draft))
        self.assertFalse(draft["tested"])
        self.assertEqual(draft["phrases"], ["save a draft in Notes"])
        self.client.delete("/api/agent/phrases/draft").raise_for_status()
        self.assertNotIn("phrases", memory.get("flow", "draft"))

    def test_failure_skips_remaining(self):
        with patch.object(
            studio, "replay_desktop", side_effect=ValueError("Target unavailable")
        ) as driver:
            self.assertEqual(self.finish(self.start()), ["Failed", "Skipped"])
            self.assertEqual(driver.await_count, 1)
        for f in self.items:
            self.assertNotIn("phrases", memory.get("flow", f["id"]))

    def test_stop_and_busy_guard(self):
        async def wait(f, progress, stop, run):
            await stop.wait()
            raise InterruptedError()

        with patch.object(studio, "replay_desktop", side_effect=wait):
            first = self.start()
            self.assertEqual(self.client.post("/api/run/sample").status_code, 409)
            self.assertEqual(self.client.delete("/api/flow/draft").status_code, 409)
            self.client.post("/api/cancel/orders").raise_for_status()
            self.assertEqual(self.finish(first), ["Stopped", "Skipped"])

    def test_changed_recording_blocks_plan(self):
        old = copy.deepcopy(self.items[-1])
        old["approved"] = False
        memory.put("flow", old)
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(memory.all_items("run"), [])
