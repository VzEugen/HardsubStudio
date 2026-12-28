from __future__ import annotations

import csv
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk


APP_NAME = "Hardsub Studio Update"
APP_EXE = "HardsubStudio.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def app_folder() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def hardsub_is_running() -> bool:
    result = subprocess.run(
        ["tasklist.exe", "/FI", f"IMAGENAME eq {APP_EXE}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="mbcs",
        errors="replace",
        creationflags=NO_WINDOW,
        timeout=15,
        check=True,
    )
    rows = csv.reader(result.stdout.splitlines())
    return any(row and row[0].strip().casefold() == APP_EXE.casefold() for row in rows)


class Updater:
    def __init__(self) -> None:
        self.folder = app_folder()
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        icon_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "HardsubStudio.ico"
        try:
            self.root.iconbitmap(default=str(icon_path))
        except tk.TclError:
            pass
        self.root.geometry("510x195")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)

        frame = ttk.Frame(self.root, padding=(22, 18))
        frame.pack(fill="both", expand=True)
        self.status = ttk.Label(frame, text="Preparing update…", font=("Segoe UI", 10))
        self.status.pack(anchor="w", pady=(2, 14))
        self.progress = ttk.Progressbar(frame, maximum=100, mode="determinate", value=0)
        self.progress.pack(fill="x", pady=(0, 18))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="right")

        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.cancel_requested = threading.Event()
        self.build_process: subprocess.Popen[str] | None = None
        self.worker = threading.Thread(target=self.run_update, daemon=True)
        self.worker.start()
        self.root.after(100, self.process_events)

    def post(self, kind: str, value: object) -> None:
        self.events.put((kind, value))

    def set_status(self, message: str) -> None:
        self.status.configure(text=message)

    def set_progress(self, value: int) -> None:
        self.progress.configure(value=max(0, min(100, value)))

    def ask_retry_cancel(self, prompt: str) -> bool | None:
        answered = threading.Event()
        response: dict[str, bool] = {}
        self.post("ask_retry", (prompt, answered, response))
        while not answered.wait(0.1):
            if self.cancel_requested.is_set():
                return None
        return response.get("retry", False)

    def process_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.set_status(str(value))
                elif kind == "progress":
                    self.set_progress(int(value))
                elif kind == "error":
                    messagebox.showerror(APP_NAME, str(value), parent=self.root)
                    self.root.destroy()
                    return
                elif kind == "ask_retry":
                    prompt, answered, response = value
                    response["retry"] = messagebox.askretrycancel(APP_NAME, prompt, parent=self.root)
                    answered.set()
                elif kind == "cancelled":
                    self.set_status("Update cancelled.")
                    self.cancel_button.configure(text="Close", command=self.root.destroy)
                    return
                elif kind == "complete":
                    self.set_progress(100)
                    self.set_status("Hardsub Studio was updated successfully.")
                    self.cancel_button.configure(text="Close", command=self.root.destroy)
                    return
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(100, self.process_events)

    def wait_for_app_to_close(self) -> bool:
        while not self.cancel_requested.is_set():
            try:
                running = hardsub_is_running()
            except (OSError, subprocess.SubprocessError) as exc:
                self.post("error", f"Could not check whether Hardsub Studio is running.\n\n{exc}")
                return False
            if not running:
                return True
            retry = self.ask_retry_cancel(
                "Please close Hardsub Studio before updating.\n\n"
                "Choose Retry after closing it, or Cancel to stop the update.",
            )
            if retry is None:
                return False
            if not retry:
                self.post("cancelled", None)
                return False
        return False

    @staticmethod
    def progress_for_output(line: str) -> int | None:
        lower = line.casefold()
        if "analyzing " in lower:
            return 18
        if "creating base_library.zip" in lower:
            return 30
        if "checking pyz" in lower:
            return 44
        if "checking pkg" in lower or "building pkg" in lower:
            return 58
        if "building exe" in lower:
            return 84
        if "build complete!" in lower:
            return 94
        return None

    def build_app(self, temp_root: Path) -> Path | None:
        python = self.folder / "venv" / "Scripts" / "python.exe"
        spec = self.folder / "HardsubStudio.spec"
        if not python.is_file() or not spec.is_file() or not (self.folder / "hardsub_studio.py").is_file():
            self.post("error", "The updater needs venv\\Scripts\\python.exe, HardsubStudio.spec, and hardsub_studio.py in this folder.")
            return None

        dist = temp_root / "dist"
        work = temp_root / "build"
        command = [
            str(python), "-m", "PyInstaller", "--noconfirm",
            "--distpath", str(dist), "--workpath", str(work), str(spec),
        ]
        self.post("status", "Building Hardsub Studio…")
        try:
            self.build_process = subprocess.Popen(
                command,
                cwd=self.folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=NO_WINDOW,
            )
            assert self.build_process.stdout is not None
            for line in self.build_process.stdout:
                if self.cancel_requested.is_set():
                    self.build_process.terminate()
                    self.build_process.wait()
                    return None
                progress = self.progress_for_output(line)
                if progress is not None:
                    self.post("progress", progress)
            code = self.build_process.wait()
        except (OSError, subprocess.SubprocessError) as exc:
            self.post("error", f"Could not build Hardsub Studio.\n\n{exc}")
            return None
        finally:
            self.build_process = None

        built_exe = dist / APP_EXE
        if code != 0 or not built_exe.is_file():
            self.post("error", "The build failed. Check that the project files and Python environment are available.")
            return None
        return built_exe

    def install(self, built_exe: Path) -> bool:
        target = self.folder / APP_EXE
        staged = self.folder / f".{APP_EXE}.update"
        self.post("status", "Installing the update…")
        self.post("progress", 96)
        try:
            shutil.copy2(built_exe, staged)
        except OSError as exc:
            self.post("error", f"Could not stage the new application.\n\n{exc}")
            return False

        while not self.cancel_requested.is_set():
            if not self.wait_for_app_to_close():
                try:
                    staged.unlink(missing_ok=True)
                except OSError:
                    pass
                return False
            try:
                os.replace(staged, target)
                return True
            except OSError:
                retry = self.ask_retry_cancel(
                    "The application file is in use. Close Hardsub Studio and choose Retry, or Cancel the update.",
                )
                if retry is None:
                    return False
                if not retry:
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self.post("cancelled", None)
                    return False
        return False

    def run_update(self) -> None:
        if not self.wait_for_app_to_close():
            return
        if self.cancel_requested.is_set():
            return
        self.post("status", "Preparing the installer…")
        self.post("progress", 5)
        try:
            with tempfile.TemporaryDirectory(prefix="HardsubStudio-update-") as temp:
                built_exe = self.build_app(Path(temp))
                if built_exe is None or self.cancel_requested.is_set():
                    return
                if self.install(built_exe):
                    self.post("complete", None)
        except OSError as exc:
            self.post("error", f"The update could not be completed.\n\n{exc}")

    def cancel(self) -> None:
        if self.cancel_button.cget("text") == "Close":
            self.root.destroy()
            return
        self.cancel_requested.set()
        process = self.build_process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    Updater().run()
