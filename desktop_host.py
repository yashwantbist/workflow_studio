"""Visible, short-lived native desktop recorder and action runner. JSON over stdio."""

import json, sys, time, threading, queue, subprocess
from uuid import uuid4
from collections import deque
from memory import MEDIA, now
from windowscope import Windows, top, valid
import cv2, numpy as np
from mss import MSS
import vision, screen_agent
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor


def emit(**fields):
    print(json.dumps(fields), flush=True)


def stop_reader(stop):
    sys.stdin.readline()
    stop.set()


class Recorder:
    def __init__(self, screen):
        import imageio_ffmpeg

        self.name = uuid4().hex + ".mp4"
        self.w, self.h = screen["width"], screen["height"]
        self.path = MEDIA / self.name
        self.scale = min(1, 1600 / self.w)
        size = tuple(2 * round(n * self.scale / 2) for n in (self.w, self.h))
        self.size = size
        self.proc = subprocess.Popen(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{size[0]}x{size[1]}",
                "-r",
                "8",
                "-i",
                "pipe:0",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(self.path),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
        )
        self.count = 0
        self.start = time.monotonic()

    def frame(self, frame, pos, flash):
        show = cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        x, y = [round(n * self.scale) for n in pos]
        cv2.circle(show, (x, y), 14 if flash else 7, (245, 75, 110), 3, cv2.LINE_AA)
        cv2.circle(show, (x, y), 4, (255, 255, 255), -1)
        target = 1 + int((time.monotonic() - self.start) * 8)
        buf = show.tobytes()
        while self.count < target:
            self.proc.stdin.write(buf)
            self.count += 1

    def finish(self):
        self.proc.stdin.close()
        if self.proc.wait(timeout=15) != 0:
            raise ValueError("Video encoder failed.")


