# Hardsub Studio

A Windows desktop app for burning ASS subtitles into videos with FFmpeg. It is a standalone project and does not require ManipulatorUploader, Telegram credentials, or a server.

## Features

- Render queue with configurable parallel processing and progress per video.
- Sidecar `.ass` files or embedded Russian subtitles.
- Russian and English interface, dark theme, adjustable interface scale.
- Editable FFmpeg options and an advanced command editor.
- Optional Telegram banner and Windows context-menu integration.
- Local rebuild/update utility.

## Requirements

- Windows and Python 3.11 with Tkinter (tested configuration).
- `ffmpeg` and `ffprobe` available on `PATH`; FFmpeg must support the ASS filter/libass.
- The default encoder is AMD AMF (`h264_amf`). Change the encoder options in Settings for other hardware.

The main app uses Python's standard library. PyInstaller is needed only to build executables. Git Bash is only required by the older `hardsub_batch.py` interface, not the main Studio app.

## Run from source

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe hardsub_studio.py
```

Add video files or a folder, review subtitle availability, choose the render settings, and press Start. Settings are saved outside the repository in `%APPDATA%\HardsubStudio\settings.json`.

## Build Windows executables

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

This produces `HardsubStudio.exe` and `HardsubStudio-Updater.exe` in the project folder. Build outputs and virtual environments are not committed to Git.

The updater rebuilds the app from the local source files; it does **not** download updates from GitHub. Update the source with Git first, then run the updater. Keep the source, `.spec` files, icon, and `venv` beside the updater.

## Files

| File | Purpose |
| --- | --- |
| `hardsub_studio.py` | Main desktop application |
| `hardsub_updater.py` | Local build/update utility |
| `HardsubStudio.spec`, `HardsubStudioUpdater.spec` | PyInstaller build definitions |
| `HardsubStudio.ico` | Application icon |
| `build.ps1`, `requirements-build.txt` | Build setup |
| `hardsub_batch.py`, `hardsub_video.sh` | Older batch interface and its independent FFmpeg script |

To register the current application location in Windows, enable context-menu integration in Settings. If you move the application, toggle that option again to update the paths.
