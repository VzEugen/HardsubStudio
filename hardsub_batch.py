from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path

MAX_PARALLEL = 5
BASH_EXE = Path(r"C:\Program Files\Git\bin\bash.exe")
WORKER = Path(__file__).with_name("hardsub_video.sh")
PROGRESS_RE = re.compile(r"time=(\d{1,3}:\d{2}:\d{2})\s+speed=([0-9.]+x)")


@dataclass
class Job:
    path: Path
    watermark: bool
    status: str = "queued"
    duration: float | None = None
    current: float = 0.0
    speed: str = ""
    process: subprocess.Popen[str] | None = None
    messages: list[str] = field(default_factory=list)

    @property
    def output(self) -> Path:
        return self.path.with_name(self.path.stem + "_HS.mp4")


def duration_seconds(path: Path) -> float | None:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if result.returncode == 0:
            return float(result.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def parse_args(argv: list[str]) -> tuple[bool, list[Path]]:
    watermark = False
    args = list(argv)
    if args and args[0] in ("--watermark", "-y"):
        watermark = True
        args.pop(0)
    elif args and args[0] == "--no-watermark":
        args.pop(0)
    elif len(args) == 2 and args[1].lower() in ("y", "n"):
        watermark = args[1].lower() == "y"
        args.pop()
    if not args:
        print("Usage: hardsub [--watermark] <video1> [video2 ...]")
        return watermark, []
    return watermark, [Path(arg).expanduser().resolve() for arg in args]


def kill_process_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["taskkill.exe", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        process.kill()
    except OSError:
        pass


MOCHA = {
    "crust": "#11111B", "mantle": "#181825", "base": "#1E1E2E",
    "surface0": "#313244", "surface1": "#45475A", "surface2": "#585B70",
    "overlay0": "#6C7086", "subtext0": "#A6ADC8", "text": "#CDD6F4",
    "rosewater": "#F5E0DC", "pink": "#F5C2E7", "red": "#F38BA8", "peach": "#FAB387",
    "yellow": "#F9E2AF", "green": "#A6E3A1", "teal": "#94E2D5",
    "blue": "#89B4FA", "mauve": "#CBA6F7", "lavender": "#B4BEFE",
}


class RoundedButton(tk.Canvas):
    def __init__(self, parent, text, command, width, height, bg, hover, fg, disabled_bg=None, disabled_fg=None, font=("Segoe UI", 9, "bold")):
        self.color_bg = bg
        self.color_hover = hover
        self.color_fg = fg
        self.color_disabled_bg = disabled_bg or MOCHA["surface0"]
        self.color_disabled_fg = disabled_fg or MOCHA["overlay0"]
        self.label_text = text
        self.command = command
        self.enabled = True
        self.hovered = False
        super().__init__(parent, width=width, height=height, bg=parent.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.font = font
        self.bind("<Configure>", lambda _event: self.draw())
        self.bind("<Enter>", self.on_enter)
        self.bind("<Leave>", self.on_leave)
        self.bind("<Button-1>", self.on_click)
        self.draw()

    def draw(self):
        self.delete("all")
        width = max(2, self.winfo_width())
        height = max(2, self.winfo_height())
        fill = self.color_disabled_bg if not self.enabled else (self.color_hover if self.hovered else self.color_bg)
        fg = self.color_disabled_fg if not self.enabled else self.color_fg
        radius = height / 2
        self.create_rectangle(radius, 1, width-radius, height-1, fill=fill, outline=fill)
        self.create_oval(1, 1, height-1, height-1, fill=fill, outline=fill)
        self.create_oval(width-height+1, 1, width-1, height-1, fill=fill, outline=fill)
        self.create_text(width/2, height/2, text=self.label_text, fill=fg, font=self.font)
        self.configure(cursor="hand2" if self.enabled else "arrow")

    def on_enter(self, _event=None):
        self.hovered = True
        self.draw()

    def on_leave(self, _event=None):
        self.hovered = False
        self.draw()

    def on_click(self, _event=None):
        if self.enabled:
            self.command()

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.draw()

    def set_text(self, text):
        self.label_text = text
        self.draw()


class RoundedTag(tk.Canvas):
    def __init__(self, parent, text, width=112, height=25):
        self.label_text = text
        self.fill = MOCHA["surface1"]
        self.fg = MOCHA["subtext0"]
        super().__init__(parent, width=width, height=height, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _event: self.draw())
        self.draw()

    def set(self, text, fill, fg):
        self.label_text, self.fill, self.fg = text, fill, fg
        self.draw()

    def draw(self):
        self.delete("all")
        width, height = max(2, self.winfo_width()), max(2, self.winfo_height())
        radius = height / 2
        self.create_rectangle(radius, 1, width-radius, height-1, fill=self.fill, outline=self.fill)
        self.create_oval(1, 1, height-1, height-1, fill=self.fill, outline=self.fill)
        self.create_oval(width-height+1, 1, width-1, height-1, fill=self.fill, outline=self.fill)
        self.create_text(width/2, height/2, text=self.label_text, fill=self.fg, font=("Segoe UI", 8, "bold"))


class RoundedProgress(tk.Canvas):
    def __init__(self, parent, height=10):
        self.percent = 0.0
        super().__init__(parent, height=height, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _event: self.draw())
        self.draw()

    def set(self, percent):
        self.percent = max(0.0, min(100.0, percent))
        self.draw()

    def draw(self):
        self.delete("all")
        width, height = max(2, self.winfo_width()), max(2, self.winfo_height())
        radius = height / 2
        track = MOCHA["surface1"]
        self.create_rectangle(radius, 1, width-radius, height-1, fill=track, outline=track)
        self.create_oval(1, 1, height-1, height-1, fill=track, outline=track)
        self.create_oval(width-height+1, 1, width-1, height-1, fill=track, outline=track)
        fill_width = (width - 2) * self.percent / 100.0
        if fill_width <= 1:
            return
        color = MOCHA["green"] if self.percent >= 100 else MOCHA["mauve"]
        if fill_width <= height:
            self.create_oval(1, 1, min(width-1, fill_width+height-1), height-1, fill=color, outline=color)
        else:
            right = min(width-1, fill_width)
            self.create_rectangle(radius, 1, right-radius, height-1, fill=color, outline=color)
            self.create_oval(1, 1, height-1, height-1, fill=color, outline=color)
            if self.percent >= 100:
                self.create_oval(width-height+1, 1, width-1, height-1, fill=color, outline=color)


class HardsubApp:
    STATE_STYLE = {
        "queued": ("В ОЧЕРЕДИ", MOCHA["surface1"], MOCHA["text"]),
        "running": ("РЕНДЕР", MOCHA["mauve"], MOCHA["crust"]),
        "cancelling": ("ОСТАНОВКА", MOCHA["peach"], MOCHA["crust"]),
        "done": ("ГОТОВО", MOCHA["green"], MOCHA["crust"]),
        "failed": ("ОШИБКА", MOCHA["red"], MOCHA["crust"]),
        "cancelled": ("ОТМЕНЕНО", MOCHA["surface1"], MOCHA["subtext0"]),
    }

    def __init__(self, jobs: list[Job]):
        self.jobs = jobs
        self.events: queue.Queue[tuple] = queue.Queue()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.configure(bg=MOCHA["crust"])
        self.root.bind("<Escape>", lambda _event: self.on_close())
        self.closing = False
        self.rows: list[dict] = []
        self.drag_offset = (0, 0)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1120, max(930, screen_w - 80))
        height = min(850, max(520, screen_h - 70))
        self.root.geometry(f"{width}x{height}+{(screen_w-width)//2}+{(screen_h-height)//2}")

        shell = tk.Frame(self.root, bg=MOCHA["surface0"], padx=1, pady=1)
        shell.pack(fill="both", expand=True)
        app = tk.Frame(shell, bg=MOCHA["base"])
        app.pack(fill="both", expand=True)

        titlebar = tk.Frame(app, bg=MOCHA["mantle"], height=52)
        titlebar.pack(fill="x")
        titlebar.pack_propagate(False)
        brand = tk.Label(titlebar, text="◉", bg=MOCHA["mantle"], fg=MOCHA["mauve"], font=("Segoe UI", 17, "bold"))
        brand.pack(side="left", padx=(18, 9))
        brand_box = tk.Frame(titlebar, bg=MOCHA["mantle"])
        brand_box.pack(side="left", fill="y", pady=8)
        tk.Label(brand_box, text="HARDSUB STUDIO", bg=MOCHA["mantle"], fg=MOCHA["text"], font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(brand_box, text="BATCH RENDER", bg=MOCHA["mantle"], fg=MOCHA["overlay0"], font=("Segoe UI", 7, "bold")).pack(anchor="w")
        self.close_button = RoundedButton(titlebar, "×", self.on_close, 34, 30, MOCHA["surface0"], MOCHA["red"], MOCHA["text"], font=("Segoe UI", 16, "normal"))
        self.close_button.pack(side="right", padx=12)
        for widget in (titlebar, brand, brand_box, *brand_box.winfo_children()):
            widget.bind("<ButtonPress-1>", self.begin_drag)
            widget.bind("<B1-Motion>", self.move_window)

        content = tk.Frame(app, bg=MOCHA["base"], padx=22, pady=18)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="ОЧЕРЕДЬ РЕНДЕРА", bg=MOCHA["base"], fg=MOCHA["mauve"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        tk.Label(content, text="Видео обрабатываются параллельно", bg=MOCHA["base"], fg=MOCHA["text"], font=("Segoe UI", 19, "bold")).pack(anchor="w", pady=(3, 2))
        tk.Label(content, text="До пяти задач одновременно · завершённые остаются на 100%", bg=MOCHA["base"], fg=MOCHA["subtext0"], font=("Segoe UI", 9)).pack(anchor="w")

        summary_card = tk.Frame(content, bg=MOCHA["surface0"], padx=14, pady=10)
        summary_card.pack(fill="x", pady=(16, 12))
        self.summary = tk.StringVar(value="Подготовка очереди…")
        tk.Label(summary_card, text="АКТИВНЫЕ ЗАДАЧИ", bg=MOCHA["surface0"], fg=MOCHA["overlay0"], font=("Segoe UI", 8, "bold")).pack(side="left")
        self.summary_value = tk.Label(summary_card, textvariable=self.summary, bg=MOCHA["surface0"], fg=MOCHA["teal"], font=("Segoe UI", 10, "bold"))
        self.summary_value.pack(side="right")

        list_host = tk.Frame(content, bg=MOCHA["base"])
        list_host.pack(fill="both", expand=True)
        self.list_canvas = tk.Canvas(list_host, bg=MOCHA["base"], highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(list_host, orient="vertical", command=self.list_canvas.yview,
                                 bg=MOCHA["surface0"], troughcolor=MOCHA["base"], activebackground=MOCHA["surface1"],
                                 highlightthickness=0, bd=0, relief="flat", width=10)
        self.list_canvas.configure(yscrollcommand=scrollbar.set)
        self.list_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y", padx=(8, 0))
        self.list_frame = tk.Frame(self.list_canvas, bg=MOCHA["base"])
        self.list_window = self.list_canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.list_frame.bind("<Configure>", self.on_list_configure)
        self.list_canvas.bind("<Configure>", lambda event: self.list_canvas.itemconfigure(self.list_window, width=event.width))
        self.list_canvas.bind_all("<MouseWheel>", self.on_mousewheel)

        for number, job in enumerate(jobs, 1):
            self.create_job_card(number, job)

        footer = tk.Frame(content, bg=MOCHA["base"])
        footer.pack(fill="x", pady=(12, 0))
        tk.Label(footer, text="↻  Повторить задачу", bg=MOCHA["base"], fg=MOCHA["overlay0"], font=("Segoe UI", 8)).pack(side="left")
        tk.Label(footer, text="Закрытие остановит активные рендеры", bg=MOCHA["base"], fg=MOCHA["overlay0"], font=("Segoe UI", 8)).pack(side="right")
        self.root.after(100, self.tick)

    def create_job_card(self, number: int, job: Job) -> None:
        card = tk.Frame(self.list_frame, bg=MOCHA["surface0"], highlightbackground=MOCHA["surface1"], highlightthickness=1, padx=14, pady=11)
        card.pack(fill="x", pady=(0, 9), padx=(1, 8))
        top = tk.Frame(card, bg=MOCHA["surface0"])
        top.pack(fill="x")
        number_tag = RoundedTag(top, f"{number:02d}", width=36, height=25)
        number_tag.set(f"{number:02d}", MOCHA["surface1"], MOCHA["lavender"])
        number_tag.pack(side="left", padx=(0, 10))
        title_area = tk.Frame(top, bg=MOCHA["surface0"])
        title_area.pack(side="left", fill="x", expand=True)
        name = tk.Label(title_area, text=job.path.name, bg=MOCHA["surface0"], fg=MOCHA["text"], font=("Segoe UI", 10, "bold"), anchor="w", justify="left", wraplength=760)
        name.pack(fill="x", anchor="w")
        path_label = tk.Label(title_area, text=str(job.path.parent), bg=MOCHA["surface0"], fg=MOCHA["overlay0"], font=("Segoe UI", 8), anchor="w")
        path_label.pack(fill="x", anchor="w", pady=(1, 0))
        actions = tk.Frame(top, bg=MOCHA["surface0"])
        actions.pack(side="right", padx=(12, 0))
        restart = RoundedButton(actions, "↻", lambda j=job: self.restart(j), 34, 30, MOCHA["surface1"], MOCHA["mauve"], MOCHA["mauve"], font=("Segoe UI", 15, "bold"))
        restart.pack(side="left", padx=(0, 6))
        cancel = RoundedButton(actions, "×  Отмена", lambda j=job: self.cancel(j), 100, 30, "#493044", "#65405D", MOCHA["pink"], font=("Segoe UI", 9, "bold"))
        cancel.pack(side="left")
        state = RoundedTag(card, "В ОЧЕРЕДИ", width=112, height=24)
        state.pack(anchor="w", pady=(11, 6))
        progress = RoundedProgress(card, height=10)
        progress.pack(fill="x")
        info_line = tk.Frame(card, bg=MOCHA["surface0"])
        info_line.pack(fill="x", pady=(7, 0))
        info = tk.Label(info_line, text="0.0%   --:--:-- / --:--:--", bg=MOCHA["surface0"], fg=MOCHA["subtext0"], font=("Segoe UI", 9))
        info.pack(side="left")
        speed = tk.Label(info_line, text="", bg=MOCHA["surface0"], fg=MOCHA["teal"], font=("Segoe UI", 9, "bold"))
        speed.pack(side="right")
        self.rows.append({"job": job, "state": state, "progress": progress, "info": info, "speed": speed, "cancel": cancel, "restart": restart})

    def begin_drag(self, event):
        self.drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def move_window(self, event):
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        self.root.geometry(f"+{x}+{y}")

    def on_list_configure(self, _event=None):
        self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all"))

    def on_mousewheel(self, event):
        if self.list_canvas.winfo_exists():
            self.list_canvas.yview_scroll(int(-event.delta / 120), "units")

    def start_jobs(self) -> None:
        active = sum(job.status in ("running", "cancelling") for job in self.jobs)
        for job in self.jobs:
            if active >= MAX_PARALLEL:
                break
            if job.status != "queued":
                continue
            if not job.path.is_file():
                job.status = "failed"
                job.messages.append("Файл не найден")
                continue
            job.duration = duration_seconds(job.path)
            if not job.duration or job.duration <= 0:
                job.status = "failed"
                job.messages.append("Не удалось получить длительность через ffprobe")
                continue
            if not BASH_EXE.is_file() or not WORKER.is_file():
                job.status = "failed"
                job.messages.append("Не найден Git Bash или hardsub_video.sh")
                continue
            watermark = "y" if job.watermark else "n"
            try:
                job.process = subprocess.Popen(
                    [str(BASH_EXE), str(WORKER), str(job.path), watermark],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                )
            except OSError as exc:
                job.status = "failed"
                job.messages.append(str(exc))
                continue
            job.status = "running"
            active += 1
            threading.Thread(target=self.read_worker, args=(job,), daemon=True).start()

    def read_worker(self, job: Job) -> None:
        assert job.process is not None and job.process.stdout is not None
        try:
            for line in job.process.stdout:
                match = PROGRESS_RE.search(line)
                if match:
                    h, m, s = (int(piece) for piece in match.group(1).split(":"))
                    self.events.put(("progress", job, h * 3600 + m * 60 + s, match.group(2)))
                elif line.strip():
                    self.events.put(("log", job, line.strip()))
        except (OSError, ValueError) as exc:
            self.events.put(("log", job, str(exc)))
        code = job.process.wait()
        self.events.put(("exit", job, code))

    def cancel(self, job: Job) -> None:
        if job.status == "queued":
            job.status = "cancelled"
            return
        if job.status != "running" or job.process is None:
            return
        job.status = "cancelling"
        threading.Thread(target=kill_process_tree, args=(job.process,), daemon=True).start()

    def restart(self, job: Job) -> None:
        if job.status not in ("done", "failed", "cancelled"):
            return
        job.status = "queued"
        job.duration = None
        job.current = 0.0
        job.speed = ""
        job.process = None
        job.messages.clear()
        self.list_canvas.yview_moveto(0.0)

    def cancel_all(self) -> None:
        for job in self.jobs:
            self.cancel(job)

    def on_close(self) -> None:
        if self.closing:
            return
        self.closing = True
        self.cancel_all()
        self.wait_for_close()

    def wait_for_close(self) -> None:
        if any(job.status in ("running", "cancelling") for job in self.jobs):
            self.root.after(150, self.wait_for_close)
        else:
            self.root.destroy()

    def tick(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind, job, *values = event
            if kind == "progress":
                job.current, job.speed = values
            elif kind == "log":
                job.messages.append(values[0])
                del job.messages[:-8]
            elif kind == "exit":
                code = values[0]
                if job.status == "cancelling":
                    job.status = "cancelled"
                    try:
                        job.output.unlink(missing_ok=True)
                    except OSError:
                        pass
                elif code == 0:
                    job.status = "done"
                    job.current = job.duration or job.current
                    job.speed = ""
                else:
                    job.status = "failed"
                    job.messages.append(f"Процесс завершился с кодом {code}")

        if not self.closing:
            self.start_jobs()
        active = [job for job in self.jobs if job.status == "running"]
        speeds = [float(job.speed[:-1]) for job in active if re.fullmatch(r"[0-9.]+x", job.speed)]
        avg = f"{sum(speeds) / len(speeds):.2f}x" if speeds else "—"
        self.summary.set(f"{len(active)} / {MAX_PARALLEL}   ·   средняя скорость {avg}")

        for row in self.rows:
            job = row["job"]
            state_text, state_bg, state_fg = self.STATE_STYLE.get(job.status, (job.status, MOCHA["surface1"], MOCHA["text"]))
            row["state"].set(state_text, state_bg, state_fg)
            if job.status == "done":
                percent = 100.0
                current = job.duration or 0
            elif job.duration:
                current = min(job.current, job.duration)
                percent = max(0.0, min(100.0, current / job.duration * 100))
            else:
                current = 0.0
                percent = 0.0
            row["progress"].set(percent)
            info_text = f"{percent:5.1f}%   {self.clock(current)} / {self.clock(job.duration)}"
            if job.status == "failed" and job.messages:
                info_text = job.messages[-1][:90]
            row["info"].configure(text=info_text, fg=MOCHA["red"] if job.status == "failed" else MOCHA["subtext0"])
            row["speed"].configure(text=job.speed if job.status == "running" else "")
            row["cancel"].set_enabled(job.status in ("queued", "running"))
            row["restart"].set_enabled(job.status in ("done", "failed", "cancelled"))

        if all(job.status in ("done", "failed", "cancelled") for job in self.jobs):
            failures = sum(job.status == "failed" for job in self.jobs)
            self.summary.set(f"Очередь завершена   ·   ошибок {failures}   ·   средняя скорость {avg}")
        self.root.after(150, self.tick)

    @staticmethod
    def clock(seconds: float | None) -> str:
        if seconds is None:
            return "--:--:--"
        value = max(0, int(seconds))
        return f"{value // 3600:02d}:{(value % 3600) // 60:02d}:{value % 60:02d}"

    def run(self) -> None:
        self.root.mainloop()

def main() -> int:
    watermark, paths = parse_args(sys.argv[1:])
    if not paths:
        return 2
    jobs = [Job(path=path, watermark=watermark) for path in paths]
    try:
        HardsubApp(jobs).run()
    except tk.TclError as exc:
        print(f"Не удалось открыть окно прогресса: {exc}", file=sys.stderr)
        return 1
    return 1 if any(job.status == "failed" for job in jobs) else 0


if __name__ == "__main__":
    raise SystemExit(main())
