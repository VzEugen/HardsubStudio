from __future__ import annotations
import hashlib, json, os, queue, re, shlex, shutil, subprocess, sys, threading, time, tkinter as tk, winreg
import webbrowser
from multiprocessing.connection import Client, Listener
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import ctypes
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, messagebox
import tkinter.font as tkfont

# ───────────────────────────── Theme ─────────────────────────────
P = {
    "bg": "#0b0d14", "title": "#0e1018", "base": "#10121b",
    "card": "#171a26", "card_hi": "#1f2333", "field": "#0c0e15",
    "border": "#242939", "border_hi": "#3b4160",
    "text": "#e9ebf7", "sub": "#a4aac7", "mute": "#6a7190", "dim": "#454b67",
    "accent": "#7c6cf2", "accent_hi": "#9a8dff", "accent_soft": "#262253", "accent_soft_hi": "#332d6c",
    "lav": "#c0c6ff",
    "green": "#5fd68f", "teal": "#4fd1c5", "red": "#f2698a", "peach": "#f5a65b", "blue": "#6ea8fe",
}
F = "Segoe UI"
SCALE_PRESETS = (50, 75, 100, 125, 150, 175, 200)
SC = 1.0  # UI scale factor (1.0 = 100 %); fonts are scaled by Tk itself ("tk scaling")


def set_sc(v):
    global SC
    SC = v


def S(v):
    """Scale a pixel size."""
    return max(1, round(v * SC)) if v else 0


def fit(cv):
    """Scale everything drawn on a canvas (drawn in 100 % coordinates)."""
    if SC != 1.0:
        cv.scale("all", 0, 0, SC, SC)


def mix(a, b, t):
    """Blend colour a toward colour b by t (0..1)."""
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, splinesteps=24, **kw)


def ellipsize(text, font, width):
    if width <= 12 or font.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def dark_titlebar(win):
    """Dark native title bar for ordinary Toplevel dialogs (Windows 10/11)."""
    if os.name != "nt":
        return
    try:
        win.update_idletasks()
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetAncestor(wintypes.HWND(win.winfo_id()), 2) or win.winfo_id()
        value = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


