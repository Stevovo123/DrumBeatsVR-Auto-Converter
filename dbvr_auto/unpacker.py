"""Input discovery and unpacking for Chorus Encore (.zip), song folders, and Rhythmverse (.rb3con)."""

from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

_SUBPROCESS_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

STFS_MAGICS = (b"CON ", b"LIVE", b"PIRS")
CHART_FILENAMES = ("notes.mid", "notes.chart")


@dataclass
class DiscoveredSong:
    """A ready-to-convert unpacked song directory."""

    source_label: str  # Original incoming filename or relative path for logging
    song_dir: Path     # Directory containing notes.mid / notes.chart, song.ini, audio
    fallback_name: str # Clean base name for fallback Artist - Title parsing


class UnpackSkippedError(Exception):
    """Raised when an incoming item cannot be unpacked and should be logged as skipped."""


def is_stfs_con_file(path: Path) -> bool:
    """Return True if file has .rb3con extension or Xbox 360 STFS magic bytes."""
    if not path.is_file():
        return False
    if path.suffix.lower() in (".rb3con", ".con"):
        return True
    if path.suffix == "":
        try:
            with path.open("rb") as f:
                return f.read(4) in STFS_MAGICS
        except OSError:
            return False
    return False


def find_onyx_cli(
    explicit_path: str | Path | None = None,
    apps_dir: Path | None = None,
) -> Path | None:
    """Find Onyx command-line binary if installed on PATH or in local Apps directory."""
    if explicit_path:
        p = Path(explicit_path)
        return p if p.is_file() else None

    for candidate in ("onyx", "onyx-cli", "onyx.exe"):
        found = shutil.which(candidate)
        if found:
            return Path(found)

    search_roots = []
    if apps_dir and apps_dir.is_dir():
        search_roots.append(apps_dir)

    for root in search_roots:
        for exe in root.rglob("onyx*.exe"):
            # Skip GUI launcher if a dedicated CLI binary exists alongside it,
            # though Onyx CLI is normally named onyx.exe.
            if "gui" not in exe.name.lower():
                return exe
    return None


def find_song_dirs(root: Path) -> list[Path]:
    """Find all directories under `root` that contain `notes.mid` or `notes.chart`."""
    song_dirs: list[Path] = []
    seen: set[Path] = set()
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name.lower() in CHART_FILENAMES:
            parent = p.parent.resolve()
            if parent not in seen:
                seen.add(parent)
                song_dirs.append(parent)
    return song_dirs


def _extract_zip(zip_path: Path, dest_dir: Path) -> list[DiscoveredSong]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            # Guard against zip-slip path traversal
            dest_resolved = dest_dir.resolve()
            for info in zf.infolist():
                target = (dest_resolved / info.filename).resolve()
                if dest_resolved not in target.parents and target != dest_resolved:
                    raise UnpackSkippedError(f"Unsafe path in zip archive: {info.filename}")
            zf.extractall(dest_resolved)
    except zipfile.BadZipFile as exc:
        raise UnpackSkippedError(f"Corrupt or invalid zip file: {exc}") from exc

    song_dirs = find_song_dirs(dest_dir)
    if not song_dirs:
        raise UnpackSkippedError("Zip archive contains no notes.mid or notes.chart")

    results: list[DiscoveredSong] = []
    for sdir in song_dirs:
        if len(song_dirs) == 1:
            label = zip_path.name
            fallback = sdir.name if sdir != dest_dir.resolve() else zip_path.stem
        else:
            rel = sdir.relative_to(dest_dir.resolve())
            label = f"{zip_path.name} -> {rel}"
            fallback = sdir.name
        results.append(DiscoveredSong(source_label=label, song_dir=sdir, fallback_name=fallback))
    return results


