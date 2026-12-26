"""Visual replay checks use only synthetic windows. No desktop permissions needed."""

import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import cv2
import numpy as np
import vision
from windowscope import Window, top


class TargetTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        mocked = patch.object(vision, "TARGETS", Path(folder.name))
        mocked.start()
        self.addCleanup(mocked.stop)

    def image(self, buttons):
        a = np.full((420, 820, 3), 247, np.uint8)
        for x, y, title in buttons:
            cv2.rectangle(a, (x - 74, y - 29), (x + 74, y + 29), (82, 49, 145), -1)
            cv2.putText(
                a,
                title,
                (x - 53, y + 7),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.66,
                (255, 255, 255),
                2,
            )
        return a

    def test_moved_and_missing(self):
        t = vision.learn_target(
            self.image([(125, 180, "Weekly"), (499, 190, "Monthly")]), 125, 180
        )
        self.assertFalse(t["issue"])
        self.assertEqual(
            vision.predict(self.image([(560, 180, "Weekly")]), t)[:2], (560, 180)
        )
        with self.assertRaises(vision.Uncertain):
            vision.predict(self.image([]), t)
        with self.assertRaises(vision.Uncertain):
            vision.predict(self.image([(230, 220, "Weekly"), (580, 220, "Weekly")]), t)
        vision.discard(t)
        self.assertEqual(list(vision.TARGETS.iterdir()), [])

    def test_plain_background_cannot_be_approved(self):
        target = vision.learn_target(self.image([]), 210, 200)
        self.assertTrue(target["issue"])

    def test_occlusion(self):
        back = Window("Notes", "Weekly", (50, 40, 450, 230), 43)
        front = Window("Other", "Alert", (150, 60, 110, 130), 50)
        self.assertEqual(top([front, back], 210, 100), front)
        self.assertEqual(top([front, back], 100, 100), back)


class ApprovalTests(unittest.TestCase):
    def test_consent_and_allowed_keys(self):
        import asyncio
        from fastapi import HTTPException
        from studio import New, Review, start, review

        with self.assertRaises(HTTPException):
            asyncio.run(start(New(name="Desktop", desktop=True)))

        def fresh(*args):
            return dict(
                id="test",
                name="Task",
                kind="desktop",
                auto=False,
                steps=[dict(kind="desktop", action="left", issue="", needs_text=True)],
            )

        with patch("studio.flow_for", side_effect=fresh), patch("studio.db.put") as put:
            data = Review(name="Desktop", keep=[0], values={"0": "Draft"})
            with self.assertRaises(HTTPException):
                asyncio.run(review("test", data))
            data.desktop_consent = True
            data.keys = {"0": ["unknown"]}
            with self.assertRaises(HTTPException):
                asyncio.run(review("test", data))
            put.assert_not_called()
            data.keys = {"0": ["tab"]}
            result = asyncio.run(review("test", data))
            self.assertTrue(result["approved"])
            self.assertFalse(result["auto"])
            self.assertFalse(result["tested"])


if __name__ == "__main__":
    unittest.main()
