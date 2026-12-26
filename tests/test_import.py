"""Exercise the same local video pipeline as the upload endpoint, without sending input."""

import tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
import perception
import vision
from understand import understand, infer_text, Line

ROOT = Path(__file__).resolve().parents[1]


class MultimodalTests(unittest.TestCase):
    def test_desktop_and_browser_recordings(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(vision, "TARGETS", Path(tmp)),
        ):
            out = understand(ROOT / "examples" / "Desktop-report.mp4", lambda *_: None)
            steps = out["steps"]
            self.assertEqual(
                [s["label"].lower() for s in steps],
                ["prepare summary", "draft title", "save draft"],
            )
            self.assertEqual(steps[1]["value"], "Weekly report")
            self.assertFalse(out["summary"]["audio"])
            self.assertTrue(
                all(not s["issue"] and not s["scope"]["title"] for s in steps)
            )
            self.assertEqual(
                len(perception.scan(ROOT / "sample.webm", lambda *_: None)[0]), 5
            )

    def test_audio_keys_and_ordinary_pointer(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(vision, "TARGETS", Path(tmp)),
        ):
            out = understand(
                ROOT / "examples" / "Visible-keyboard.mp4", lambda *_: None
            )
            first, last = out["steps"]
            self.assertEqual(first["keys"], ["tab"])
            self.assertEqual(first["value"], "Ottawa North")
            self.assertTrue(out["summary"]["audio"])
            self.assertTrue(any("Sound" in hint for hint in last["evidence"]))
            self.assertEqual(last["label"].lower(), "add note")

    def test_native_target_from_large_video(self):
        from understand import contexts

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(vision, "TARGETS", Path(tmp)),
        ):
            path = Path(tmp) / "large.mp4"
            v = cv2.VideoWriter(
                str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8, (2560, 1440)
            )
            self.assertTrue(v.isOpened())
            im = np.full((1440, 2560, 3), 246, np.uint8)
            cv2.rectangle(im, (1510, 756), (1690, 844), (67, 76, 190), -1)
            cv2.putText(
                im,
                "Confirm",
                (1535, 810),
                cv2.FONT_HERSHEY_SIMPLEX,
                1,
                (255, 255, 255),
                2,
            )
            for i in range(5):
                v.write(im)
            v.release()
            data, _ = contexts(path, [perception.Cue(2, 1000, 500, "Pointer", 2)], 5)
            learned = vision.learn_target(*data[0]["native"])
            x, y, _ = vision.predict(im, learned)
            self.assertLessEqual(abs(x - 1600) + abs(y - 800), 2)

    def test_static_screen_suggests_no_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "static.mp4"
            v = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"mp4v"), 8, (360, 180))
            self.assertTrue(v.isOpened())
            for i in range(18):
                v.write(np.full((180, 360, 3), 200, np.uint8))
            v.release()
            self.assertEqual(understand(p, lambda *_: None)["steps"], [])

    def test_sensitive_suggestion_is_omitted(self):
        pre = np.zeros((100, 300, 3), np.uint8)
        post = pre.copy()
        post[38:60, 58:148] = 255
        with patch(
            "understand.read_text", return_value=[Line("secret", 0.98, 58, 38, 90, 22)]
        ):
            detected, value, _ = infer_text(
                None,
                pre,
                post,
                74,
                50,
                [Line("Password", 1.0, 0, 1, 80, 15)],
                perception.Cue(1, 1, 1, "Growing text line", 1),
            )
            self.assertTrue(detected)
            self.assertEqual(value, "")


class ApiTests(unittest.TestCase):
    def test_import_cannot_grant_execution(self):
        from fastapi.testclient import TestClient
        import studio, memory

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "videos").mkdir()
            with (
                patch.multiple(
                    memory, HOME=path, DB=path / "store.db", MEDIA=path / "videos"
                ),
                patch.multiple(
                    studio, HOME=path, KEY=path / "k", MEDIA=path / "videos"
                ),
                patch.multiple(studio.autolearn, HOME=path, MEDIA=path / "videos"),
                TestClient(studio.app, base_url=studio.BASE) as client,
            ):
                h = {"X-Studio": "local"}

                def upload():
                    return client.post(
                        "/api/clip?name=example.mp4",
                        headers={**h, "Content-Type": "video/mp4"},
                        content=(ROOT / "examples" / "Desktop-report.mp4").read_bytes(),
                    ).json()["id"]

                key = upload()
                trial = upload()
                client.post(
                    "/api/analyze/" + trial + "/cancel", headers=h
                ).raise_for_status()
                self.assertEqual(
                    memory.get("flow", trial)["analysis"]["status"], "cancelled"
                )
                for _ in range(240):
                    a = memory.get("flow", key)["analysis"]
                    if a["status"] not in ("working", "queued"):
                        break
                    time.sleep(0.25)
                self.assertEqual(a["status"], "ready", str(a))
                draft = a["draft"]
                self.assertEqual(
                    client.post("/api/run/" + draft, headers=h).status_code, 409
                )
                self.assertEqual(
                    client.post(
                        "/api/access/" + draft + "?enabled=true", headers=h
                    ).status_code,
                    409,
                )
                self.assertEqual(
                    client.post("/api/match/" + draft, headers=h).status_code, 403
                )
                self.assertEqual(
                    client.post("/api/analyze/" + key, headers=h).status_code, 409
                )
                self.assertFalse(memory.get("flow", draft)["approved"])
                self.assertTrue(
                    (path / "videos" / memory.get("flow", draft)["video"]).exists()
                )


if __name__ == "__main__":
    unittest.main()
