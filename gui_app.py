#!/usr/bin/env python3
"""Launch the DrumBeats VR Auto Converter desktop GUI.

Includes a friendly first-run dependency check when running from Python source
so non-technical Windows users never see a silent crash if packages are missing.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REQUIRED_MODULES = (
    ("mido", "mido"),
    ("PIL", "Pillow"),
    ("imageio_ffmpeg", "imageio-ffmpeg"),
    ("PySide6", "PySide6-Essentials"),
)


def _ensure_dependencies() -> bool:
    if getattr(sys, "frozen", False):
        return True
    missing = [pkg for mod, pkg in REQUIRED_MODULES if importlib.util.find_spec(mod) is None]
    if not missing:
        return True

    # Lazy-import tkinter only when running unfrozen from source with missing packages
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        pkg_list = ", ".join(missing)
        proceed = messagebox.askyesno(
            "First-Time Setup Required",
            "DrumBeats VR Auto Converter needs a few free Python packages before starting:\n\n"
            f"  {pkg_list}\n\n"
            "Would you like to install them automatically now? (Takes ~20 seconds)\n\n"
            "You can also run Setup.bat anytime.",
        )
        if not proceed:
            return False

        req_file = Path(__file__).resolve().parent / "requirements.txt"
        cmd = (
            [sys.executable, "-m", "pip", "install", "-r", str(req_file)]
            if req_file.is_file()
            else [sys.executable, "-m", "pip", "install", *missing]
        )
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout).strip()[-600:]
            messagebox.showerror(
                "Installation Failed",
                "Could not install dependencies automatically.\n"
                "Try running Setup.bat to see the full output.\n\n"
                f"Details:\n{err_tail}",
            )
            return False
        return True
    finally:
        root.destroy()


def main() -> int:
    if not _ensure_dependencies():
        return 1
    from dbvr_auto.gui import launch_gui

    launch_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
