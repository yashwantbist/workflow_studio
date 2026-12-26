"""Isolated screen reasoning, run safety and correction lifecycle."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import cv2
import numpy as np
import screen_agent as agent
import vision
from understand import Line


class AgentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.stage = self.folder / "draft"
        self.stage.mkdir()
        mock = patch.object(vision, "TARGETS", self.folder)
        mock.start()
        self.addCleanup(mock.stop)
        self.im = np.full((235, 620, 3), 248, np.uint8)
        cv2.rectangle(self.im, (80, 62), (260, 124), (132, 62, 59), -1)
        cv2.putText(
            self.im,
            "Save draft",
            (111, 102),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2,
        )
        self.line = Line("Save draft", 0.99, 110, 80, 120, 24)
        self.step = dict(action="left", **vision.learn_target(self.im, 170, 94))

    def test_decision_rules(self):
        def pick(rows, step=None, uncertain=False):
            return agent.choose(step or self.step, self.im, rows, self.line, uncertain)

        self.assertTrue(pick([self.line]).sure)
        self.assertIsNone(pick([self.line, self.line]))
        self.assertFalse(pick([self.line], uncertain=True).sure)
        self.assertFalse(pick([Line("Store draft", 0.99, 110, 80, 120, 24)]).sure)
        self.assertIsNone(pick([self.line], dict(self.step, keys=["enter"])))
        self.assertIsNone(pick([self.line], dict(self.step, value="text")))
        self.assertIsNone(pick([self.line], dict(self.step, action="right")))
        self.assertFalse(pick([Line("Save draft", 0.8, 110, 80, 120, 24)]).sure)
        self.assertIsNone(pick([Line("Logout", 0.99, 110, 80, 120, 24)]))
        for text in ("Delete draft", "Send now", "Transfer funds"):
            danger = Line(text, 0.99, 110, 80, 120, 24)
            self.assertFalse(agent.choose(self.step, self.im, [danger], danger).sure)

    def test_changed_position_and_conflicting_memories(self):
        other = self.im.copy()
        other[:, :300] = 248
        cv2.rectangle(other, (330, 62), (515, 124), (24, 70, 35), -1)
        cv2.putText(
            other,
            "Store draft",
            (348, 102),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (255, 255, 255),
            2,
        )
        v = vision.learn_target(other, 422, 92, directory=self.stage)
        flow = {"steps": [self.step]}
        self.assertEqual(agent.remember(flow, {0: v}, self.stage), [])
        self.assertEqual(agent.visual_match(other, self.step)[3], "Memory")
        self.assertEqual(agent.visual_match(self.im, self.step)[3], "Original")
        other[:, :300] = self.im[:, :300]
        with self.assertRaises(vision.Ambiguous):
            agent.visual_match(other, self.step)
        vision.discard(self.step)
        self.assertFalse(list(self.folder.glob("*.png")))
        self.assertFalse(list(self.folder.glob("*.npz")))

    def test_pause_after_retries_and_no_retry_after_click(self):
        from desktop_host import Host

        h = object.__new__(Host)
        h.index = 1
        h.job = {"assist": True}
        h.wait = Mock()
        h.trace = Mock()
        h.check = Mock()
        h.verify = Mock()
        h.mouse = Mock()
        h.mouse.position = (60, 40)
        h.buttons = Mock()
        h.find = Mock(
            side_effect=[
                vision.Uncertain("Loading"),
                ("app", (60, 40, 0.99, "Original"), None),
                ("app", (60, 40, 0.99, "Original"), None),
            ]
        )
        h.keys = Mock()
        h.keys.type.side_effect = ValueError("Focus changed")
        with self.assertRaises(ValueError):
            h.perform(dict(self.step, value="test"))
        self.assertEqual(h.mouse.click.call_count, 1)
        self.assertEqual(h.keys.type.call_count, 1)
        self.assertEqual(h.find.call_count, 3)

    def test_unattended_stops_without_prompt(self):
        from desktop_host import Host

        h = object.__new__(Host)
        h.index = 1
        h.job = {"assist": False}
        h.find = Mock(side_effect=vision.Uncertain("Missing"))
        h.repair = Mock()
        h.check = Mock()
        h.trace = Mock()
        with (
            patch("desktop_host.time.monotonic", side_effect=[0, 6]),
            self.assertRaises(vision.Uncertain),
        ):
            h.acquire(self.step)
        h.repair.assert_not_called()

    def test_no_learning_when_cancelled(self):
        import desktop

        stop = asyncio.Event()

        async def interrupted(job, stopped, report):
            stopped.set()
            return {"0": self.step}

        with (
            patch.object(desktop, "launch", side_effect=interrupted),
            patch.object(agent, "remember") as commit,
            self.assertRaises(InterruptedError),
        ):
            asyncio.run(
                desktop.replay_desktop(
                    {"steps": [self.step]},
                    Mock(),
                    stop,
                    {"source": "Manual", "assist": True},
                )
            )
        commit.assert_not_called()

    def test_result_text_rejects_negation_or_duplicate(self):
        saved = Line("✓  Draft saved", .98, 20, 24, 60, 14)
        no = Line("Draft not saved", .99, 20, 24, 90, 14)
        self.assertEqual(agent.outcome_point([saved],"draft saved"), (50,31))
        self.assertIsNone(agent.outcome_point([no],"draft saved"))
        self.assertIsNone(agent.outcome_point([saved,saved],"draft saved"))

    def test_field_proposal_cannot_authorize_typing(self):
        blank = np.full((220,460,3),242,np.uint8)
        cv2.rectangle(blank,(45,100),(400,150),(10,10,10),1)
        label = Line("Draft title",.98,45,65,90,18)
        result = agent.propose_field(blank,[label],label,80,60)
        self.assertIsNotNone(result)
        self.assertFalse(result.sure)
        self.assertIsNone(agent.propose_field(blank,[label,label],label,80,60))

    def test_forgetting_removes_access_and_keeps_original(self):
        import studio
        v = vision.learn_target(self.im,160,91)
        self.step["variants"]=[v]
        f=dict(id="only",steps=[self.step],kind="desktop",tested=True,auto=True,schedule={"time":"09:00"})
        with patch.object(studio,"flow_for",return_value=f),patch.object(studio.db,"put"):
            asyncio.run(studio.forget_variant("only",v["asset"]))
        self.assertFalse(f["auto"] or f["tested"])
        self.assertNotIn("schedule",f)
        self.assertFalse(self.step["variants"])
        self.assertTrue((self.folder/(self.step["asset"]+".png")).exists())
        self.assertFalse((self.folder/(v["asset"]+".npz")).exists())

    def test_assisted_completion_requires_retest(self):
        import studio
        async def verify():
            q=asyncio.Queue()
            f=dict(id="desktop",kind="desktop",auto=True,tested=True,schedule={"time":"12:00"},steps=[self.step])
            run=dict(step=1,flow="desktop",assisted=True,learned=1)
            q.put_nowait((f,run,asyncio.Event()))
            with patch.object(studio,"queue",q),patch.object(studio,"flow_for",return_value=f),patch.object(studio.db,"put"),patch.object(studio,"replay_desktop",return_value=[]):
                task=asyncio.create_task(studio.worker())
                await asyncio.wait_for(q.join(),2)
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
            self.assertEqual(run["status"],"Completed")
            self.assertFalse(f["auto"] or f["tested"])
            self.assertNotIn("schedule",f)
        asyncio.run(verify())

    def test_result_retry_never_resends(self):
        from desktop_host import Host
        from concurrent.futures import Future
        h=object.__new__(Host)
        h.job={"assist":False}
        h.trace=Mock()
        h.status=Mock()
        h.wait=Mock()
        h.scope=Mock(return_value=([],None,None,self.im,0,0))
        h.perform=Mock()
        h.pool=Mock()
        response=Future()
        response.set_result(None)
        h.pool.submit.return_value=response
        with patch("desktop_host.time.monotonic",side_effect=[0,6]),self.assertRaises(ValueError):
            h.check_outcome({"expected":"Draft saved"})
        h.perform.assert_not_called()

    def test_explicit_correction_before_first_click(self):
        from desktop_host import Host
        host=object.__new__(Host)
        host.job={"assist":True,"correct":1}
        host.index=1
        host.check=Mock()
        host.verify=Mock()
        host.status=Mock()
        host.wait=Mock()
        host.mouse=Mock()
        host.trace=Mock()
        host.updates={}
        host.repair=Mock(return_value=(self.step,"learn"))
        host.find=Mock(return_value=("app",(110,95,.99,"Correction"),None))
        host.acquire(self.step)
        host.repair.assert_called_once()
        self.assertEqual(host.find.call_count,2)
        self.assertEqual(host.updates,{0:self.step})

    def test_memory_retention(self):
        flow={"steps":[self.step]}
        assets=[]
        for i in range(4):
            new=vision.learn_target(self.im,162+i,92,directory=self.stage)
            assets.append(new["asset"])
            retired=agent.remember(flow,{0:new},self.stage)
        self.assertEqual([v["asset"] for v in self.step["variants"]],assets[:0:-1])
        self.assertEqual(retired[0]["asset"],assets[0])

    def test_same_label_can_recover_only_as_button(self):
        im=np.full_like(self.im,255)
        cv2.putText(im,self.line.text,(110,102),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,0,0),2)
        self.assertFalse(agent.choose(self.step,im,[self.line],self.line).sure)
