"""Supervised repair. A click in the frozen preview only selects a point."""

import cv2
import tkinter as tk
import time
import vision


def ask(host, step, screen, proposal, reason, expected=None):
    tip = "Choose the intended control in the snapshot. This preview sends no input."
    box = tk.Toplevel(host.root)
    box.title("Studio | Agent review")
    box.configure(bg="white")
    box.attributes("-topmost", True)
    result = []
    chosen = []
    photos = []

    def stop():
        host.stop.set()

    box.protocol("WM_DELETE_WINDOW", stop)

    def photo(im):
        image = tk.PhotoImage(data=cv2.imencode(".png", im)[1].tobytes(), format="png")
        photos.append(image)
        return image

    def label(parent, text, size=11, color="#535b74", bold=False, **kw):
        obj = tk.Label(
            parent,
            text=text,
            bg="white",
            fg=color,
            anchor="w",
            font=("Arial", size, "bold" if bold else "normal"),
            **kw,
        )
        obj.pack(fill="x", padx=22, pady=3)
        return obj

    label(box, f"STEP {host.index}    /    INPUT PAUSED", 10, "#6244d9", True)
    label(
        box,
        "Check the result" if expected else "Check the next control",
        18,
        "#191f35",
        True,
    )
    label(
        box,
        step["scope"]["title"][:54]
        + "   ·   "
        + step["action"].capitalize()
        + " click"
        + (" with keyboard input" if step.get("keys") or step.get("value") else ""),
        11,
        "#262e49",
        True,
    )
    label(box, reason[:82])
    if expected:
        label(box, "Looking for “" + expected + "”", bold=True, wraplength=500)
    colors = "#6046da"
    if screen is not None:
        ref = cv2.imread(str(vision.TARGETS / (step["asset"] + ".png")))
        if ref is not None:
            original = tk.Frame(box, bg="#f4f3fb")
            original.pack(fill="x", padx=22, pady=6)
            tk.Label(
                original,
                text="Recorded target",
                font=("Arial", 11, "bold"),
                bg="#f4f3fb",
                fg="#545976",
            ).pack(side="left", padx=15)
            cv2.circle(ref, (step["dx"], step["dy"]), 8, (245, 70, 113), 2)
            tk.Label(original, image=photo(ref), bd=0).pack(side="left", pady=4)
        h, w = screen.shape[:2]
        scale = min(
            1,
            min(850, host.monitor["width"] - 120) / w,
            max(135, min(465, host.monitor["height"] - 540)) / h,
        )
        W, H = int(w * scale), int(h * scale)
        canvas = tk.Canvas(
            box,
            width=W,
            height=H,
            cursor="crosshair",
            highlightthickness=1,
            highlightbackground="#dcdff1",
        )
        canvas.pack(padx=22, pady=5)
        canvas.create_image(
            0,
            0,
            anchor="nw",
            image=photo(cv2.resize(screen, (W, H), interpolation=cv2.INTER_AREA)),
        )
    hint = label(
        box, tip if screen is not None else "Restore the recorded window, then retry."
    )
    footer = tk.Frame(box, bg="white")
    footer.pack(fill="x", padx=20, pady=16)

    def button(text, fn, bg="#f1f2f8", fg="#262e49"):
        b = tk.Button(
            footer,
            text=text,
            font=("Arial", 11, "bold"),
            command=fn,
            bg=bg,
            fg=fg,
            relief="flat",
            padx=14,
            pady=10,
        )
        b.pack(side="right", padx=4)
        return b

    if screen is not None:
        learn = button(
            "Learn and resume",
            lambda: result.append(("learn", *chosen)),
            colors,
            "white",
        )
        once = button("Use once", lambda: result.append(("once", *chosen)))
        learn.config(state="disabled")
        once.config(state="disabled")

        def select(x, y, msg):
            if not (0 <= x < w and 0 <= y < h):
                return
            chosen[:] = [x, y]
            canvas.delete("point")
            u, v = x * scale, y * scale
            for r, color in [(13, "white"), (10, colors), (3, "white")]:
                canvas.create_oval(
                    u - r, v - r, u + r, v + r, outline=color, width=3, tags="point"
                )
            hint.config(text=msg, fg=colors)
            learn.config(state="normal")
            once.config(state="normal")

        canvas.bind(
            "<Button-1>",
            lambda e: select(
                int(e.x / scale),
                int(e.y / scale),
                "Selected · save for future runs or use this target once.",
            ),
        )
        if proposal:
            select(proposal.x, proposal.y, proposal.message + " · click to adjust.")
    button("Retry", lambda: result.append(("retry",)))
    button("Stop", stop, "#fff0f1", "#ab213e")
    box.update_idletasks()
    box.geometry(
        f"+{max(0, (host.monitor['width'] - box.winfo_reqwidth()) // 2)}+{max(65, (host.monitor['height'] - box.winfo_reqheight()) // 2)}"
    )
    box.lift()
    deadline = time.monotonic() + 90
    try:
        while not result:
            host.wait(0.08)
            if time.monotonic() > deadline:
                raise vision.Uncertain(
                    "Correction time expired. Reset the apps and run again."
                )
        return result[0]
    finally:
        box.destroy()
        host.root.update()