class Host:
    def __init__(self, job):
        import tkinter as tk
        from pynput import mouse, keyboard

        self.job = job
        self.stage = Path(job["stage"]) if "stage" in job else None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.updates = {}
        self.reader = None
        self.mouse = mouse.Controller()
        self.keys = keyboard.Controller()
        self.keyboard = keyboard
        self.buttons = mouse.Button
        self.stop = threading.Event()
        self.windows = Windows()
        self.recording = job["mode"] == "teach"
        self.events = []
        self.pending = queue.SimpleQueue()
        self.listeners = []
        self.lastclick = 0
        self.frames = deque(maxlen=3)
        self.root = tk.Tk()
        self.root.title("Workflow Studio • Control")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.geometry("302x42+12+12")
        self.label = tk.Button(
            self.root,
            text="Preparing…",
            font=("Arial", 12, "bold"),
            bg="#992948" if self.recording else "#5534bf",
            fg="white",
            command=self.stop.set,
        )
        self.label.pack(fill="both", expand=True)
        self.root.update()
        self.screen = MSS()
        self.monitor = next(
            (m for m in self.screen.monitors[1:] if m["left"] == m["top"] == 0), None
        )
        if not self.monitor:
            raise ValueError("Place the primary screen at the desktop origin.")
        self.writer = None
        self.failure = None
        threading.Thread(target=stop_reader, args=(self.stop,), daemon=True).start()

        def keypress(key):
            if key in (keyboard.Key.esc, keyboard.Key.f9):
                self.stop.set()
            elif (
                self.recording
                and self.writer
                and key in (keyboard.Key.tab, keyboard.Key.enter, keyboard.Key.f8)
            ):
                self.pending.put(("key", key.name))

        self.listeners.append(keyboard.Listener(on_press=keypress))
        if self.recording:

            def click(x, y, button, pressed):
                if self.writer and button in (mouse.Button.left, mouse.Button.right):
                    if 12 <= x <= 315 and 12 <= y <= 55:
                        self.stop.set()
                        return
                    self.pending.put(
                        (
                            "down" if pressed else "up",
                            time.monotonic(),
                            int(x),
                            int(y),
                            button.name,
                        )
                    )

            def scroll(x, y, dx, dy):
                if self.writer and dy:
                    self.pending.put(
                        (
                            "wheel",
                            time.monotonic(),
                            int(x),
                            int(y),
                            max(-10, min(10, int(dy))),
                        )
                    )

            self.listeners.append(mouse.Listener(on_click=click, on_scroll=scroll))
        for listener in self.listeners:
            listener.start()
            listener.wait()

    def status(self, s):
        self.label.config(text=s + "   •   Esc to stop")
        self.root.update()
        emit(status=s, count=len(self.events))

    def check(self):
        self.root.update()
        if any(not l.is_alive() for l in self.listeners):
            raise ValueError("Input permission unavailable. Check desktop permissions.")
        if self.stop.is_set() or (
            self.mouse.position[0] <= 2 and self.mouse.position[1] <= 2
        ):
            raise InterruptedError("Stopped by user")

    def grab(self):
        a = np.asarray(self.screen.grab(self.monitor))[:, :, :3].copy()
        w, h = self.monitor["width"], self.monitor["height"]
        if a.shape[:2] != (h, w):
            a = cv2.resize(a, (w, h))
        return a

    def sample(self):
        ts = time.monotonic()
        frame = self.grab()
        if self.recording:
            self.frames.append((ts, frame, self.windows.all()))
        self.writer.frame(frame, self.mouse.position, ts - self.lastclick < 0.38)

    def wait(self, duration):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            self.check()
            if (
                self.writer
                and self.writer.count < 1 + (time.monotonic() - self.writer.start) * 8
            ):
                self.sample()
            time.sleep(0.012)

    def target(self, frame, w, x, y):
        sub, l, t = w.crop(frame)
        return vision.learn_target(sub, x - l, y - t)

    def add_event(self, item):
        if item[0] == "key":
            if not self.events:
                return
            prev = self.events[-1]
            matches = [w for w in self.windows.all() if w.scope == prev["scope"]]
            if len(matches) != 1 or not self.windows.focused(matches[0]):
                return
            if prev["action"] not in ("left", "double"):
                return
            if item[1] == "f8":
                prev["needs_text"] = True
            elif len(prev["keys"]) < 8:
                prev["keys"].append(item[1])
            return
        kind, ts, x, y, value = item
        if kind == "up":
            if not self.held:
                return
            step, start, window, frame, px, py = self.held
            self.held = None
            if abs(px - x) + abs(py - y) > 14:
                if not window.contains(x, y) or value != "left":
                    step["issue"] = "Only drags inside one window are supported."
                else:
                    step.update(action="drag", end=self.target(frame, window, x, y))
                    step["issue"] = step.get("issue") or step["end"]["issue"]
            return
        self.lastclick = ts
        choices = [f for f in self.frames if f[0] < ts - 0.018]
        if not self.frames:
            return
        _, frame, windows = choices[-1] if choices else self.frames[0]
        window = top(windows, x, y)
        if not valid(window) or "AI Workflow Studio" in window.title:
            return
        ms = round((ts - self.writer.start) * 1000)
        if self.events:
            prev = self.events[-1]
            if (
                prev["scope"] == window.scope
                and ms - prev["ms"] < 460
                and abs(x - self.pt[0]) + abs(y - self.pt[1]) < 10
            ):
                if kind == "down" and value == "left" and prev["action"] == "left":
                    prev["action"] = "double"
                    self.held = None
                    return
                if kind == "wheel" and prev["action"] == "wheel":
                    prev["amount"] = min(20, max(-20, prev["amount"] + value))
                    return
        action = "wheel" if kind == "wheel" else value
        step = dict(
            kind="desktop",
            scope=window.scope,
            action=action,
            ms=ms,
            keys=[],
            label=window.title,
            **self.target(frame, window, x, y),
        )
        if action == "wheel":
            step["amount"] = value
        self.events.append(step)
        self.pt = (x, y)
        self.held = (step, ts, window, frame, x, y) if kind == "down" else None
        self.status(f"Recording · {len(self.events)} steps")

    def teach(self):
        self.held = None
        self.status("Recording desktop")
        self.sample()
        try:
            while len(self.events) < 100 and time.monotonic() - self.writer.start < 600:
                self.check()
                while not self.pending.empty() and len(self.events) < 100:
                    self.add_event(self.pending.get())
                if self.writer.count < 1 + (time.monotonic() - self.writer.start) * 8:
                    self.sample()
                time.sleep(0.012)
        except InterruptedError:
            pass
        while not self.pending.empty() and len(self.events) < 100:
            self.add_event(self.pending.get())
        return dict(
            id=uuid4().hex,
            created=now(),
            name=self.job["name"],
            kind="desktop",
            video=self.writer.name,
            steps=self.events,
            approved=False,
            tested=False,
            auto=False,
        )

    def trace(self, message):
        emit(agent=message, step=self.index)

    def scope(self, step):
        windows = self.windows.all()
        rows = [w for w in windows if w.scope == step["scope"]]
        if len(rows) != 1:
            raise vision.Uncertain(
                "Open exactly one matching app window with the recorded title."
            )
        w = rows[0]
        frame = self.grab()
        patch, l, t = w.crop(frame)
        if not patch.size:
            raise vision.Uncertain("Target window is off screen.")
        return windows, w, frame, patch, l, t

    def find(self, step, override=None):
        windows, w, frame, image, l, t = self.scope(step)
        patch = image
        if step.get("detected") and not override:
            right = l + image.shape[1] + 100
            bottom = t + image.shape[0] + 100
            l, t = max(0, l - 100), max(0, t - 100)
            patch = frame[t:bottom, l:right]

        def resolve(target, staged=None):
            x, y, score, method = screen_agent.visual_match(
                patch, target, staged, self.stage
            )
            x, y = x + l, y + t
            if top(windows, x, y) != w or (12 <= x <= 314 and 12 <= y <= 54):
                raise vision.Uncertain("A different window is covering the target.")
            return x, y, score, method

        return (
            w,
            resolve(step, override),
            resolve(step["end"]) if "end" in step else None,
        )

    def read(self, step, image, ambiguous):
        if self.reader is None:
            self.reader = screen_agent.Reader()
        return self.reader.propose(step, image, ambiguous)

    def repair(self, step, problem, allow_auto):
        from guidance import ask

        self.status("Checking screen")
        self.trace("Reading the approved window")
        proposal = None
        try:
            windows, w, frame, patch, l, t = self.scope(step)
        except vision.Uncertain as e:
            problem = e
            patch = None
        if patch is not None and step["action"] == "left":
            future = self.pool.submit(
                self.read, step, patch, isinstance(problem, vision.Ambiguous)
            )
            while not future.done():
                self.wait(0.06)
            try:
                proposal = future.result()
            except Exception:
                self.trace("Text unavailable · visual review required")
        if proposal and proposal.sure and allow_auto:
            mode, x, y = "Label", proposal.x, proposal.y
        else:
            self.status("Review needed")
            self.trace("Waiting for a correction on the desktop")
            result = ask(self, step, patch, proposal, str(problem))
            self.wait(0.38)
            if result[0] == "retry":
                self.trace("Retrying from the current step")
                return None, None
            mode, x, y = result
        if top(windows, x + l, y + t) != w or (
            12 <= x + l <= 314 and 12 <= y + t <= 54
        ):
            self.trace("Selection covered · restore the app")
            return None, None
        target = vision.learn_target(patch, x, y, directory=self.stage)
        if target["issue"]:
            self.trace("Not enough visual detail to verify this control")
            return None, None
        emit(assisted=True)
        self.trace(
            {
                "Label": "Matched a unique button label",
                "learn": "Checking the new target for future runs",
                "once": "Checking a one-time correction",
            }[mode]
        )
        return target, mode

    def acquire(self, step):
        # Only pre-input operations may be retried. No recursion into perform().
        adaptive = self.job.get("assist") and step["action"] in (
            "left",
            "right",
            "double",
        )
        staged = mode = None
        attempts = 0
        if adaptive and self.job.get("correct") == self.index:
            while staged is None:
                attempts += 1
                if attempts > 3:
                    raise vision.Uncertain("No verified correction. Reset the app and try again.")
                staged, mode = self.repair(
                    step, vision.Uncertain("You requested a correction. Choose the intended control."), False
                )
            self.status(f"Recheck {self.index}")
        while True:
            deadline = time.monotonic() + (1.65 if adaptive else 5)
            delayed = False
            while True:
                self.check()
                try:
                    w, (x, y, score, method), end = self.find(step, staged)
                    self.verify(w, (x, y))
                    self.mouse.position = (x, y)
                    self.wait(0.18)
                    if self.mouse.position != (x, y):
                        raise InterruptedError("Mouse moved by operator.")
                    w2, (x2, y2, score2, method2), end2 = self.find(step, staged)
                    if (
                        w2 != w
                        or method != method2
                        or abs(x - x2) + abs(y - y2) > 4
                        or (end and end[:2] != end2[:2])
                    ):
                        raise vision.Uncertain("The target moved during verification.")
                    self.verify(w, (x, y))
                    if self.mouse.position != (x, y):
                        raise InterruptedError("Mouse moved by operator.")
                    if delayed:
                        self.trace("Recovered after waiting for the screen")
                    if method == "Memory":
                        self.trace("Matched a learned correction")
                    if mode == "learn":
                        self.updates[self.index - 1] = staged
                    return w, x, y, min(score, score2), end
                except vision.Uncertain as error:
                    problem = error
                    if not delayed:
                        self.trace("Waiting for a stable target")
                        delayed = True
                    if time.monotonic() > deadline:
                        break
                    self.wait(0.2)
            if not adaptive or attempts >= 3:
                raise problem
            attempts += 1
            staged, mode = self.repair(step, problem, attempts == 1)
            self.status(f"Recheck {self.index}")
            self.wait(0.25)

    def verify(self, w, pt, typing=False):
        self.check()
        windows = self.windows.all()
        current = top(windows, *pt)
        if not current or current != w or (typing and not self.windows.focused(w)):
            raise ValueError("Window or focus changed. Input stopped.")

    def check_outcome(self, step):
        """A failed postcondition may only trigger observation, never another action."""
        expected = step.get("expected")
        if not expected:
            return
        self.trace("Checking the expected screen text")
        self.status("Checking result")

        def read_outcome(image):
            if self.reader is None:
                self.reader = screen_agent.Reader()
            return self.reader.outcome(image, expected)

        for attempt in range(3):
            deadline = time.monotonic() + 5
            while True:
                self.wait(0.25)
                try:
                    windows, w, _, image, l, t = self.scope(step)
                    future = self.pool.submit(read_outcome, image)
                    while not future.done():
                        self.wait(0.06)
                    point = future.result()
                    if (
                        point
                        and top(windows, l + point[0], t + point[1]) == w
                        and top(self.windows.all(), l + point[0], t + point[1]) == w
                    ):
                        self.trace("Verified the expected text")
                        return
                except vision.Uncertain:
                    pass
                if time.monotonic() >= deadline:
                    break
            if not self.job.get("assist") or attempt >= 2:
                break
            from guidance import ask

            self.trace("Result missing · paused without repeating input")
            self.status("Check the result")
            ask(
                self,
                step,
                None,
                None,
                "Expected text missing. Retry checks the result without repeating the action.",
                expected,
            )
            emit(assisted=True)
            self.trace("Rechecking the result only")
        raise ValueError(
            "Expected text missing after input. Check the app before replaying."
        )

    def perform(self, step):
        w, x, y, score, end = self.acquire(step)
        self.check()
        action = step["action"]
        self.lastclick = time.monotonic()
        if action == "wheel":
            self.mouse.scroll(0, step["amount"])
        elif action == "drag":
            self.mouse.press(self.buttons.left)
            try:
                for i in range(1, 17):
                    p = (
                        round(x + (end[0] - x) * i / 16),
                        round(y + (end[1] - y) * i / 16),
                    )
                    self.verify(w, p)
                    self.mouse.position = p
                    self.wait(0.026)
            finally:
                self.mouse.release(self.buttons.left)
        elif action in ("left", "right", "double"):
            self.mouse.click(
                self.buttons.right if action == "right" else self.buttons.left,
                2 if action == "double" else 1,
            )
        else:
            raise ValueError("Unsupported action.")
        self.wait(0.22)
        for char in step.get("value", ""):
            self.verify(w, (x, y), True)
            self.keys.type(char)
            self.wait(0.033)
        for key in step.get("keys", []):
            self.verify(w, (x, y), True)
            if key not in (
                "tab",
                "enter",
                "down",
                "up",
                "left",
                "right",
                "space",
                "home",
                "end",
            ):
                raise ValueError("Unsupported key.")
            self.keys.tap(getattr(self.keyboard.Key, key))
            self.wait(0.12)
        return score

    def run(self):
        result = None
        try:
            for remaining in range(4, 0, -1):
                self.status(
                    ("Record" if self.recording else "Replay") + f" in {remaining}s"
                )
                self.wait(1)
            self.writer = Recorder(self.monitor)
            if self.recording:
                result = self.teach()
            else:
                steps = self.job["steps"]
                for i, step in enumerate(steps, 1):
                    self.index = i
                    self.status(f"Replay {i} / {len(steps)}")
                    emit(index=i)
                    self.wait(0.55)
                    score = self.perform(step)
                    emit(matched=i, score=score)
                    self.trace("Sent the reviewed input")
                    self.check_outcome(step)
                self.wait(1.2)
                result = self.updates
        finally:
            self.pool.shutdown(wait=False, cancel_futures=True)
            for listener in self.listeners:
                listener.stop()
            self.root.destroy()
            self.screen.close()
            if self.writer:
                if not self.writer.count:
                    self.writer.frame(self.grab_blank(), (0, 0), False)
                self.writer.finish()
                emit(video=self.writer.name)
        emit(done=True, flow=result)

    def grab_blank(self):
        return np.zeros(
            (self.monitor["height"], self.monitor["width"], 3), dtype=np.uint8
        )


if __name__ == "__main__":
    try:
        job = json.loads(sys.stdin.readline())
        Host(job).run()
    except InterruptedError:
        emit(stopped=True)
    except ValueError as exc:
        emit(error=str(exc)[:300])
    except Exception as exc:
        print(type(exc).__name__, str(exc)[:220], file=sys.stderr)
        emit(
            error="Desktop unavailable. Check display, Tk, input and screen permissions. See the local terminal."
        )
