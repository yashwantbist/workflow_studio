"""Two independent, offline practice windows. No messages leave this computer."""

import tkinter as tk
import subprocess, sys
from pathlib import Path


def app(index):
    source = index == 1
    window = tk.Tk(className="Orders" if source else "Drafts")
    window.title("Orders · Weekly summary" if source else "Notes · Report draft")
    window.geometry(f"500x490+{58 if source else 622}+120")
    window.configure(bg="#f6f7fc")
    accent = "#5847d9" if source else "#087966"

    def label(text, size, fg="#1b2036", bold=False):
        obj = tk.Label(
            window,
            text=text,
            bg="#f6f7fc",
            fg=fg,
            font=("Arial", size, "bold" if bold else "normal"),
            anchor="w",
        )
        obj.pack(fill="x", padx=32, pady=7)
        return obj

    def button(text, fn):
        b = tk.Button(
            window,
            text=text,
            font=("Arial", 14, "bold"),
            bg=accent,
            fg="white",
            activebackground=accent,
            activeforeground="white",
            relief="flat",
            padx=22,
            pady=13,
            command=fn,
            takefocus=True,
        )
        b.pack(anchor="w", padx=32, pady=18)
        return b

    tk.Frame(window, height=9, bg=accent).pack(fill="x", pady=(0, 20))
    label("01   /   ORDERS" if source else "02   /   NOTES", 12, accent, True)
    label("Weekly summary" if source else "Report draft", 24, bold=True)
    label("Ottawa  ·  7 days" if source else "Draft title", 14, "#65708b")
    if source:
        label("48 completed orders", 17, bold=True)

        def prepare():
            window.focus_force()
            status.config(text="✓   Summary prepared")

        main = button("Prepare summary", prepare)
    else:
        entry = tk.Entry(
            window, font=("Arial", 17), bg="white", fg="#222840", relief="solid", bd=1
        )
        entry.pack(anchor="w", padx=32, ipady=10, fill="x", pady=5)
        entry.bind("<Button-1>", lambda e: entry.focus_force())

        def save():
            status.config(text="✓   Draft saved" if entry.get() else "Enter a title")

        main = button("Save draft", save)
        entry.bind("<Return>", lambda e: save())
    status = label("Ready", 14, accent, True)

    def reset():
        status.config(text="Ready")
        if not source:
            entry.delete(0, "end")

    button("Reset", reset)

    def layout(style):
        old = "Prepare summary" if source else "Save draft"
        new = "Build summary" if source else "Store draft"
        main.config(
            text=new if style == "rename" else old,
            bg=accent if style == "original" else "#253755",
            activebackground=accent if style == "original" else "#253755",
            font=("Arial", 14 if style == "original" else 16, "bold"),
        )
        main.pack_configure(anchor="w" if style == "original" else "e")
        reset()

    toolbar = tk.Frame(window, bg="#f6f7fc")
    toolbar.place(relx=1, x=-22, y=32, anchor="ne")
    for text, style in (
        ("Original", "original"),
        ("Restyle", "restyle"),
        ("Rename", "rename"),
    ):
        tk.Button(
            toolbar,
            text=text,
            relief="flat",
            bg="#e5e8f5",
            fg="#353659",
            font=("Arial", 10),
            command=lambda key=style: layout(key),
        ).pack(side="left", padx=2)
    if len(sys.argv) > 2:
        layout(sys.argv[2])
    window.mainloop()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        app(int(sys.argv[1]))
    else:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "2"])
        app(1)
