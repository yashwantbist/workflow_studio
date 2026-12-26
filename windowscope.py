"""Identify visible native windows without reading their text controls."""

from dataclasses import dataclass
import os, sys


@dataclass
class Window:
    app: str
    title: str
    rect: tuple
    handle: int

    @property
    def scope(self):
        return {"app": self.app, "title": self.title}

    def contains(self, x, y):
        l, t, w, h = self.rect
        return l <= x < l + w and t <= y < t + h

    def crop(self, img):
        l, t, w, h = self.rect
        l0, t0 = max(0, l), max(0, t)
        return img[t0 : max(0, t + h), l0 : max(0, l + w)], l0, t0


def valid(w):
    if (
        not w
        or not w.app
        or not w.title
        or w.title in ("Workflow Studio • Control", "AI Workflow Studio")
    ):
        return False
    return True


if sys.platform.startswith("linux"):
    from Xlib import display, X

    class Windows:
        def __init__(self):
            if os.getenv("XDG_SESSION_TYPE", "").lower() == "wayland":
                raise ValueError("Use a Linux X11 desktop. Wayland is unsupported.")
            self.d = display.Display()
            self.root = self.d.screen().root

        def all(self):
            atom = self.d.intern_atom
            stack = self.root.get_full_property(
                atom("_NET_CLIENT_LIST_STACKING"), X.AnyPropertyType
            )
            refs = (
                [self.d.create_resource_object("window", int(i)) for i in stack.value]
                if stack
                else self.root.query_tree().children
            )
            rows = []
            for ref in reversed(refs):
                try:
                    if ref.get_attributes().map_state != X.IsViewable:
                        continue
                    g = ref.get_geometry()
                    origin = self.root.translate_coords(ref, 0, 0)
                    title = ref.get_full_property(
                        atom("_NET_WM_NAME"), X.AnyPropertyType
                    )
                    name = (
                        bytes(title.value).decode("utf-8", "replace")
                        if title
                        else (ref.get_wm_name() or "")
                    )
                    app = (ref.get_wm_class() or ("",))[-1]
                    rows.append(
                        Window(
                            app, name, (origin.x, origin.y, g.width, g.height), ref.id
                        )
                    )
                except Exception:
                    continue
            return rows

        def focused(self, w):
            ref = self.d.get_input_focus().focus
            for i in range(14):
                if not hasattr(ref, "id") or ref.id == self.root.id:
                    return False
                if ref.id == w.handle:
                    return True
                ref = ref.query_tree().parent
            return False

elif sys.platform == "win32":
    import ctypes as ct
    from ctypes import wintypes as wt
    import psutil

    user = ct.windll.user32
    try:
        user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    except Exception:
        user.SetProcessDPIAware()
    user.GetForegroundWindow.restype = wt.HWND

    class Windows:
        def all(self):
            rows = []

            @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            def enum(hwnd, _):
                handle = wt.HWND(hwnd)
                if not user.IsWindowVisible(handle) or user.IsIconic(handle):
                    return True
                rect = wt.RECT()
                if not user.GetWindowRect(handle, ct.byref(rect)):
                    return True
                pid = wt.DWORD()
                user.GetWindowThreadProcessId(handle, ct.byref(pid))
                text = ct.create_unicode_buffer(2048)
                user.GetWindowTextW(handle, text, 2048)
                try:
                    app = psutil.Process(pid.value).name()
                except psutil.Error:
                    app = ""
                rows.append(
                    Window(
                        app,
                        text.value,
                        (
                            rect.left,
                            rect.top,
                            rect.right - rect.left,
                            rect.bottom - rect.top,
                        ),
                        hwnd,
                    )
                )
                return True

            user.EnumWindows(enum, 0)
            return rows

        def focused(self, w):
            return user.GetForegroundWindow() == w.handle

elif sys.platform == "darwin":
    import Quartz as Q
    import AppKit

    class Windows:
        def all(self):
            rows = []
            for r in Q.CGWindowListCopyWindowInfo(
                Q.kCGWindowListOptionOnScreenOnly
                | Q.kCGWindowListExcludeDesktopElements,
                Q.kCGNullWindowID,
            ):
                rect = r["kCGWindowBounds"]
                if int(r["kCGWindowLayer"]) < 0:
                    continue
                rows.append(
                    Window(
                        str(r.get("kCGWindowOwnerName", "")),
                        str(r.get("kCGWindowName", "")),
                        tuple(int(rect[k]) for k in ("X", "Y", "Width", "Height")),
                        int(r["kCGWindowNumber"]),
                    )
                )
            return rows

        def focused(self, w):
            name = (
                AppKit.NSWorkspace.sharedWorkspace()
                .frontmostApplication()
                .localizedName()
            )
            same = [r for r in self.all() if r.app == name and r.title]
            return bool(same) and same[0].handle == w.handle
else:
    raise ValueError("Unsupported desktop platform.")


def top(windows, x, y):
    return next((w for w in windows if w.contains(x, y)), None)