def _unpack_rb3con_with_onyx(
    con_path: Path,
    dest_dir: Path,
    onyx_exe: Path | None,
) -> list[DiscoveredSong]:
    """Use Onyx CLI (`onyx import` -> `onyx build --target ps`) to unpack `.rb3con`."""
    if onyx_exe is None:
        raise UnpackSkippedError(
            "Onyx CLI not found (required for .rb3con files). Download `onyx-command-line` "
            "from https://github.com/mtolly/onyx/releases, place onyx.exe on PATH or in "
            "Apps\\Onyx\\onyx.exe, or pass --onyx-path."
        )

    import_dir = dest_dir / "onyx_import"
    ps_out_zip = dest_dir / "onyx_ps.zip"
    ps_extract_dir = dest_dir / "onyx_ps_unpacked"
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Import .rb3con into Onyx project format (song.yml + decoded stems + notes.mid)
    proc_imp = subprocess.run(
        [str(onyx_exe), "import", str(con_path), "--to", str(import_dir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_SUBPROCESS_FLAGS,
        check=False,
    )
    if proc_imp.returncode != 0:
        err = (proc_imp.stderr or proc_imp.stdout).strip().splitlines()
        tail = err[-1] if err else f"exit code {proc_imp.returncode}"
        raise UnpackSkippedError(f"Onyx import failed for {con_path.name}: {tail}")

    yaml_files = sorted(import_dir.rglob("song.yml"))
    if not yaml_files:
        # Check if import already produced Clone Hero files directly
        direct = find_song_dirs(import_dir)
        if direct:
            return [
                DiscoveredSong(
                    source_label=con_path.name,
                    song_dir=d,
                    fallback_name=con_path.stem,
                )
                for d in direct
            ]
        raise UnpackSkippedError(f"Onyx import did not produce song.yml for {con_path.name}")

    # Step 2: Build Clone Hero / Phase Shift package (song.ini, notes.mid, separated .ogg stems, album art)
    proc_bld = subprocess.run(
        [str(onyx_exe), "build", str(yaml_files[0]), "--target", "ps", "--to", str(ps_out_zip)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_SUBPROCESS_FLAGS,
        check=False,
    )
    if proc_bld.returncode != 0:
        err = (proc_bld.stderr or proc_bld.stdout).strip().splitlines()
        tail = err[-1] if err else f"exit code {proc_bld.returncode}"
        raise UnpackSkippedError(f"Onyx build --target ps failed for {con_path.name}: {tail}")

    if ps_out_zip.is_file() and zipfile.is_zipfile(ps_out_zip):
        songs = _extract_zip(ps_out_zip, ps_extract_dir)
        for s in songs:
            s.source_label = con_path.name if len(songs) == 1 else f"{con_path.name} -> {s.song_dir.name}"
        return songs

    # Onyx may output a folder directly for CH/PS targets
    if ps_out_zip.is_dir():
        song_dirs = find_song_dirs(ps_out_zip)
        if song_dirs:
            return [
                DiscoveredSong(
                    source_label=con_path.name if len(song_dirs) == 1 else f"{con_path.name} -> {d.name}",
                    song_dir=d,
                    fallback_name=con_path.stem,
                )
                for d in song_dirs
            ]

    raise UnpackSkippedError(f"Onyx build completed but no chart output was found for {con_path.name}")


def unpack_incoming_item(
    item: Path,
    work_root: Path,
    *,
    onyx_exe: Path | None = None,
) -> list[DiscoveredSong]:
    """Unpack one top-level item from `./incoming` (.zip, directory, or .rb3con)."""
    if item.is_dir():
        song_dirs = find_song_dirs(item)
        if not song_dirs:
            raise UnpackSkippedError("Folder contains no notes.mid or notes.chart")
        return [
            DiscoveredSong(
                source_label=item.name if len(song_dirs) == 1 else f"{item.name}/{d.name}",
                song_dir=d,
                fallback_name=d.name,
            )
            for d in song_dirs
        ]

    if item.is_file():
        if item.suffix.lower() == ".zip":
            return _extract_zip(item, work_root / f"zip_{item.stem}")
        if is_stfs_con_file(item):
            return _unpack_rb3con_with_onyx(item, work_root / f"con_{item.stem}", onyx_exe)

    raise UnpackSkippedError(f"Unsupported file type: {item.name}")