# ───────────────────────────── Widgets ─────────────────────────────
class RoundedButton(tk.Canvas):
    def __init__(self, parent, text, command, width, height, bg, hover, fg, font=(F, 9, "bold"),
                 disabled_bg=None, disabled_fg=None, radius=10, outline=None, hover_fg=None):
        super().__init__(parent, width=S(width), height=S(height), bg=parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.command, self.text, self.font, self.radius, self.outline = command, text, font, 999, outline
        self.color_bg, self.color_hover, self.color_fg, self.hover_fg = bg, hover, fg, hover_fg
        self.disabled_bg = disabled_bg or bg
        self.disabled_fg = disabled_fg or P["dim"]
        self.enabled, self.hovering, self.pressed = True, False, False
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self._set(hovering=True))
        self.bind("<Leave>", lambda _e: self._set(hovering=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda _e: self._set(pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.draw()

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.draw()

    def _release(self, e):
        was = self.pressed
        self._set(pressed=False)
        if was and self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def set_text(self, text):
        self.text = text
        self.draw()

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled != self.enabled:
            self.enabled = enabled
            self.hovering = self.pressed = False
            super().configure(cursor="hand2" if enabled else "arrow")
            self.draw()

    def draw(self):
        self.delete("all")
        w = (self.winfo_width() if self.winfo_width() > 1 else int(self.cget("width"))) / SC
        h = (self.winfo_height() if self.winfo_height() > 1 else int(self.cget("height"))) / SC
        if self.enabled:
            bg = self.color_hover if self.hovering else self.color_bg
            if self.pressed:
                bg = mix(bg, "#000000", .18)
            fg = self.hover_fg if (self.hovering and self.hover_fg) else self.color_fg
        else:
            bg, fg = self.disabled_bg, self.disabled_fg
        line = self.outline if (self.outline and self.enabled) else bg
        round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, self.radius, fill=bg, outline=line)
        self.create_text(w / 2, h / 2 - 1, text=self.text, fill=fg, font=self.font)
        fit(self)


class RoundedProgress(tk.Canvas):
    def __init__(self, parent, height=8):
        super().__init__(parent, height=S(height + 2), bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.h, self.value, self.color, self._last = height, 0.0, P["accent"], None
        self.bind("<Configure>", lambda _e: self.draw())

    def set(self, value, color=None):
        value = max(0.0, min(100.0, float(value)))
        color = color or self.color
        if (round(value, 1), color) == self._last:
            return
        self.value, self.color = value, color
        self.draw()

    def draw(self):
        self.delete("all")
        self._last = (round(self.value, 1), self.color)
        w, h = self.winfo_width() / SC, self.h
        if w <= 1 / SC:
            return
        x0, x1, y0, y1 = 1 / SC, w - 1 / SC, 1 / SC, h + 2 - 1 / SC
        round_rect(self, x0, y0, x1, y1, h / 2, fill=P["field"], outline=P["field"])
        fill = x0 + (x1 - x0) * self.value / 100
        if self.value > 0:
            fill = max(fill, x0 + h)
            round_rect(self, x0, y0, fill, y1, h / 2, fill=self.color, outline=self.color)
            if fill > h + 8:
                self.create_line(x0 + h / 2 + 1, y0 + 1.5, fill - h / 2 - 1, y0 + 1.5, fill=mix(self.color, "#ffffff", .38))
        fit(self)


class RoundedTag(tk.Canvas):
    """Status pill: tinted background, coloured dot and text."""
    def __init__(self, parent, text="", color=None, height=24):
        super().__init__(parent, height=S(height), width=S(60), bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.f = tkfont.Font(family=F, size=8, weight="bold")
        self.h, self._last = height, None
        self.set(text, color or P["mute"])

    def set(self, text, color):
        if (text, color) == self._last:
            return
        self._last = (text, color)
        w, h = self.f.measure(text) / SC + 34, self.h
        super().configure(width=S(w))
        self.delete("all")
        tint = mix(P["card"], color, .15)
        round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, h / 2, fill=tint, outline=mix(P["card"], color, .30))
        self.create_oval(11, h / 2 - 3, 17, h / 2 + 3, fill=color, outline=color)
        self.create_text(25, h / 2, text=text, fill=color, font=self.f, anchor="w")
        fit(self)


class CheckBox(tk.Canvas):
    def __init__(self, parent, variable, command=None, size=20):
        super().__init__(parent, width=S(size), height=S(size), bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.var, self.command, self.size, self.enabled, self.hover = variable, command, size, True, False
        variable.trace_add("write", lambda *_a: self.draw())
        self.bind("<Enter>", lambda _e: self._hv(True))
        self.bind("<Leave>", lambda _e: self._hv(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.draw()

    def _hv(self, v):
        self.hover = v
        self.draw()

    def _click(self, _e):
        if self.enabled:
            self.var.set(not self.var.get())
            if self.command:
                self.command()

    def configure(self, cnf=None, **kw):
        if "state" in kw:
            self.enabled = kw.pop("state") != "disabled"
            super().configure(cursor="hand2" if self.enabled else "arrow")
            self.draw()
        if cnf or kw:
            return super().configure(cnf, **kw)
    config = configure

    def draw(self):
        self.delete("all")
        s, on = self.size, bool(self.var.get())
        if on:
            fill = P["accent"] if self.enabled else P["dim"]
            line = fill
        else:
            fill = P["field"]
            line = (P["accent_hi"] if self.hover else P["border_hi"]) if self.enabled else P["border"]
        round_rect(self, 1 / SC, 1 / SC, s - 1 / SC, s - 1 / SC, 8, fill=fill, outline=line)
        if on:
            self.create_line(s * .28, s * .52, s * .44, s * .68, s * .74, s * .33, fill="#ffffff", width=S(2),
                             capstyle="round", joinstyle="round")
        fit(self)


class Switch(tk.Frame):
    def __init__(self, parent, text, variable, command=None):
        super().__init__(parent, bg=parent.cget("bg"), cursor="hand2")
        self.var, self.command, self.enabled = variable, command, True
        self.track = tk.Canvas(self, width=S(40), height=S(22), bg=self["bg"], highlightthickness=0, bd=0)
        self.track.pack(side="left")
        self.label = tk.Label(self, text=text, bg=self["bg"], fg=P["sub"], font=(F, 9), justify="left")
        self.label.pack(side="left", padx=(S(10), 0))
        for w in (self, self.track, self.label):
            w.bind("<ButtonRelease-1>", self.toggle)
        variable.trace_add("write", lambda *_a: self.draw())
        self.draw()

    def toggle(self, _e=None):
        if self.enabled:
            self.var.set(not self.var.get())
            if self.command:
                self.command()

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self.label.configure(text=kw.pop("text"))
        if "state" in kw:
            self.enabled = kw.pop("state") != "disabled"
            for w in (self, self.track, self.label):
                w.configure(cursor="hand2" if self.enabled else "arrow")
            self.draw()
        if cnf or kw:
            return super().configure(cnf, **kw)
    config = configure

    def draw(self):
        c, on = self.track, bool(self.var.get())
        c.delete("all")
        track = (P["accent"] if on else "#2b3047") if self.enabled else (P["dim"] if on else "#202437")
        round_rect(c, 1 / SC, 1 / SC, 40 - 1 / SC, 22 - 1 / SC, 10, fill=track, outline=track)
        x = 29 if on else 11
        c.create_oval(x - 7, 4, x + 7, 18, fill="#ffffff" if self.enabled else "#9096b3", outline="")
        fit(c)
        self.label.configure(fg=(P["text"] if on else P["sub"]) if self.enabled else P["dim"])


class Segmented(tk.Canvas):
    def __init__(self, parent, options, value, command=None, width=340, height=36):
        super().__init__(parent, width=S(width), height=S(height), bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.options, self.value, self.command, self.hover = options, value, command, None
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Motion>", self._move)
        self.bind("<Leave>", lambda _e: self._hv(None))
        self.bind("<ButtonRelease-1>", self._click)
        self.draw()

    def _index(self, x):
        n = len(self.options)
        return max(0, min(n - 1, int(x / max(1, self.winfo_width()) * n)))

    def _hv(self, i):
        if i != self.hover:
            self.hover = i
            self.draw()

    def _move(self, e):
        self._hv(self._index(e.x))

    def _click(self, e):
        self.set(self.options[self._index(e.x)][0])
        if self.command:
            self.command(self.value)

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        self.draw()

    def draw(self):
        self.delete("all")
        w = (self.winfo_width() if self.winfo_width() > 1 else int(self.cget("width"))) / SC
        h = int(self.cget("height")) / SC
        round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, 999, fill=P["field"], outline=P["border"])
        seg = (w - 8) / len(self.options)
        for i, (val, label) in enumerate(self.options):
            x1 = 4 + i * seg
            x2 = x1 + seg
            if val == self.value:
                round_rect(self, x1, 4, x2, h - 4, 999, fill=P["accent"], outline=P["accent"])
                fg = "#ffffff"
            else:
                if i == self.hover:
                    round_rect(self, x1, 4, x2, h - 4, 999, fill=P["card_hi"], outline=P["card_hi"])
                fg = P["text"] if i == self.hover else P["sub"]
            self.create_text((x1 + x2) / 2, h / 2 - 1, text=label, fill=fg, font=(F, 9, "bold"))
        fit(self)


class Stepper(tk.Frame):
    def __init__(self, parent, value, lo, hi, command=None):
        super().__init__(parent, bg=parent.cget("bg"))
        self.value, self.lo, self.hi, self.command = value, lo, hi, command
        bg = parent.cget("bg")
        self.minus = RoundedButton(self, "−", lambda: self.bump(-1), 40, 36, P["field"], P["card_hi"], P["text"],
                                   font=(F, 13, "bold"), outline=P["border"])
        self.minus.pack(side="left")
        self.label = tk.Label(self, text=str(value), width=5, bg=bg, fg=P["text"], font=(F, 13, "bold"))
        self.label.pack(side="left", padx=S(6))
        self.plus = RoundedButton(self, "+", lambda: self.bump(1), 40, 36, P["field"], P["card_hi"], P["text"],
                                  font=(F, 13, "bold"), outline=P["border"])
        self.plus.pack(side="left")
        self.refresh()

    def bump(self, d):
        self.value = max(self.lo, min(self.hi, self.value + d))
        self.refresh()
        if self.command:
            self.command(self.value)

    def refresh(self):
        self.label.configure(text=str(self.value))
        self.minus.set_enabled(self.value > self.lo)
        self.plus.set_enabled(self.value < self.hi)

    def get(self):
        return self.value


class SlimScroll(tk.Canvas):
    def __init__(self, parent, command, width=8):
        super().__init__(parent, width=S(width), bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.command, self.lo, self.hi, self.grab, self.hover = command, 0.0, 1.0, None, False
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "grab", None))
        self.bind("<Enter>", lambda _e: self._hv(True))
        self.bind("<Leave>", lambda _e: self._hv(False))

    def _hv(self, v):
        self.hover = v
        self.draw()

    def set(self, lo, hi):
        self.lo, self.hi = float(lo), float(hi)
        self.draw()

    def _press(self, e):
        h = max(1, self.winfo_height())
        if self.lo * h <= e.y <= self.hi * h:
            self.grab = e.y / h - self.lo
        else:
            self.grab = (self.hi - self.lo) / 2
            self.command("moveto", e.y / h - self.grab)

    def _drag(self, e):
        if self.grab is not None:
            self.command("moveto", e.y / max(1, self.winfo_height()) - self.grab)

    def draw(self):
        self.delete("all")
        if self.hi - self.lo >= 0.999:
            return
        h, w = self.winfo_height(), self.winfo_width()
        y1, y2 = self.lo * h, max(self.hi * h, self.lo * h + S(28))
        col = P["border_hi"] if not (self.hover or self.grab is not None) else P["mute"]
        round_rect(self, 1, y1, w - 1, y2, (w - 2) / 2, fill=col, outline=col)


class EmptyState(tk.Frame):
    def __init__(self, parent, text="", command=None):
        super().__init__(parent, bg=parent.cget("bg"), cursor="hand2")
        self.icon = tk.Canvas(self, width=S(80), height=S(80), bg=self["bg"], highlightthickness=0, bd=0)
        self.icon.pack()
        round_rect(self.icon, 3, 3, 77, 77, 32, fill=P["card"], outline=P["border_hi"], dash=(4, 4))
        self.icon.create_line(40, 26, 40, 54, fill=P["accent_hi"], width=S(3), capstyle="round")
        self.icon.create_line(26, 40, 54, 40, fill=P["accent_hi"], width=S(3), capstyle="round")
        fit(self.icon)
        self.label = tk.Label(self, text=text, bg=self["bg"], fg=P["mute"], font=(F, 11))
        self.label.pack(pady=(S(14), 0))
        if command:
            for w in (self, self.icon, self.label):
                w.bind("<ButtonRelease-1>", lambda _e: command())

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self.label.configure(text=kw.pop("text"))
        if cnf or kw:
            return super().configure(cnf, **kw)
    config = configure


class Logo(tk.Canvas):
    def __init__(self, parent, size=30):
        super().__init__(parent, width=S(size), height=S(size), bg=parent.cget("bg"), highlightthickness=0, bd=0)
        round_rect(self, 0, 0, size, size, 12, fill=P["accent"], outline=P["accent"])
        self.create_polygon(10, 7, 10, 17, 19, 12, fill="#ffffff", outline="#ffffff", joinstyle="round")
        self.create_line(8, 23, 22, 23, fill=mix(P["accent"], "#ffffff", .6), width=S(3), capstyle="round")
        fit(self)


def round_window(win):
    """Ask Windows 11 for rounded corners on a borderless window (no-op elsewhere)."""
    if os.name != "nt":
        return
    try:
        win.update_idletasks()
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        hwnd = user32.GetAncestor(wintypes.HWND(win.winfo_id()), 2) or win.winfo_id()
        value = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


class RoundedCard(tk.Canvas):
    """Rounded container: put children into .body. Accent bar on the left, border changes on hover."""
    def __init__(self, parent, radius=20, inset=(24, 15), bar=True):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0, height=S(60))
        self.r, self.ix, self.iy, self.bar = S(radius), S(inset[0]), S(inset[1]), bar
        self.border, self.accent_col = P["border"], P["mute"]
        self.body = tk.Frame(self, bg=P["card"])
        self.win = self.create_window(self.ix, self.iy, window=self.body, anchor="nw")
        self.bind("<Configure>", self._resize)
        self.body.bind("<Configure>", self._fit)

    def _fit(self, e):
        h = e.height + 2 * self.iy
        if int(self.cget("height")) != h:
            super().configure(height=h)

    def _resize(self, e):
        self.itemconfigure(self.win, width=max(1, e.width - 2 * self.ix))
        self.draw()

    def set_border(self, col):
        if col != self.border:
            self.border = col
            self.draw()

    def accent(self, col):
        if col != self.accent_col:
            self.accent_col = col
            self.draw()

    def draw(self):
        self.delete("deco")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return
        round_rect(self, 1, 1, w - 1, h - 1, self.r, fill=P["card"], outline=self.border, tags="deco")
        if self.bar:
            self.create_line(S(11), self.r, S(11), h - self.r, fill=self.accent_col, width=S(4), capstyle="round", tags="deco")
        self.tag_lower("deco")


class Chip(tk.Canvas):
    """Pill-shaped stat badge: coloured dot + text."""
    def __init__(self, parent, dot, text, fg):
        super().__init__(parent, height=S(34), width=S(60), bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.dot, self.fg = dot, fg
        self.f = tkfont.Font(family=F, size=9, weight="bold")
        self.text = None
        self.configure(text=text)

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            text = kw.pop("text")
            if text != self.text:
                self.text = text
                w = self.f.measure(text) / SC + 50
                super().configure(width=S(w))
                self.delete("all")
                round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, 34 - 1 / SC, 999, fill=P["card"], outline=P["border"])
                self.create_oval(16, 14, 22, 20, fill=self.dot, outline=self.dot)
                self.create_text(32, 17, text=text, fill=self.fg, font=self.f, anchor="w")
                fit(self)
        if cnf or kw:
            return super().configure(cnf, **kw)
    config = configure


class _Noop:
    def set_enabled(self, *_a):
        pass


class NavItem(tk.Canvas):
    """Sidebar entry: icon + label, pill highlight when selected."""
    def __init__(self, parent, icon, text, command, height=46, compact=False):
        super().__init__(parent, height=S(height), bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.icon, self.text, self.command, self.selected, self.hover = icon, text, command, False, False
        self.compact = compact
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self._set(hover=True))
        self.bind("<Leave>", lambda _e: self._set(hover=False))
        self.bind("<ButtonRelease-1>", lambda _e: self.command())

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.draw()

    def set_selected(self, v):
        self._set(selected=bool(v))

    def set_text(self, text):
        self._set(text=text)

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width() / SC, int(self.cget("height")) / SC
        if w <= 2:
            return
        if self.selected:
            round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, 999, fill=P["accent_soft"], outline=P["accent_soft"])
        elif self.hover:
            round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, 999, fill=P["card"], outline=P["card"])
        fg = P["lav"] if self.selected else (P["text"] if self.hover else P["sub"])
        icon_fill = P["accent_hi"] if self.selected else fg
        if self.compact:
            self.create_text(w / 2, h / 2 - 1, text=self.icon, fill=icon_fill, font=(F, 14))
        else:
            self.create_text(26, h / 2 - 1, text=self.icon, fill=icon_fill, font=(F, 13))
            self.create_text(52, h / 2 - 1, text=self.text, fill=fg, font=(F, 10, "bold"), anchor="w")
        fit(self)



class Dropdown(tk.Canvas):
    """Select box: rounded field + popup list. options = [(value, label), ...]."""
    def __init__(self, parent, options, value, command=None, width=210, height=36):
        super().__init__(parent, width=S(width), height=S(height), bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.options, self.value, self.command = options, value, command
        self.popup, self.hover, self._top, self._click_id = None, False, None, None
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self._hv(True))
        self.bind("<Leave>", lambda _e: self._hv(False))
        self.bind("<ButtonRelease-1>", lambda _e: self.toggle())
        self.bind("<Destroy>", lambda e: self.close() if e.widget is self else None)
        self.draw()

    def _hv(self, v):
        self.hover = v
        self.draw()

    def label(self, v):
        for val, text in self.options:
            if val == v:
                return text
        return f"{v}%"

    def draw(self):
        self.delete("all")
        w = (self.winfo_width() if self.winfo_width() > 1 else int(self.cget("width"))) / SC
        h = int(self.cget("height")) / SC
        line = P["accent"] if self.popup else (P["border_hi"] if self.hover else P["border"])
        round_rect(self, 1 / SC, 1 / SC, w - 1 / SC, h - 1 / SC, 999, fill=P["field"], outline=line)
        self.create_text(18, h / 2 - 1, text=self.label(self.value), fill=P["text"], font=(F, 10, "bold"), anchor="w")
        cx, cy, d = w - 22, h / 2, (2 if self.popup else -2)
        self.create_line(cx - 5, cy + d, cx, cy - d, cx + 5, cy + d, fill=P["accent_hi"] if self.popup else P["sub"],
                         width=S(2), capstyle="round", joinstyle="round")
        fit(self)

    def toggle(self):
        if self.popup is not None:
            self.close()
        else:
            self.open()

    def open(self):
        pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.configure(bg=P["border_hi"])
        inner = tk.Frame(pop, bg=P["card"], padx=S(6), pady=S(6))
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        for val, text in self.options:
            sel = val == self.value
            base = P["accent_soft"] if sel else P["card"]
            row = tk.Frame(inner, bg=base, height=S(36), cursor="hand2")
            row.pack(fill="x", pady=S(1))
            row.pack_propagate(False)
            lab = tk.Label(row, text=text, bg=base, fg=P["lav"] if sel else P["text"], font=(F, 10, "bold" if sel else "normal"), anchor="w")
            lab.pack(side="left", fill="y", padx=(S(12), 0))
            mark = tk.Label(row, text="✓" if sel else "", bg=base, fg=P["accent_hi"], font=(F, 10, "bold"))
            mark.pack(side="right", fill="y", padx=(0, S(12)))
            parts = (row, lab, mark)

            def paint(color, parts=parts):
                for w in parts:
                    w.configure(bg=color)
            for w in parts:
                w.bind("<Enter>", lambda _e, p=paint: p(P["card_hi"]))
                w.bind("<Leave>", lambda _e, p=paint, b=base: p(b))
                w.bind("<ButtonRelease-1>", lambda _e, v=val: self.choose(v))
        pop.update_idletasks()
        w, h = self.winfo_width(), pop.winfo_reqheight()
        x, y = self.winfo_rootx(), self.winfo_rooty() + self.winfo_height() + S(6)
        if y + h > self.winfo_screenheight():
            y = self.winfo_rooty() - h - S(6)
        pop.geometry(f"{w}x{h}+{x}+{max(0, y)}")
        round_window(pop)
        pop.bind("<Escape>", lambda _e: self.close())
        pop.focus_set()
        self.popup = pop
        self._top = self.winfo_toplevel()
        self._click_id = self._top.bind("<ButtonPress-1>", self._outside, add="+")
        self.draw()

    def _outside(self, e):
        if e.widget is not self:
            self.close()

    def close(self):
        pop, self.popup = self.popup, None
        if pop is not None:
            try:
                pop.destroy()
            except tk.TclError:
                pass
        if self._click_id is not None:
            try:
                self._top.unbind("<ButtonPress-1>", self._click_id)
            except tk.TclError:
                pass
            self._click_id = None
        try:
            self.draw()
        except tk.TclError:
            pass

    def choose(self, val):
        self.close()
        if val != self.value:
            self.value = val
            self.draw()
            if self.command:
                self.command(val)
MAX_PARALLEL=15
NO_WINDOW=getattr(subprocess,"CREATE_NO_WINDOW",0)
FFMPEG_DOWNLOAD_URL="https://ffmpeg.org/download.html"
VIDEO_EXTENSIONS={".mkv",".mov",".mp4"}
APP_DIR=Path(os.environ.get("APPDATA",str(Path.home())))/"HardsubStudio"
CONFIG_PATH=APP_DIR/"settings.json"
DEFAULT_OPTIONS="""-map 0:v:0
{audio_maps}
-loglevel error
-c:v h264_amf
-usage transcoding
-quality quality
-rc cqp
-qp_i 19
-qp_p 19
-qp_b 21
-c:a aac
-b:a 192k
-ac 2
-progress pipe:1
-nostats"""
ENCODER_PROFILES = {
 "cpu": DEFAULT_OPTIONS.replace("-c:v h264_amf\n-usage transcoding\n-quality quality\n-rc cqp\n-qp_i 19\n-qp_p 19\n-qp_b 21",
     "-c:v libx264\n-preset medium\n-tune animation\n-crf 19"),
 "nvidia": DEFAULT_OPTIONS.replace("-c:v h264_amf\n-usage transcoding\n-quality quality\n-rc cqp\n-qp_i 19\n-qp_p 19\n-qp_b 21",
     "-c:v h264_nvenc\n-preset p1\n-cq 19\n-maxrate 6M\n-bufsize 12M"),
 "radeon": DEFAULT_OPTIONS,
}

def matching_profile(options):
 try:tokens=shlex.split(options)
 except ValueError:return "custom"
 return next((name for name,value in ENCODER_PROFILES.items() if tokens==shlex.split(value)),"custom")

def upgrade_default_mapping(options):
 # Upgrade only unchanged presets from the earlier release.
 for value in ENCODER_PROFILES.values():
  old=value.replace("-map 0:v:0","-map 0:v",1)
  try:
   if shlex.split(options)==shlex.split(old):return value
  except ValueError:break
 return options

def migrate_options(settings):
 advanced=settings.get("advanced_command","").strip()
 if advanced:
  try:
   tokens=shlex.split(advanced.replace("\\\r\n"," ").replace("\\\n"," "))
   end=next(i for i,t in enumerate(tokens) if t in ("$output_video","${output_video}"))
   args=[];i=1
   while i<end:
    if tokens[i] in ("-i","-vf","-filter:v"):
     i+=2;continue
    if tokens[i] not in ("-y","-hide_banner"):
     args.append("{audio_maps}" if tokens[i]=="${audio_maps[@]}" else tokens[i])
    i+=1
   if args:settings["ffmpeg_options"]=" ".join(t if t=="{audio_maps}" else shlex.quote(t) for t in args)
  except (ValueError,StopIteration):pass
  settings["advanced_command"]=""
 return settings
TXT={
"ru":{"brand":"HARDSUB STUDIO","title":"Очередь рендера","subtitle":"Выбери видео и нажми «Старт», когда всё проверишь.","files":"+  Видео","folder":"+  Папка","all":"Выбрать всё","none":"Снять выбор","start":"▶  Старт","settings":"Настройки","avg":"Средняя скорость","watermark":"Плашка Telegram","cancel":"×  Отмена","checking":"ПРОВЕРКА","ready":"ГОТОВО К СТАРТУ","unavailable":"НЕТ СУБТИТРОВ","queued":"В ОЧЕРЕДИ","preparing":"ИЗВЛЕЧЕНИЕ","running":"РЕНДЕР","stopping":"ОСТАНОВКА","done":"ГОТОВО","failed":"ОШИБКА","cancelled":"ОТМЕНЕНО","skipped":"ПРОПУЩЕНО","sidecar":"ASS-файл рядом","embedded":"Русские субтитры внутри контейнера","no_subs":"Нет .ass рядом и русской дорожки в контейнере","no_probe":"Не найден ffprobe","extract":"Извлечение русских субтитров…","close_hint":"Закрытие остановит активные рендеры","empty":"Добавь видеофайлы или папку.","settings_title":"Настройки","language":"Язык приложения","parallel":"Одновременные рендеры","resource_warning":"Большее число рендеров может сильно нагружать компьютер.","context":"Добавить в контекстное меню Windows","builtin":"FFmpeg запускается прямо из приложения. Отдельный .sh не нужен.","deps":"Проверить зависимости","options":"Параметры FFmpeg","advanced":"Полностью редактировать команду…","save":"Сохранить","saved":"Настройки сохранены","middle":"Можно менять только параметры между защищёнными -i, -vf и выходным файлом.","fixed":"Защищено: ffmpeg -y -hide_banner -i <видео> -vf <ASS-фильтр> … <выходной MP4>","warning":"Расширенный режим запускает FFmpeg напрямую, без shell. Сохрани переменные $input_video, $subtitle_file_filter, ${audio_maps[@]} и $output_video.","reset":"Сбросить команду","error":"Ошибка","start_n":"Старт · {n}","confirm":"Остановить активные рендеры и закрыть?","active":"Активно"},
"en":{"brand":"HARDSUB STUDIO","title":"Render queue","subtitle":"Choose videos, review subtitles, then press Start.","files":"+  Videos","folder":"+  Folder","all":"Select all","none":"Clear selection","start":"▶  Start","settings":"Settings","avg":"Average speed","watermark":"Telegram banner","cancel":"×  Cancel","checking":"CHECKING","ready":"READY","unavailable":"NO SUBTITLES","queued":"IN QUEUE","preparing":"EXTRACTING","running":"RENDERING","stopping":"STOPPING","done":"DONE","failed":"FAILED","cancelled":"CANCELLED","skipped":"SKIPPED","sidecar":"Sidecar ASS file","embedded":"Embedded Russian subtitles","no_subs":"No sidecar ASS or Russian subtitle stream","no_probe":"ffprobe not found","extract":"Extracting Russian subtitles…","close_hint":"Closing stops active renders","empty":"Add video files or a folder.","settings_title":"Settings","language":"Interface language","parallel":"Concurrent renders","resource_warning":"More renders can put heavy load on your computer.","context":"Add to Windows context menu","builtin":"FFmpeg runs directly from this app. No .sh file is needed.","deps":"Check dependencies","options":"FFmpeg options","advanced":"Edit the complete command…","save":"Save","saved":"Settings saved","middle":"Edit only options between the protected -i, -vf and output arguments.","fixed":"Protected: ffmpeg -y -hide_banner -i <video> -vf <ASS filter> … <output MP4>","warning":"Advanced mode runs FFmpeg directly without a shell. Keep $input_video, $subtitle_file_filter, ${audio_maps[@]} and $output_video.","reset":"Reset command","error":"Error","start_n":"Start · {n}","confirm":"Stop active renders and close?","active":"Active"},
"ja":{"brand":"HARDSUB STUDIO","title":"レンダーキュー","subtitle":"動画と字幕を確認してから開始してください。","files":"+  動画","folder":"+  フォルダー","all":"すべて選択","none":"選択解除","start":"▶  開始","settings":"設定","avg":"平均速度","watermark":"Telegram バナー","cancel":"×  停止","checking":"確認中","ready":"開始可能","unavailable":"字幕なし","queued":"待機中","preparing":"字幕抽出","running":"レンダー中","stopping":"停止中","done":"完了","failed":"エラー","cancelled":"キャンセル","skipped":"スキップ","sidecar":"外部 ASS","embedded":"ロシア語字幕あり","no_subs":"ASS とロシア語字幕がありません","no_probe":"ffprobe がありません","extract":"字幕を抽出中…","close_hint":"閉じるとレンダーを停止します","empty":"動画またはフォルダーを追加してください。","settings_title":"設定","language":"表示言語","parallel":"同時レンダー数","resource_warning":"レンダー数を増やすと、PC に大きな負荷がかかる場合があります。","context":"Windows メニューに追加","builtin":"FFmpeg はアプリから直接実行されます。.sh は不要です。","deps":"依存関係チェック","options":"FFmpeg オプション","advanced":"コマンド全体を編集…","save":"保存","saved":"保存しました","middle":"固定された -i、-vf、出力引数の間のオプションのみ編集できます。","fixed":"固定: ffmpeg -y -hide_banner -i <動画> -vf <ASS> … <出力 MP4>","warning":"詳細モードは shell を使わず FFmpeg を実行します。変数を維持してください。","reset":"リセット","error":"エラー","start_n":"開始 · {n}","confirm":"処理を停止して閉じますか？","active":"実行中"}}
TXT["ru"].update({"notify_finish":"Уведомлять о завершении","notify_off":"Отключено","notify_every":"Каждое видео","notify_all":"Все видео"})
TXT["en"].update({"notify_finish":"Notify on finish","notify_off":"Off","notify_every":"Every video","notify_all":"All videos"})
TXT["ja"].update({"notify_finish":"完了時に通知","notify_off":"オフ","notify_every":"動画ごと","notify_all":"すべての動画"})
TXT["ru"].update({"nav_queue":"Очередь","settings_sub":"Изменения применяются сразу","sec_general":"Основные","sec_encoding":"Кодирование","sec_system":"Система","mode_params":"Параметры","mode_full":"Полная команда","check":"Проверить","not_found":"не найден","adv_active":"Используется полная команда","ui_scale":"Масштаб интерфейса","scale_hint":"Ctrl + «+» / «−» — изменить, Ctrl + 0 — сбросить","scale_default":"По умолчанию"})
TXT["en"].update({"nav_queue":"Queue","settings_sub":"Changes apply instantly","sec_general":"General","sec_encoding":"Encoding","sec_system":"System","mode_params":"Parameters","mode_full":"Full command","check":"Check","not_found":"not found","adv_active":"Full command in use","ui_scale":"Interface scale","scale_hint":"Ctrl + / − to change, Ctrl + 0 to reset","scale_default":"Default"})
TXT["ja"].update({"nav_queue":"キュー","settings_sub":"変更はすぐに反映されます","sec_general":"一般","sec_encoding":"エンコード","sec_system":"システム","mode_params":"パラメータ","mode_full":"コマンド全体","check":"確認","not_found":"見つかりません","adv_active":"コマンド全体を使用中","ui_scale":"UIの拡大率","scale_hint":"Ctrl + / − で変更、Ctrl + 0 でリセット","scale_default":"既定"})

TXT["ru"].update({"download":"Скачать"})
TXT["en"].update({"download":"Download"})
TXT["ja"].update({"download":"ダウンロード"})

def load_settings():
 d={"language":"ru","context_menu":False,"watermark":False,"ffmpeg_options":ENCODER_PROFILES["cpu"],"advanced_command":"","notify_on_finish":"off"}
 try:d.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
 except (OSError,json.JSONDecodeError):pass
 if d.get("language") not in TXT:d["language"]="ru"
 if d.get("notify_on_finish") not in ("off","every","all"):d["notify_on_finish"]="off"
 try:d["max_parallel"]=max(1,min(MAX_PARALLEL,int(d.get("max_parallel",1))))
 except (TypeError,ValueError):d["max_parallel"]=1
 try:d["ui_scale"]=max(50,min(200,int(d.get("ui_scale",100))))
 except (TypeError,ValueError):d["ui_scale"]=100
 d=migrate_options(d)
 d["ffmpeg_options"]=upgrade_default_mapping(d.get("ffmpeg_options",DEFAULT_OPTIONS))
 return d
def save_settings(s):
 APP_DIR.mkdir(parents=True,exist_ok=True);CONFIG_PATH.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding="utf-8")
def filename_order(path):
 # Compare digit runs numerically so episode 2 comes before episode 10.
 return tuple((1,int(part)) if part.isdigit() else (0,part.casefold())
              for part in re.split(r"(\d+)",path.name)),str(path).casefold()

def media_files(folder):
 try:return sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS),key=lambda p:p.name.lower())
 except OSError:return []
