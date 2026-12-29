"""Windows removable USB drive detection and sync to the PS5/PSVR2 DRUMBEATSVR folder."""

from __future__ import annotations

import ctypes
import shutil
import string
from dataclasses import dataclass
from pathlib import Path

DRIVE_REMOVABLE = 2
USB_FOLDER_DEFAULT = "DRUMBEATSVR"  # Official PS5/PSVR2 folder name from DrumBeats VR guide
USB_FOLDER_CANDIDATES = ("DRUMBEATSVR", "DrumBeatsVR")


@dataclass(frozen=True)
class RemovableDrive:
    root: Path
    label: str
    has_dbvr_folder: bool


@dataclass
class SyncResult:
    target_dir: Path
    copied: list[str]
    up_to_date: list[str]


def list_removable_drives() -> list[RemovableDrive]:
    """Return connected Windows removable drives (USB flash drives)."""
    drives: list[RemovableDrive] = []
    if not hasattr(ctypes, "windll"):
        return drives

    kernel32 = ctypes.windll.kernel32
    bitmask = kernel32.GetLogicalDrives()
    for idx, letter in enumerate(string.ascii_uppercase):
        if not (bitmask & (1 << idx)):
            continue
        root_str = f"{letter}:\\"
        dtype = kernel32.GetDriveTypeW(root_str)
        if dtype != DRIVE_REMOVABLE:
            continue
        vol_buf = ctypes.create_unicode_buffer(261)
        kernel32.GetVolumeInformationW(
            root_str, vol_buf, len(vol_buf), None, None, None, None, 0
        )
        root = Path(root_str)
        has_folder = any((root / name).is_dir() for name in USB_FOLDER_CANDIDATES)
        drives.append(
            RemovableDrive(root=root, label=vol_buf.value.strip(), has_dbvr_folder=has_folder)
        )
    return drives


def resolve_usb_target_dir(usb_drive: str | None = None) -> Path:
    """Resolve `<USB>:\\DRUMBEATSVR` (reusing existing `DrumBeatsVR` casing if present)."""
    if usb_drive:
        cleaned = usb_drive.strip().rstrip("\\/")
        if len(cleaned) == 1 and cleaned.isalpha():
            root = Path(f"{cleaned.upper()}:\\")
        elif len(cleaned) == 2 and cleaned[0].isalpha() and cleaned[1] == ":":
            root = Path(f"{cleaned.upper()}\\")
        else:
            p = Path(usb_drive)
            # If user passed a direct folder path like E:\DrumBeatsVR, respect it
            if p.name.lower() == "drumbeatsvr":
                p.mkdir(parents=True, exist_ok=True)
                return p
            root = p

        if not root.exists():
            raise FileNotFoundError(f"USB drive/path does not exist: {root}")
    else:
        found = list_removable_drives()
        if not found:
            raise RuntimeError(
                "No removable USB drive detected. Plug in a FAT32/exFAT USB drive or pass --usb-drive E:."
            )
        with_folder = [d for d in found if d.has_dbvr_folder]
        if len(with_folder) == 1:
            root = with_folder[0].root
        elif len(found) == 1:
            root = found[0].root
        else:
            choices = ", ".join(
                f"{d.root}" + (f" ({d.label})" if d.label else "") for d in found
            )
            raise RuntimeError(
                f"Multiple removable USB drives detected ({choices}). Specify one with --usb-drive (e.g. --usb-drive E:)."
            )

    for candidate in USB_FOLDER_CANDIDATES:
        target = root / candidate
        if target.is_dir():
            return target

    target = root / USB_FOLDER_DEFAULT
    target.mkdir(parents=True, exist_ok=True)
    return target


def discover_output_dbvr_files(output_dir: Path) -> list[Path]:
    """Find `.dbvr` files directly in `output_dir` or one level down in per-song folders.

    If the same `.dbvr` filename exists both flat and in a subfolder, keeps the most
    recently modified copy so USB sync never duplicates or overwrites with stale data.
    """
    if not output_dir.is_dir():
        return []

    candidates: list[Path] = []
    for entry in sorted(output_dir.iterdir()):
        if entry.is_file() and entry.suffix.lower() == ".dbvr":
            candidates.append(entry)
        elif entry.is_dir() and not entry.name.startswith("."):
            for sub in sorted(entry.iterdir()):
                if sub.is_file() and sub.suffix.lower() == ".dbvr":
                    candidates.append(sub)

    by_name: dict[str, Path] = {}
    for path in candidates:
        key = path.name.lower()
        prev = by_name.get(key)
        if prev is None:
            by_name[key] = path
        else:
            try:
                if path.stat().st_mtime >= prev.stat().st_mtime:
                    by_name[key] = path
            except OSError:
                pass

    return sorted(by_name.values(), key=lambda p: (p.parent.name.lower(), p.name.lower()))


def sync_to_usb(
    ready_dir: Path,
    *,
    usb_drive: str | None = None,
    force: bool = False,
) -> SyncResult:
    """Copy all `.dbvr` files from `ready_dir` (flat or per-song folders) into `<USB>\\DRUMBEATSVR`."""
    target_dir = resolve_usb_target_dir(usb_drive)
    copied: list[str] = []
    up_to_date: list[str] = []

    for src in discover_output_dbvr_files(ready_dir):
        dst = target_dir / src.name
        if (
            not force
            and dst.exists()
            and dst.stat().st_size == src.stat().st_size
            and int(dst.stat().st_mtime) == int(src.stat().st_mtime)
        ):
            up_to_date.append(src.name)
            continue
        shutil.copy2(src, dst)
        copied.append(src.name)

    return SyncResult(target_dir=target_dir, copied=copied, up_to_date=up_to_date)