def probe_duration(path):
 ffprobe=shutil.which("ffprobe")
 if not ffprobe:return None
 try:
  r=subprocess.run([ffprobe,"-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=40,creationflags=NO_WINDOW)
  return float(r.stdout.strip()) if r.returncode==0 else None
 except (OSError,ValueError,subprocess.TimeoutExpired):return None

def subtitle_check(path):
 if path.with_suffix(".ass").is_file():return True,"sidecar"
 ffprobe=shutil.which("ffprobe")
 if not ffprobe:return False,"no_probe"
 try:
  r=subprocess.run([ffprobe,"-v","error","-select_streams","s","-show_entries","stream_tags=language","-of","json",str(path)],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=45,creationflags=NO_WINDOW)
  aliases={"rus","ru","russian","русский","рус"}
  if any(str(x.get("tags",{}).get("language","")).lower() in aliases for x in json.loads(r.stdout).get("streams",[])):return True,"embedded"
 except (OSError,json.JSONDecodeError,subprocess.TimeoutExpired):pass
 return False,"no_subs"
def audio_maps(path):
 ffprobe=shutil.which("ffprobe")
 if ffprobe:
  try:
   r=subprocess.run([ffprobe,"-v","error","-select_streams","a","-show_entries","stream_tags=language","-of","json",str(path)],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30,creationflags=NO_WINDOW)
   if any(x.get("tags",{}).get("language","").lower()=="jpn" for x in json.loads(r.stdout).get("streams",[])):return ["-map","0:a:m:language:jpn","-map","0:a:0"]
  except (OSError,json.JSONDecodeError,subprocess.TimeoutExpired):pass
 return ["-map","0:a:0"]
def install_context(enabled,lang):
 entries=[(rf"Software\Classes\SystemFileAssociations\{e}\shell\HardsubStudio",'--file "%1"') for e in VIDEO_EXTENSIONS]
 entries += [(r"Software\Classes\Directory\shell\HardsubStudio",'--folder "%1"'),(r"Software\Classes\Directory\Background\shell\HardsubStudio",'--folder "%V"')]
 if not enabled:
  for k,_ in entries:
   for target in (k+r"\command",k):
    try:winreg.DeleteKey(winreg.HKEY_CURRENT_USER,target)
    except FileNotFoundError:pass
  return
 parts=[sys.executable] if getattr(sys,"frozen",False) else [sys.executable,str(Path(__file__).resolve())]
 label={"ru":"Hardsub Studio — добавить в очередь","en":"Hardsub Studio — add to queue","ja":"Hardsub Studio — キューに追加"}[lang]
 for k,arg in entries:
  with winreg.CreateKey(winreg.HKEY_CURRENT_USER,k) as h:winreg.SetValueEx(h,"",0,winreg.REG_SZ,label);winreg.SetValueEx(h,"Icon",0,winreg.REG_SZ,parts[0])
  with winreg.CreateKey(winreg.HKEY_CURRENT_USER,k+r"\command") as h:winreg.SetValueEx(h,"",0,winreg.REG_SZ," ".join(f'"{x}"' for x in parts)+" "+arg)
@dataclass(eq=False)
class Job:
 path:Path
 status:str="checking"
 available:bool=False
 selected:bool=False
 source:str=""
 duration:float|None=None
 current:float=0.0
 speed:str=""
 process:subprocess.Popen|None=None
 started_at:float|None=None
 cancel_requested:bool=False
 remove_requested:bool=False
 messages:list[str]=field(default_factory=list)
 @property
 def output(self):return self.path.with_name(self.path.stem+"_HS.mp4")
 @property
 def subtitle(self):return self.path.with_suffix(".ass")

class HardsubStudio:
 STATE={"checking":"checking","ready":"ready","unavailable":"unavailable","queued":"queued","preparing":"preparing","running":"running","cancelling":"stopping","done":"done","failed":"failed","cancelled":"cancelled","skipped":"skipped"}
 def __init__(self,initial=None):
  self.settings=load_settings();self.lang=self.settings["language"];self.jobs=[];self.ui={};self.events=queue.Queue();self.pool=ThreadPoolExecutor(max_workers=5);self.started=False;self.closing=False;self.drag=(0,0)
  self.batch_started_at=None;self.batch_success=0;self.batch_failed=0;self.batch_cancelled=0;self.batch_timer=None;self.tray_icon_added=False
  self.root=tk.Tk();self.root.title("Hardsub Studio");self.root.protocol("WM_DELETE_WINDOW",self.on_close)
  icon_path=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))/"HardsubStudio.ico"
  try:self.root.iconbitmap(default=str(icon_path))
  except tk.TclError:pass
  self.base_scaling=float(self.root.tk.call("tk","scaling"));self.apply_scaling(self.settings["ui_scale"]);self.root.configure(bg=P["bg"]);self.root.bind("<Escape>",lambda _e:self.on_escape());self.settings_popup=None
  self.fit_window()
  self.build_ui();self.root.after(250,lambda:round_window(self.root));self.root.after(120,self.tick)
  if initial:self.add_files(initial)
 def t(self,key,**kw):
  value=TXT[self.lang].get(key,TXT["ru"].get(key,key));return value.format(**kw) if kw else value
 STATUS_COLOR = {"checking": P["mute"], "ready": P["teal"], "unavailable": P["red"], "queued": P["blue"],
     "preparing": P["peach"], "running": P["accent_hi"], "cancelling": P["peach"], "done": P["green"],
     "failed": P["red"], "cancelled": P["mute"], "skipped": P["dim"]}

 def chip(self, parent, dot, text, fg):
  box = Chip(parent, dot, text, fg)
  return box, box

 def build_ui(self):
  shell = tk.Frame(self.root, bg=P["border"], padx=S(1), pady=S(1))
  shell.pack(fill="both", expand=True)
  self.shell = shell
  app = tk.Frame(shell, bg=P["base"])
  app.pack(fill="both", expand=True)

  # ── title bar
  title = tk.Frame(app, bg=P["title"], height=S(50))
  title.pack(fill="x")
  title.pack_propagate(False)
  logo = Logo(title)
  logo.pack(side="left", padx=(S(18), S(11)))
  self.brand = tk.Label(title, text=self.t("brand"), bg=P["title"], fg=P["text"], font=(F, 10, "bold"))
  self.brand.pack(side="left")
  self.settings_btn = _Noop()
  for w in (title, logo, self.brand):
   w.bind("<ButtonPress-1>", self.drag_start)
   w.bind("<B1-Motion>", self.drag_move)
  tk.Frame(app, bg=P["border"], height=1).pack(fill="x")

  for seq in ("<Control-equal>", "<Control-plus>", "<Control-KP_Add>"):
   self.root.bind(seq, lambda _e: self.zoom(1))
  for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
   self.root.bind(seq, lambda _e: self.zoom(-1))
  for seq in ("<Control-Key-0>", "<Control-KP_0>"):
   self.root.bind(seq, lambda _e: self.zoom(0))
  self.root.bind_all("<Control-MouseWheel>", lambda e: self.zoom(1 if e.delta > 0 else -1))
  main = tk.Frame(app, bg=P["base"])
  main.pack(fill="both", expand=True)
  compact = self.width / SC < 1150  # small window / big zoom: icon-only sidebar, no subtitle
  self.compact = compact
  side = tk.Frame(main, bg=P["title"], width=S(72 if compact else 216))
  side.pack(side="left", fill="y")
  side.pack_propagate(False)
  tk.Frame(main, bg=P["border"], width=1).pack(side="left", fill="y")
  self.content = tk.Frame(main, bg=P["base"])
  self.content.pack(side="left", fill="both", expand=True)
  tk.Frame(side, bg=P["title"], height=S(16)).pack()
  self.nav_queue = NavItem(side, "☰", self.t("nav_queue"), lambda: self.show_page("queue"), compact=compact)
  self.nav_queue.pack(fill="x", padx=S(14), pady=S(2))
  self.nav_settings = NavItem(side, "⚙", self.t("settings"), lambda: self.show_page("settings"), compact=compact)
  self.nav_settings.pack(fill="x", padx=S(14), pady=S(2))
  self.nav_queue.set_selected(True)
  self.page, self.settings_page = "queue", None
  self.ed_profile = matching_profile(self.settings.get("ffmpeg_options", DEFAULT_OPTIONS))
  self.ed_draft = self.settings.get("ffmpeg_options", DEFAULT_OPTIONS)
  body = tk.Frame(self.content, bg=P["base"], padx=S(28), pady=S(22))
  body.pack(fill="both", expand=True)
  self.queue_page = body

  # ── header: title on the left, live stats on the right
  header = tk.Frame(body, bg=P["base"])
  header.pack(fill="x")
  titles = tk.Frame(header, bg=P["base"])
  titles.pack(side="left")
  self.head = tk.Label(titles, text=self.t("title"), bg=P["base"], fg=P["text"], font=(F, 22, "bold"))
  self.head.pack(anchor="w")
  self.subtitle = tk.Label(titles, text=self.t("subtitle"), bg=P["base"], fg=P["mute"], font=(F, 10))
  if not compact:
   self.subtitle.pack(anchor="w", pady=(S(2), 0))
  stats = tk.Frame(header, bg=P["base"])
  stats.pack(side="right", anchor="s")
  box, self.active_label = self.chip(stats, P["accent_hi"], f'{self.t("active")} 0/{self.settings["max_parallel"]}', P["lav"])
  box.pack(side="left", padx=(S(0), S(8)))
  box, self.avg_label = self.chip(stats, P["teal"], self.t("avg") + "  —", P["sub"])
  box.pack(side="left")

  # ── toolbar
  bar = tk.Frame(body, bg=P["base"])
  bar.pack(fill="x", pady=(S(20), S(14)))
  self.addfiles = RoundedButton(bar, self.t("files"), self.choose_files, 122, 36, P["accent_soft"], P["accent_soft_hi"],
         P["lav"], radius=11)
  self.addfiles.pack(side="left", padx=(S(0), S(8)))
  self.addfolder = RoundedButton(bar, self.t("folder"), self.choose_folder, 126, 36, P["accent_soft"], P["accent_soft_hi"],
         P["lav"], radius=11)
  self.addfolder.pack(side="left")
  tk.Frame(bar, bg=P["border"], width=1, height=S(22)).pack(side="left", padx=S(16))
  self.selall = RoundedButton(bar, self.t("all"), self.select_all, 124, 36, P["base"], P["card"], P["sub"],
         hover_fg=P["text"], radius=11)
  self.selall.pack(side="left", padx=(S(0), S(4)))
  self.clear = RoundedButton(bar, self.t("none"), self.clear_selection, 130, 36, P["base"], P["card"], P["sub"],
        hover_fg=P["text"], radius=11)
  self.clear.pack(side="left")
  self.watermark_var = tk.BooleanVar(value=bool(self.settings.get("watermark")))
  self.watermark = Switch(bar, self.t("watermark"), self.watermark_var, self.save_watermark)
  self.watermark.pack(side="right")

  # ── queue
  host = tk.Frame(body, bg=P["base"])
  host.pack(fill="both", expand=True)
  self.canvas = tk.Canvas(host, bg=P["base"], highlightthickness=0, yscrollincrement=S(40))
  self.canvas.pack(side="left", fill="both", expand=True)
  self.scroll = SlimScroll(host, self.canvas.yview)
  self.scroll.pack(side="right", fill="y", padx=(S(4), S(0)))
  self.canvas.configure(yscrollcommand=self.scroll.set)
  self.list = tk.Frame(self.canvas, bg=P["base"])
  self.list_id = self.canvas.create_window((0, 0), window=self.list, anchor="nw")
  self.list.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
  self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.list_id, width=e.width))
  self.canvas.bind_all("<MouseWheel>", self.on_wheel)
  self.empty = EmptyState(self.list, self.t("empty"), self.choose_files)
  self.empty.pack(pady=S(90))

  # ── footer
  tk.Frame(body, bg=P["border"], height=1).pack(fill="x", pady=(S(12), S(0)))
  foot = tk.Frame(body, bg=P["base"])
  foot.pack(fill="x", pady=(S(14), S(0)))
  self.footer = tk.Label(foot, text=self.t("close_hint"), bg=P["base"], fg=P["dim"], font=(F, 8))
  self.footer.pack(side="left")
  self.start = RoundedButton(foot, self.t("start"), self.start_rendering, 172, 44, P["accent"], P["accent_hi"], "#ffffff",
        disabled_bg=P["card"], disabled_fg=P["dim"], font=(F, 10, "bold"), radius=13)
  self.start.pack(side="right")
  self.start.set_enabled(False)

 def on_wheel(self, e):
  if isinstance(e.widget, tk.Text):
   return
  cv = self.canvas if self.page == "queue" else getattr(self, "set_canvas", None)
  try:
   if cv is not None and cv.yview() != (0.0, 1.0):
    cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
  except tk.TclError:
   pass

 def hover_card(self, card):
  def enter(_e):
   card.set_border(P["border_hi"])

  def leave(_e):
   try:
    w = card.winfo_containing(*card.winfo_pointerxy())
   except (KeyError, tk.TclError):
    w = None
   if w is None or not (str(w) == str(card) or str(w).startswith(str(card) + ".")):
    card.set_border(P["border"])

  def walk(w):
   w.bind("<Enter>", enter, add="+")
   w.bind("<Leave>", leave, add="+")
   for c in w.winfo_children():
    walk(c)
  walk(card)
 def drag_start(self,e):self.drag=(e.x_root-self.root.winfo_x(),e.y_root-self.root.winfo_y())
 def drag_move(self,e):self.root.geometry(f"+{e.x_root-self.drag[0]}+{e.y_root-self.drag[1]}")
 def top_hwnd(self):
  hwnd=wintypes.HWND(self.root.winfo_id())
  if os.name=="nt":
   user32=ctypes.windll.user32
   user32.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
   user32.GetAncestor.restype=wintypes.HWND
   top=user32.GetAncestor(hwnd,2)
   if top:hwnd=top
  return hwnd
 def minimize(self):
  if os.name=="nt":
   show=ctypes.windll.user32.ShowWindow;show.argtypes=[wintypes.HWND,ctypes.c_int];show.restype=wintypes.BOOL;show(self.top_hwnd(),6)
  else:self.root.iconify()
 def save_watermark(self):self.settings["watermark"]=bool(self.watermark_var.get());save_settings(self.settings)
 def choose_files(self):
  r=filedialog.askopenfilenames(parent=self.root,title=self.t("files"),filetypes=[("Video","*.mkv *.mov *.mp4"),("All files","*.*")])
  if r:self.add_files([Path(x) for x in r])
 def choose_folder(self):
  d=filedialog.askdirectory(parent=self.root,title=self.t("folder"))
  if d:self.add_files(media_files(Path(d)))
 def add_files(self,paths):
  known={str(j.path).casefold() for j in self.jobs};self.empty.pack_forget()
  for p in paths:
   try:p=p.expanduser().resolve()
   except OSError:continue
   if p.suffix.lower() not in VIDEO_EXTENSIONS or not p.is_file() or str(p).casefold() in known:continue
   known.add(str(p).casefold());j=Job(p)
   index=next((i for i,other in enumerate(self.jobs) if filename_order(p)<filename_order(other.path)),len(self.jobs))
   following=self.jobs[index] if index<len(self.jobs) else None
   self.jobs.insert(index,j);self.add_card(j)
   if following is not None:self.ui[j]["card"].pack_configure(before=self.ui[following]["card"])
   self.pool.submit(self.preflight,j)
  self.update_start()
 def add_card(self, j):
  bg = P["card"]
  card = RoundedCard(self.list)
  card.pack(fill="x", pady=(S(0), S(12)), padx=(S(0), S(10)))
  strip = card
  inner = card.body

  top = tk.Frame(inner, bg=bg)
  top.pack(fill="x")
  var = tk.BooleanVar(value=False)
  check = CheckBox(top, var, lambda job=j, v=var: self.select_job(job, v.get()))
  check.pack(side="left", padx=(S(0), S(14)))

  actions = tk.Frame(top, bg=bg)
  actions.pack(side="right", padx=(S(12), S(0)))
  ghost = dict(bg=bg, hover=P["card_hi"], fg=P["sub"], radius=9)
  retry = RoundedButton(actions, "↻", lambda job=j: self.restart(job), 34, 30, ghost["bg"], ghost["hover"], ghost["fg"],
       font=(F, 13, "bold"), hover_fg=P["text"], radius=9)
  retry.pack(side="left", padx=(S(0), S(4)))
  cancel = RoundedButton(actions, self.t("cancel"), lambda job=j: self.cancel(job), 98, 30,
       mix(bg, P["red"], .14), mix(bg, P["red"], .28), P["red"],
       disabled_bg=bg, disabled_fg=P["dim"], radius=9)
  cancel.pack(side="left")
  remove = RoundedButton(actions, "\uE74D", lambda job=j: self.remove_job(job), 34, 30, bg, P["card_hi"], P["mute"],
       font=("Segoe MDL2 Assets", 14), hover_fg=P["red"], radius=9)
  remove.pack(side="left", padx=(S(4), S(0)))

  badge = RoundedTag(top, self.t("checking"), P["mute"])
  badge.pack(side="right", padx=(S(10), S(0)))

  box = tk.Frame(top, bg=bg)
  box.pack(side="left", fill="x", expand=True)
  f_name = tkfont.Font(family=F, size=10, weight="bold")
  f_dir = tkfont.Font(family=F, size=8)
  name = tk.Label(box, text=j.path.name, bg=bg, fg=P["text"], font=f_name, anchor="w", width=1)
  name.pack(fill="x")
  directory = tk.Label(box, text=str(j.path.parent), bg=bg, fg=P["mute"], font=f_dir, anchor="w", width=1)
  directory.pack(fill="x", pady=(S(1), S(0)))

  def fit(e, n=name, d=directory, job=j, fn=f_name, fd=f_dir):
   n.configure(text=ellipsize(job.path.name, fn, e.width - 4))
   d.configure(text=ellipsize(str(job.path.parent), fd, e.width - 4))
  box.bind("<Configure>", fit)

  progress = RoundedProgress(inner, 8)
  progress.pack(fill="x", pady=(S(11), S(0)))
  bottom = tk.Frame(inner, bg=bg)
  bottom.pack(fill="x", pady=(S(7), S(0)))
  info = tk.Label(bottom, text="", bg=bg, fg=P["sub"], font=(F, 8), anchor="w")
  info.pack(side="left", fill="x", expand=True)
  speed = tk.Label(bottom, text="", bg=bg, fg=P["teal"], font=(F, 8, "bold"))
  speed.pack(side="right")

  self.ui[j] = {"var": var, "check": check, "badge": badge, "progress": progress, "info": info, "speed": speed,
     "retry": retry, "cancel": cancel, "remove": remove, "card": card, "strip": strip, "col": None}
  self.hover_card(card)
 def preflight(self,j):
  available,source=subtitle_check(j.path);duration=probe_duration(j.path);self.events.put(("checked",j,available,source,duration))
 def select_job(self,j,value):
  if j.available and j.status=="ready":
   j.selected=value
   if self.started:j.status="queued" if value else "skipped";self.start_jobs()
  self.update_start()
 def select_all(self):
  if not self.started:
   for j in self.jobs:
    if j.available:j.selected=True;self.ui[j]["var"].set(True)
   self.update_start()
 def clear_selection(self):
  if not self.started:
   for j in self.jobs:j.selected=False;self.ui[j]["var"].set(False)
   self.update_start()
 def update_start(self):
  if not self.started:
   n=sum(j.selected and j.available and j.status=="ready" for j in self.jobs);self.start.set_text(self.t("start_n",n=n) if n else self.t("start"));self.start.set_enabled(n>0)
 def start_rendering(self):
  if self.started or not any(j.selected and j.available for j in self.jobs):return
  self.begin_batch();self.started=True
  for j in self.jobs:
   if j.status=="ready":j.status="queued" if j.selected else "skipped"
   self.ui[j]["check"].configure(state="disabled")
  for b in (self.selall,self.clear):b.set_enabled(False)
  self.watermark.configure(state="disabled");self.settings_btn.set_enabled(False);self.start.set_text(self.t("running"));self.start.set_enabled(False);self.start_jobs()
 def begin_batch(self):
  self.batch_started_at=time.perf_counter();self.batch_success=0;self.batch_failed=0;self.batch_cancelled=0
 def start_jobs(self):
  if not self.started or self.closing:return
  active=sum(j.status in ("preparing","running","cancelling") for j in self.jobs)
  for j in self.jobs:
   if active>=self.settings["max_parallel"]:break
   if j.status=="queued":j.status="preparing";j.cancel_requested=False;j.started_at=time.perf_counter();active+=1;threading.Thread(target=self.render_job,args=(j,),daemon=True).start()

 @staticmethod
 def format_elapsed(seconds):
  total=max(0,int(seconds));hours,rem=divmod(total,3600);minutes,seconds=divmod(rem,60)
  if hours:return f"{hours}h {minutes}m {seconds}s"
  if minutes:return f"{minutes}m {seconds}s"
  return f"{seconds}s"

 def notify_windows(self,message):
  if os.name!="nt":return
  class GUID(ctypes.Structure):
   _fields_=[("Data1",wintypes.DWORD),("Data2",wintypes.WORD),("Data3",wintypes.WORD),("Data4",wintypes.BYTE*8)]
  class NOTIFYICONDATAW(ctypes.Structure):
   _fields_=[("cbSize",wintypes.DWORD),("hWnd",wintypes.HWND),("uID",wintypes.UINT),("uFlags",wintypes.UINT),("uCallbackMessage",wintypes.UINT),("hIcon",wintypes.HANDLE),("szTip",wintypes.WCHAR*128),("dwState",wintypes.DWORD),("dwStateMask",wintypes.DWORD),("szInfo",wintypes.WCHAR*256),("uTimeout",wintypes.UINT),("szInfoTitle",wintypes.WCHAR*64),("dwInfoFlags",wintypes.DWORD),("guidItem",GUID),("hBalloonIcon",wintypes.HANDLE)]
  shell32=ctypes.windll.shell32;notify=shell32.Shell_NotifyIconW;notify.argtypes=[wintypes.DWORD,ctypes.POINTER(NOTIFYICONDATAW)];notify.restype=wintypes.BOOL
  data=NOTIFYICONDATAW();data.cbSize=ctypes.sizeof(data);data.hWnd=self.top_hwnd();data.uID=1
  if not self.tray_icon_added:
   user32=ctypes.windll.user32;user32.LoadIconW.argtypes=[wintypes.HINSTANCE,wintypes.LPCWSTR];user32.LoadIconW.restype=wintypes.HANDLE
   data.hIcon=user32.LoadIconW(None,ctypes.cast(ctypes.c_void_p(32512),wintypes.LPCWSTR));data.uFlags=0x1|0x2|0x4;data.uCallbackMessage=0x8001;data.szTip="Hardsub Studio"
   self.tray_icon_added=bool(notify(0,ctypes.byref(data)))
  data.uFlags=0x10;data.szInfo=message[:255];data.szInfoTitle="Hardsub Studio";data.dwInfoFlags=1
  notify(1,ctypes.byref(data))
  if self.batch_timer is not None:
   try:self.root.after_cancel(self.batch_timer)
   except tk.TclError:pass
  self.batch_timer=self.root.after(12000,self.remove_tray_icon)

 def remove_tray_icon(self):
  if not self.tray_icon_added:return
  class GUID(ctypes.Structure):
   _fields_=[("Data1",wintypes.DWORD),("Data2",wintypes.WORD),("Data3",wintypes.WORD),("Data4",wintypes.BYTE*8)]
  class NOTIFYICONDATAW(ctypes.Structure):
   _fields_=[("cbSize",wintypes.DWORD),("hWnd",wintypes.HWND),("uID",wintypes.UINT),("uFlags",wintypes.UINT),("uCallbackMessage",wintypes.UINT),("hIcon",wintypes.HANDLE),("szTip",wintypes.WCHAR*128),("dwState",wintypes.DWORD),("dwStateMask",wintypes.DWORD),("szInfo",wintypes.WCHAR*256),("uTimeout",wintypes.UINT),("szInfoTitle",wintypes.WCHAR*64),("dwInfoFlags",wintypes.DWORD),("guidItem",GUID),("hBalloonIcon",wintypes.HANDLE)]
  data=NOTIFYICONDATAW();data.cbSize=ctypes.sizeof(data);data.hWnd=self.top_hwnd();data.uID=1
  notify=ctypes.windll.shell32.Shell_NotifyIconW;notify.argtypes=[wintypes.DWORD,ctypes.POINTER(NOTIFYICONDATAW)];notify.restype=wintypes.BOOL
  notify(2,ctypes.byref(data));self.tray_icon_added=False;self.batch_timer=None

 def render_job(self,j):
  ffmpeg=shutil.which("ffmpeg")
  if not ffmpeg:self.events.put(("exit",j,127,"ffmpeg not found in PATH"));return
  if not j.subtitle.is_file():
   extract=[ffmpeg,"-y","-hide_banner","-loglevel","error","-i",str(j.path),"-map","0:s:m:language:rus","-c:s","ass",str(j.subtitle)]
   try:
    p=subprocess.Popen(extract,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",creationflags=NO_WINDOW)
    self.events.put(("process",j,p,"extract"));out,_=p.communicate()
   except OSError as e:self.events.put(("exit",j,127,str(e)));return
   if j.cancel_requested:self.events.put(("exit",j,-1,"cancelled"));return
   if p.returncode or not j.subtitle.is_file():self.events.put(("exit",j,p.returncode or 1,out[-1000:] or "subtitle extraction failed"));return
  if self.watermark_var.get():
   try:self.add_watermark(j.subtitle)
   except OSError as e:self.events.put(("exit",j,1,str(e)));return
  if j.cancel_requested:self.events.put(("exit",j,-1,"cancelled"));return
  maps=audio_maps(j.path);asspath=j.subtitle.resolve().as_posix().replace(":",r"\:").replace("'",r"\'")
  try:
   options=self.settings.get("ffmpeg_options",DEFAULT_OPTIONS).replace("{audio_maps}",shlex.join(maps))
   args=shlex.split(options,posix=True)
   if any(x in args for x in ("-i","-vf","-y","-filter:v","-filter_complex")):raise ValueError("-i, -vf and -y are fixed in the parameters editor.")
   if "-progress" not in args:args += ["-progress","pipe:1"]
   elif args[args.index("-progress")+1:args.index("-progress")+2] != ["pipe:1"]:raise ValueError("Progress requires '-progress pipe:1'.")
   cmd=[ffmpeg,"-y","-hide_banner","-i",str(j.path),"-vf",f"ass='{asspath}',format=yuv420p",*args,str(j.output)]
   p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",bufsize=1,creationflags=NO_WINDOW)
   self.events.put(("process",j,p,"render"));assert p.stdout is not None
   for line in p.stdout:
    line=line.strip()
    if line.startswith("out_time_us="):
     try:self.events.put(("progress",j,int(line.split("=",1)[1])/1000000))
     except ValueError:pass
    elif line.startswith("out_time="):
     sec=self.parse_time(line.split("=",1)[1])
     if sec is not None:self.events.put(("progress",j,sec))
    elif line.startswith("speed="):self.events.put(("speed",j,line.split("=",1)[1]))
    elif line.startswith("progress=end"):self.events.put(("progress",j,j.duration or j.current))
    elif line and (line.startswith("[") or "error" in line.lower()):self.events.put(("log",j,line))
   self.events.put(("exit",j,p.wait(),""))
  except (OSError,ValueError,IndexError) as e:self.events.put(("exit",j,1,str(e)))

 @staticmethod
 def parse_time(value):
  m=re.match(r"(\d+):(\d{2}):(\d{2})(?:\.(\d+))?",value)
  if not m:return None
  h,mi,s=(int(m.group(i)) for i in (1,2,3));frac=float("0."+m.group(4)) if m.group(4) else 0
  return h*3600+mi*60+s+frac

 @staticmethod
 def add_watermark(path):
  text=path.read_text(encoding="utf-8-sig",errors="replace")
  if "@maniarxi" in text:return
  lines=text.splitlines();events=False
  for i,line in enumerate(lines):
   if line.strip()=="[Events]":events=True
   elif events and line.startswith("Format:"):
    lines.insert(i+1,r"Dialogue: 0,0:00:00.00,0:00:02.50,Без теней,Манипулятор,0,10,10,,{\fad(200,200)\fs20\an9\blur\3c&HFFDA1D&\bord1\3c&H000000&\c&HFDFDFD&\fnd_CCTimelord\b0\3a&H00&\4c&H000000&\4a&HFF&}Субтитры всех аниме в ТГ @maniarxi");break
  path.write_text("\n".join(lines)+"\n",encoding="utf-8")

 def cancel(self,j):
  if j.status=="checking":return
  if j.status=="ready":
   j.selected=False;self.ui[j]["var"].set(False);self.update_start();return
  if j.status=="queued":j.status="cancelled";return
  if j.status not in ("preparing","running"):return
  j.status="cancelling";j.cancel_requested=True
  if j.process:threading.Thread(target=self.kill_process,args=(j.process,),daemon=True).start()

 def remove_job(self,j):
  if j not in self.ui:return
  if j.status in ("preparing","running","cancelling"):
   j.remove_requested=True
   self.ui[j]["remove"].set_enabled(False)
   self.cancel(j)
   return
  was_queued=j.status=="queued"
  self.remove_job_now(j)
  if was_queued and self.started:self.start_jobs()

 def remove_job_now(self,j):
  widgets=self.ui.pop(j,None)
  if widgets is None:return
  try:widgets["card"].destroy()
  except tk.TclError:pass
  try:self.jobs.remove(j)
  except ValueError:pass
  if not self.jobs:self.empty.pack(pady=45)
  self.update_start()

 @staticmethod
 def kill_process(p):
  if p.poll() is not None:return
  if os.name=="nt":
   try:
    r=subprocess.run(["taskkill.exe","/F","/T","/PID",str(p.pid)],capture_output=True,timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if r.returncode==0:return
   except (OSError,subprocess.TimeoutExpired):pass
  try:p.kill()
  except OSError:pass

 def restart(self,j):
  if j.status not in ("done","failed","cancelled"):return
  if not self.started:self.begin_batch()
  j.status="queued";j.current=0;j.speed="";j.process=None;j.cancel_requested=False;j.messages.clear();self.started=True;self.settings_btn.set_enabled(False);self.start.set_text(self.t("running"));self.start.set_enabled(False);self.start_jobs()

 # ───────────── navigation ─────────────
 def show_page(self, name):
  if name == "settings" and self.settings_page is None:
   self.build_settings_page()
  self.queue_page.pack_forget()
  if self.settings_page is not None:
   self.settings_page.pack_forget()
  if name == "settings":
   self.settings_page.pack(fill="both", expand=True)
  else:
   self.queue_page.pack(fill="both", expand=True)
  self.page = name
  self.nav_queue.set_selected(name == "queue")
  self.nav_settings.set_selected(name == "settings")

 def on_escape(self):
  if self.page == "settings":
   self.show_page("queue")
  else:
   self.on_close()

 # ───────────── settings page ─────────────
 def section_label(self, parent, text, top=20):
  tk.Label(parent, text=text.upper(), bg=P["base"], fg=P["mute"], font=(F, 8, "bold")).pack(anchor="w", pady=(S(top), S(9)), padx=(S(8), S(0)))

 def card(self, parent):
  c = RoundedCard(parent, radius=22, inset=(28, 4), bar=False)
  c.pack(fill="x", pady=(S(0), S(4)))
  return c

 def setting_row(self, parent, title, desc=None, last=False):
  bg = P["card"]
  row = tk.Frame(parent, bg=bg)
  row.pack(fill="x")
  ctl = tk.Frame(row, bg=bg)
  ctl.pack(side="right", padx=(S(20), 0))
  left = tk.Frame(row, bg=bg)
  left.pack(side="left", fill="x", expand=True, pady=S(16))
  tk.Label(left, text=title, bg=bg, fg=P["text"], font=(F, 10, "bold"), anchor="w").pack(anchor="w")
  if desc:
   d = tk.Label(left, text=desc, bg=bg, fg=P["mute"], font=(F, 9), wraplength=S(300), justify="left")
   d.pack(anchor="w", pady=(S(3), 0))
   left.bind("<Configure>", lambda e, d=d: d.configure(wraplength=max(S(120), e.width - S(8))))
  if not last:
   tk.Frame(parent, bg=P["border"], height=1).pack(fill="x")
  return ctl

 def build_settings_page(self):
  base, bg = P["base"], P["card"]
  page = tk.Frame(self.content, bg=base, padx=S(28), pady=S(22))
  self.settings_page = page
  tk.Label(page, text=self.t("settings"), bg=base, fg=P["text"], font=(F, 22, "bold")).pack(anchor="w")
  tk.Label(page, text=self.t("settings_sub"), bg=base, fg=P["mute"], font=(F, 10)).pack(anchor="w", pady=(S(2), S(6)))
  host = tk.Frame(page, bg=base)
  host.pack(fill="both", expand=True)
  cv = tk.Canvas(host, bg=base, highlightthickness=0, yscrollincrement=S(40))
  cv.pack(side="left", fill="both", expand=True)
  sb = SlimScroll(host, cv.yview)
  sb.pack(side="right", fill="y", padx=(S(4), S(0)))
  cv.configure(yscrollcommand=sb.set)
  inner = tk.Frame(cv, bg=base)
  wid = cv.create_window((0, 0), window=inner, anchor="nw")
  inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
  cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width - S(10)))
  self.set_canvas = cv

  # ── general
  self.section_label(inner, self.t("sec_general"), 10)
  b = self.card(inner).body
  ctl = self.setting_row(b, self.t("language"))
  Segmented(ctl, [("ru", "Русский"), ("en", "English"), ("ja", "日本語")], self.lang, self.set_language,
    width=300, height=36).pack()
  ctl = self.setting_row(b, self.t("ui_scale"), self.t("scale_hint"))
  scale_options = [(v, f"{v}%" + (f" ({self.t('scale_default')})" if v == 100 else "")) for v in SCALE_PRESETS]
  Dropdown(ctl, scale_options, self.settings.get("ui_scale", 100), self.request_scale, width=210, height=36).pack()
  ctl = self.setting_row(b, self.t("notify_finish"))
  Segmented(ctl, [("off", self.t("notify_off")), ("every", self.t("notify_every")), ("all", self.t("notify_all"))],
    self.settings.get("notify_on_finish", "off"), self.set_notify, width=340, height=36).pack()
  ctl = self.setting_row(b, self.t("parallel"), self.t("resource_warning"))
  Stepper(ctl, self.settings["max_parallel"], 1, MAX_PARALLEL, self.set_parallel).pack()
  ctl = self.setting_row(b, self.t("context"), last=True)
  ctx = tk.BooleanVar(value=bool(self.settings.get("context_menu")))
  Switch(ctl, "", ctx, lambda: self.set_context(ctx)).pack()

  # ── encoding
  self.section_label(inner, self.t("sec_encoding"))
  b = self.card(inner).body
  head = tk.Frame(b, bg=bg)
  head.pack(fill="x", pady=(S(18), S(0)))
  self.profile_selector = Segmented(head, [("cpu", "CPU"), ("nvidia", "NVIDIA"), ("radeon", "RADEON"), ("custom", "Custom")],
    self.ed_profile, self.switch_profile, width=340, height=36)
  self.profile_selector.pack(side="right", padx=(S(16), 0))
  left = tk.Frame(head, bg=bg)
  left.pack(side="left", fill="x", expand=True)
  tk.Label(left, text=self.t("options"), bg=bg, fg=P["text"], font=(F, 10, "bold")).pack(anchor="w")
  note = tk.Label(left, text=self.t("builtin"), bg=bg, fg=P["mute"], font=(F, 9), wraplength=S(300), justify="left")
  note.pack(anchor="w", pady=(S(3), 0))
  left.bind("<Configure>", lambda e: note.configure(wraplength=max(S(120), e.width - S(8))))
  tint = mix(P["card"], P["peach"], .10)
  hint = tk.Frame(b, bg=tint, padx=S(16), pady=S(10))
  hint.pack(fill="x", pady=(S(16), S(12)))
  self.ed_hint = tk.Label(hint, text="", bg=tint, fg=P["peach"], wraplength=S(640), justify="left", font=(F, 8, "bold"))
  self.ed_hint.pack(anchor="w")
  wrap = tk.Frame(b, bg=P["border"], padx=S(1), pady=S(1))
  wrap.pack(fill="x")
  field = tk.Text(wrap, height=15, width=10, bg=P["field"], fg=P["text"], insertbackground=P["lav"],
      selectbackground=P["accent_soft_hi"], selectforeground=P["text"], font=("Consolas", 10),
      relief="flat", bd=0, highlightthickness=0, padx=S(16), pady=S(14), spacing1=S(2), spacing3=S(2), undo=True)
  field.pack(fill="x")
  field.tag_configure("flag", foreground=P["blue"])
  field.tag_configure("var", foreground=P["peach"])
  field.bind("<<Modified>>", self.editor_modified)
  self.ed_field = field
  row = tk.Frame(b, bg=bg)
  row.pack(fill="x", pady=(S(16), S(18)))
  self.dialog_button(row, self.t("save"), self.save_editor, True, width=170).pack(side="right")
  self.ed_status = tk.Label(row, text="", bg=bg, fg=P["green"], font=(F, 9, "bold"))
  self.ed_status.pack(side="right", padx=S(16))
  self.load_editor()

  # ── system
  self.section_label(inner, self.t("sec_system"))
  b = self.card(inner).body
  ctl = self.setting_row(b, self.t("deps"), last=True)
  self.dialog_button(ctl, self.t("check"), self.check_deps, width=140).pack()
  self.dep_labels = {}
  for tool in ("ffmpeg", "ffprobe"):
   row = tk.Frame(b, bg=bg)
   row.pack(fill="x", pady=(S(0), S(10)))
   lbl = tk.Label(row, text="", bg=bg, fg=P["sub"], font=("Consolas", 9), anchor="w", justify="left", wraplength=S(700))
   lbl.pack(side="left", fill="x", expand=True)
   self.dep_labels[tool] = lbl
  self.dep_download = self.dialog_button(b, self.t("download") + " FFmpeg",
    lambda: webbrowser.open(FFMPEG_DOWNLOAD_URL), width=190)
  tk.Frame(inner, bg=base, height=S(24)).pack()
  self.root.after(80, self.check_deps)

 def dialog_button(self, parent, label, command, accent=False, width=430):
  if accent:
   return RoundedButton(parent, label, command, width, 42, P["accent"], P["accent_hi"], "#ffffff", font=(F, 10, "bold"))
  return RoundedButton(parent, label, command, width, 38, P["field"], P["card_hi"], P["text"], font=(F, 9, "bold"),
       outline=P["border"])

 def rebuild_settings(self):
  if self.settings_page is None:
   return
  self.stash_editor()
  self.settings_page.destroy()
  self.settings_page = None
  self.build_settings_page()
  if self.page == "settings":
   self.settings_page.pack(fill="both", expand=True)

 # ───────────── instant-apply handlers ─────────────
 def set_language(self, code):
  if code == self.lang:
   return
  if self.settings.get("context_menu"):
   try:
    install_context(True, code)
   except OSError:
    pass
  self.settings["language"] = code
  save_settings(self.settings)
  self.lang = code
  self.refresh_text()

 def set_notify(self, value):
  self.settings["notify_on_finish"] = value
  save_settings(self.settings)

 def set_parallel(self, value):
  self.settings["max_parallel"] = max(1, min(MAX_PARALLEL, int(value)))
  save_settings(self.settings)

 def set_context(self, var):
  enabled = bool(var.get())
  try:
   install_context(enabled, self.lang)
  except OSError as e:
   messagebox.showerror(self.t("error"), str(e), parent=self.root)
   var.set(not enabled)
   return
  self.settings["context_menu"] = enabled
  save_settings(self.settings)

 # ───────────── FFmpeg editor ─────────────
 def paint_editor(self):
  field = self.ed_field
  for tag in ("flag", "var"):
   field.tag_remove(tag, "1.0", "end")
  content = field.get("1.0", "end-1c")
  for m in re.finditer(r"(?<![\w$])-{1,2}[A-Za-z][\w:]*", content):
   field.tag_add("flag", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
  for m in re.finditer(r"\$\{[^}]+\}|\$[A-Za-z_]+|\{audio_maps\}", content):
   field.tag_add("var", f"1.0+{m.start()}c", f"1.0+{m.end()}c")

 def load_editor(self):
  text = self.ed_draft
  self.ed_loading = True
  self.ed_field.configure(state="normal")
  self.ed_field.delete("1.0", "end")
  self.ed_field.insert("1.0", text)
  self.ed_field.edit_reset()
  self.ed_field.edit_modified(False)
  self.ed_field.configure(state="normal" if self.ed_profile=="custom" else "disabled")
  self.ed_loading = False
  self.paint_editor()
  self.ed_hint.configure(text=self.t("middle") + "\n" + self.t("fixed"))
  self.update_ed_status()

 def stash_editor(self):
  try:
   self.ed_draft = self.ed_field.get("1.0", "end-1c")
   if self.ed_profile=="custom":
    self.remember_custom(self.ed_draft)
  except (AttributeError, tk.TclError):pass

 def remember_custom(self, text):
  if self.settings.get("custom_options") != text:
   self.settings["custom_options"]=text
   save_settings(self.settings)

 def editor_modified(self, _event=None):
  if not self.ed_field.edit_modified():return
  self.ed_field.edit_modified(False)
  if getattr(self,"ed_loading",False):return
  self.ed_draft = self.ed_field.get("1.0", "end-1c")
  self.ed_profile = matching_profile(self.ed_draft)
  if self.ed_profile=="custom":self.remember_custom(self.ed_draft)
  else:self.ed_field.configure(state="disabled")
  self.profile_selector.set(self.ed_profile)
  self.paint_editor()

 def switch_profile(self, profile):
  self.stash_editor()
  if profile == "custom":
   self.ed_draft=self.settings.get("custom_options",self.ed_draft)
   self.ed_profile="custom"
  else:
   self.ed_profile=profile
   self.ed_draft=ENCODER_PROFILES[profile]
  self.profile_selector.set(self.ed_profile)
  self.load_editor()

 def update_ed_status(self):
  try:
   self.ed_status.configure(text="")
  except tk.TclError:
   pass

 def save_editor(self):
  text = self.ed_field.get("1.0", "end-1c")
  self.settings["ffmpeg_options"] = text
  self.settings["advanced_command"] = ""
  if matching_profile(text)=="custom":self.settings["custom_options"]=text
  save_settings(self.settings)
  self.ed_draft=text
  try:
   self.ed_status.configure(text="✓  " + self.t("saved"), fg=P["green"])
  except tk.TclError:
   return
  self.root.after(2200, self.update_ed_status)

 # ───────────── dependencies ─────────────
 def check_deps(self):
  missing = False
  for tool, lbl in self.dep_labels.items():
   exe = shutil.which(tool)
   try:
    if exe:
     try:
      r = subprocess.run([exe, "-version"], capture_output=True, text=True, encoding="utf-8",
          errors="replace", timeout=10, creationflags=NO_WINDOW)
      version = (r.stdout or r.stderr).splitlines()[0]
     except Exception:
      version = exe
     lbl.configure(text=f"✓  {tool}   {version}\n    {exe}", fg=P["green"])
    else:
     lbl.configure(text=f"✗  {tool}   {self.t('not_found')}", fg=P["red"])
     missing = True
   except tk.TclError:
    return
  if missing:
   self.dep_download.pack(anchor="e", pady=(S(0), S(12)))
  else:
   self.dep_download.pack_forget()

 # ───────────── interface scale ─────────────
 def apply_scaling(self, pct):
  set_sc(pct / 100)
  self.root.tk.call("tk", "scaling", self.base_scaling * SC)

 def fit_window(self, center=None):
  sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
  bw, bh = min(1280, max(1080, sw - 70)), min(900, max(620, sh - 70))
  w, h = min(S(bw), sw - 20), min(S(bh), sh - 20)  # window follows the scale both ways
  self.width, self.height = w, h
  if center is None:
   x, y = (sw - w) // 2, (sh - h) // 2
  else:
   x, y = center[0] - w // 2, center[1] - h // 2
  x, y = max(0, min(x, sw - w)), max(0, min(y, sh - h))
  self.root.geometry(f"{w}x{h}+{x}+{y}")

 def request_scale(self, pct):
  """Debounced: many clicks / wheel ticks collapse into one rebuild."""
  self.pending_scale = max(50, min(200, int(pct)))
  if getattr(self, "scale_job", None):
   self.root.after_cancel(self.scale_job)
  self.scale_job = self.root.after(140, self.flush_scale)

 def flush_scale(self):
  self.scale_job = None
  pct, self.pending_scale = self.pending_scale, None
  if pct is not None:
   self.apply_ui_scale(pct)

 def zoom(self, d):
  cur = getattr(self, "pending_scale", None) or self.settings.get("ui_scale", 100)
  if d == 0:
   new = 100
  elif d > 0:
   new = next((p for p in SCALE_PRESETS if p > cur), SCALE_PRESETS[-1])
  else:
   new = next((p for p in reversed(SCALE_PRESETS) if p < cur), SCALE_PRESETS[0])
  self.request_scale(new)
  return "break"

 def apply_ui_scale(self, pct):
  pct = max(50, min(200, int(pct)))
  if pct == self.settings.get("ui_scale", 100):
   return
  self.settings["ui_scale"] = pct
  save_settings(self.settings)
  self.apply_scaling(pct)
  self.rebuild_ui()

 def rebuild_ui(self):
  """Rebuild the whole interface at the new scale, keeping queue, selection, page and scroll position."""
  page = self.page
  self.stash_editor()
  sel = {j: bool(u["var"].get()) for j, u in self.ui.items()}
  try:
   frac = self.canvas.yview()[0]
  except tk.TclError:
   frac = 0.0
  center = (self.root.winfo_x() + self.root.winfo_width() // 2, self.root.winfo_y() + self.root.winfo_height() // 2)
  self.fit_window(center)
  self.shell.destroy()
  self.ui, self.settings_page = {}, None
  self.build_ui()
  for j in self.jobs:
   if j in sel:
    self.add_card(j)
    self.ui[j]["var"].set(sel[j])
  if self.ui:
   self.empty.pack_forget()
  self.refresh_text()
  if self.started:
   self.watermark.configure(state="disabled")
   self.start.set_text(self.t("running"))
   self.start.set_enabled(False)
  if page == "settings":
   self.show_page("settings")
  self.root.update_idletasks()
  self.canvas.yview_moveto(frac)


 def refresh_text(self):
  self.root.title("Hardsub Studio")
  self.brand.configure(text=self.t("brand"))
  self.head.configure(text=self.t("title"))
  self.subtitle.configure(text=self.t("subtitle"))
  self.addfiles.set_text(self.t("files"))
  self.addfolder.set_text(self.t("folder"))
  self.selall.set_text(self.t("all"))
  self.clear.set_text(self.t("none"))
  self.watermark.configure(text=self.t("watermark"))
  self.footer.configure(text=self.t("close_hint"))
  self.empty.configure(text=self.t("empty"))
  for j, u in self.ui.items():
   u["cancel"].set_text(self.t("cancel"))
  self.nav_queue.set_text(self.t("nav_queue"))
  self.nav_settings.set_text(self.t("settings"))
  if self.settings_page is not None:
   self.root.after(10, self.rebuild_settings)
  self.update_start()

 def on_close(self):
  active=any(j.status in ("preparing","running","cancelling") for j in self.jobs)
  if active and not messagebox.askyesno("Hardsub Studio",self.t("confirm"),parent=self.root):return
  self.closing=True
  for j in self.jobs:
   if j.status in ("preparing","running"):self.cancel(j)
   elif j.status in ("ready","checking","queued"):j.status="cancelled"
  self.tick()

 def tick(self):
  while True:
   try:e=self.events.get_nowait()
   except queue.Empty:break
   kind,j,*v=e
   if kind=="incoming":
    if not self.closing:
     self.add_files([Path(p) for p in v[0]])
     self.root.deiconify();self.root.lift();self.root.focus_force()
    continue
   if j not in self.ui:continue
   if kind=="checked":
    if j.status!="cancelled":
     j.available,j.source,j.duration=v;j.selected=j.available
     j.status=("queued" if self.started and j.available else "ready" if j.available else "unavailable")
     self.ui[j]["var"].set(j.available)
   elif kind=="process":
    j.process,phase=v
    if j.status!="cancelling":j.status="preparing" if phase=="extract" else "running"
    if j.cancel_requested:threading.Thread(target=self.kill_process,args=(j.process,),daemon=True).start()
   elif kind=="progress":j.current=v[0]
   elif kind=="speed":j.speed=v[0]
   elif kind=="log":j.messages.append(v[0]);del j.messages[:-8]
   elif kind=="exit":
    code,err=v;j.process=None
    if j.status=="cancelling" or j.cancel_requested:
     j.status="cancelled"
     try:j.output.unlink(missing_ok=True)
     except OSError:pass
     if not j.remove_requested:self.batch_cancelled+=1
     if j.remove_requested:self.remove_job_now(j)
    elif code==0:
     j.status="done";j.current=j.duration or j.current;j.speed="";self.batch_success+=1
     elapsed=max(0,time.perf_counter()-(j.started_at or time.perf_counter()))
     if self.settings.get("notify_on_finish")=="every":self.notify_windows(f"Hardsubbed {j.path.stem} in {self.format_elapsed(elapsed)}")
    else:
     j.status="failed";j.messages.append(err or f"Exit code {code}");self.batch_failed+=1
     if self.settings.get("notify_on_finish")=="every":self.notify_windows(f"Failed to hardsub {j.path.stem}")
     try:j.output.unlink(missing_ok=True)
     except OSError:pass
  if self.started and not self.closing:
   self.start_jobs()
   active_now=any(j.status in ("preparing","running","cancelling") for j in self.jobs)
   pending_now=any(j.status in ("queued","checking") for j in self.jobs)
   if not active_now and not pending_now:
    if self.settings.get("notify_on_finish")=="all" and (self.batch_success or self.batch_failed):
     elapsed=max(0,time.perf_counter()-(self.batch_started_at or time.perf_counter()));total=self.batch_success+self.batch_failed+self.batch_cancelled
     if self.batch_success:message=f"Hardsubbed {self.batch_success} of {total} videos in {self.format_elapsed(elapsed)}"
     else:message=f"Hardsub batch finished in {self.format_elapsed(elapsed)}"
     if self.batch_failed:message+=f" · {self.batch_failed} failed"
     if self.batch_cancelled:message+=f" · {self.batch_cancelled} cancelled"
     self.notify_windows(message)
    self.started=False
    self.selall.set_enabled(True);self.clear.set_enabled(True);self.watermark.configure(state="normal");self.settings_btn.set_enabled(True)
    self.start.set_text(self.t("start"));self.update_start()
  active=[j for j in self.jobs if j.status in ("preparing","running","cancelling")]
  if self.started and not active and not any(j.status=="queued" for j in self.jobs):self.settings_btn.set_enabled(True)
  speeds=[float(j.speed[:-1]) for j in active if re.fullmatch(r"[0-9.]+x",j.speed)];avg=f"{sum(speeds)/len(speeds):.2f}x" if speeds else "—"
  self.active_label.configure(text=f"{self.t('active')} {len(active)}/{self.settings['max_parallel']}");self.avg_label.configure(text=f"{self.t('avg')}  {avg}")
  for j,u in self.ui.items():
   col=self.STATUS_COLOR.get(j.status,P["mute"])
   u["badge"].set(self.t(self.STATE.get(j.status,"checking")),col)
   u["strip"].accent(col)
   if j.status=="done":pct=100;cur=j.duration or j.current
   elif j.duration:cur=min(j.current,j.duration);pct=max(0,min(100,cur/j.duration*100))
   else:cur=0;pct=0
   u["progress"].set(pct,col)
   if j.status=="unavailable":info=self.t("no_probe" if j.source=="no_probe" else "no_subs")
   elif j.status=="ready":info=self.t(j.source)
   elif j.status=="preparing":info=self.t("extract")
   elif j.status=="failed" and j.messages:info=j.messages[-1][:100]
   else:info=f"{pct:5.1f}%   {self.clock(cur)} / {self.clock(j.duration)}"
   u["info"].configure(text=info,fg=P["red"] if j.status in ("failed","unavailable") else P["sub"]);u["speed"].configure(text=j.speed if j.status=="running" else "")
   u["check"].configure(state="normal" if j.available and j.status=="ready" else "disabled")
   u["cancel"].set_enabled(j.status in ("ready","queued","preparing","running"));u["retry"].set_enabled(j.status in ("done","failed","cancelled"))
  self.update_start()
  if self.closing:
   if any(j.status in ("preparing","running","cancelling") for j in self.jobs):self.root.after(150,self.tick)
   else:self.root.destroy()
  else:self.root.after(150,self.tick)

 @staticmethod
 def clock(value):
  if value is None:return "--:--:--"
  n=max(0,int(value));return f"{n//3600:02d}:{n%3600//60:02d}:{n%60:02d}"

def startup_paths(args):
 out=[];i=0
 while i<len(args):
  arg=args[i]
  if arg in ("--folder","--file") and i+1<len(args):
   p=Path(args[i+1]).expanduser();i+=2
   out.extend(media_files(p) if arg=="--folder" and p.is_dir() else [p])
  else:
   p=Path(arg).expanduser();i+=1;out.extend(media_files(p) if p.is_dir() else [p])
 return out

def instance_address():
 user=hashlib.sha256(str(Path.home()).casefold().encode("utf-8")).hexdigest()[:16]
 return rf"\\.\pipe\HardsubStudio-{user}"

def claim_instance():
 """Keep the named mutex open for the lifetime of the primary instance."""
 kernel=ctypes.WinDLL("kernel32",use_last_error=True)
 kernel.CreateMutexW.argtypes=[wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR]
 kernel.CreateMutexW.restype=wintypes.HANDLE
 handle=kernel.CreateMutexW(None,False,"Local\\"+instance_address().rsplit("\\",1)[-1])
 if not handle:return None,False
 return handle,ctypes.get_last_error()!=183

def forward_to_instance(paths):
 for _ in range(60):
  try:
   with Client(instance_address(),family="AF_PIPE") as conn:
    conn.send_bytes(json.dumps([str(p) for p in paths],ensure_ascii=False).encode("utf-8"))
    if conn.poll(3) and conn.recv_bytes(16)==b"ok":return True
  except (OSError,EOFError,ValueError):pass
  time.sleep(.1)
 return False

def listen_for_files(app):
 listener=Listener(instance_address(),family="AF_PIPE")
 def receive():
  while True:
   try:
    with listener.accept() as conn:
     paths=json.loads(conn.recv_bytes(1024*1024).decode("utf-8"))
     if isinstance(paths,list) and all(isinstance(p,str) for p in paths):
      app.events.put(("incoming",None,paths));conn.send_bytes(b"ok")
   except (OSError,EOFError,ValueError):continue
 threading.Thread(target=receive,daemon=True).start()
 return listener

def main():
 initial=startup_paths(sys.argv[1:]);handle,primary=claim_instance()
 if handle and not primary:
  try:
   if forward_to_instance(initial):return 0
   messagebox.showerror("Hardsub Studio","Could not send videos to the running Hardsub Studio window.")
  finally:ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
  return 1
 app=HardsubStudio(initial);listener=listen_for_files(app) if handle else None
 try:app.root.mainloop()
 finally:
  if listener:listener.close()
  if handle:ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
  app.pool.shutdown(wait=False)
 return 0
if __name__=="__main__":raise SystemExit(main())
