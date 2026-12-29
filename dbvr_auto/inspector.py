"""Fast read-only metadata inspector for incoming songs (.zip/folders/.rb3con) and `.dbvr` files."""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import mido

from dbvr_auto.artwork import PREFERRED_ART_NAMES, find_album_art
from dbvr_auto.audio import AUDIO_EXTENSIONS, classify_stems
from dbvr_auto.chart_parser import parse_chart_file
from dbvr_auto.dbvr_format import (
    DIFFICULTY_ORDER,
    ENV_TO_GAME_ENV,
    INDEX_TO_DIFFICULTY,
    DBVRPackage,
)
from dbvr_auto.metadata import parse_song_ini
from dbvr_auto.midi_parser import parse_midi_file
from dbvr_auto.unpacker import CHART_FILENAMES, is_stfs_con_file

GAME_ENV_TO_FRIENDLY: dict[str, str] = {
    "RecordingStudio01": "Studio",
    "RecordingStudio": "Studio",
    "Hell": "Hell",
    "Ocean": "Ocean",
    "LVL_Arctic_artonly": "Arctic",
    "Moon": "Moon",
    "Synthwave01": "Synthwave",
    "HauntedAsylum": "Haunted Asylum",
    "Highschool": "Highschool",
}

_DRUM_STEM_RE = re.compile(r"^(?:drums?(?:[_-]?\d+)?|kick|snare|cymbals?)$", re.IGNORECASE)
_PREVIEW_STEM_RE = re.compile(r"^preview$", re.IGNORECASE)
_CROWD_STEM_RE = re.compile(r"^crowd$", re.IGNORECASE)


@dataclass
class FileMetadataSummary:
    """Unified metadata view shown in the GUI Inspector for incoming or `.dbvr` items."""

    path: Path
    kind: str  # "dbvr" | "zip" | "folder" | "rb3con" | "unknown"
    size_bytes: int
    title: str = "Unknown Song"
    artist: str = "Unknown Artist"
    album: str = ""
    genre: str = ""
    charter: str = ""
    year: str = ""
    song_id: str = ""
    environment: str = ""
    source_format: str = ""
    has_drumless: bool = False
    has_difficulties: bool = False
    single_difficulty: str = ""
    difficulty_note_counts: dict[str, int] = field(default_factory=dict)
    audio_info: str = ""
    embedded_files: list[str] = field(default_factory=list)
    cover_bytes: bytes | None = None
    warning: str = ""


def _count_dbvr_midi_notes(midi_bytes: bytes) -> int:
    """Count playable drum hits (excluding golden-note star power marker 35) in a DBVR MIDI."""
    try:
        mid = mido.MidiFile(file=io.BytesIO(midi_bytes), clip=True)
    except Exception:
        return 0
    count = 0
    for track in mid.tracks:
        for msg in track:
            if msg.type == "note_on" and msg.velocity > 0 and msg.note != 35:
                count += 1
    return count


def inspect_dbvr_file(dbvr_path: Path) -> FileMetadataSummary:
    """Inspect a packed `.dbvr` file and extract metadata, note counts, and cover art."""
    size = dbvr_path.stat().st_size if dbvr_path.is_file() else 0
    try:
        pkg = DBVRPackage.read(dbvr_path)
    except Exception as exc:
        return FileMetadataSummary(
            path=dbvr_path,
            kind="dbvr",
            size_bytes=size,
            title=dbvr_path.stem,
            warning=f"Failed to parse .dbvr: {exc}",
        )

    m = pkg.metadata
    emap = pkg.entry_map()
    friendly_env = GAME_ENV_TO_FRIENDLY.get(m.environment, m.environment)

    diff_counts: dict[str, int] = {}
    single_diff = ""
    if m.has_difficulties:
        slot_files = {
            "easy": m.notes_easy_filename,
            "medium": m.notes_medium_filename,
            "hard": m.notes_hard_filename,
            "expert": m.notes_expert_filename,
        }
        for diff, fname in slot_files.items():
            if fname in emap:
                diff_counts[diff] = _count_dbvr_midi_notes(emap[fname])
    else:
        single_diff = INDEX_TO_DIFFICULTY.get(m.difficulty, "expert")
        if m.notes_filename in emap:
            diff_counts[single_diff] = _count_dbvr_midi_notes(emap[m.notes_filename])

    audio_parts = [f"Song: {m.song_filename}"]
    if m.has_drumless and m.drums_filename:
        audio_parts.append(f"Drums: {m.drums_filename}")
    if m.preview_filename:
        audio_parts.append(f"Preview: {m.preview_filename}")

    embedded_desc = [
        f"{name} ({len(data) / 1024:.1f} KB)" for name, data in pkg.entries
    ]

    cover_bytes = emap.get(m.album_cover_filename)

    return FileMetadataSummary(
        path=dbvr_path,
        kind="dbvr",
        size_bytes=size,
        title=m.title,
        artist=m.artist,
        genre=m.genre,
        charter=m.charter,
        song_id=m.song_id,
        environment=friendly_env,
        source_format="DBVR v1",
        has_drumless=m.has_drumless,
        has_difficulties=m.has_difficulties,
        single_difficulty=single_diff,
        difficulty_note_counts=diff_counts,
        audio_info=" | ".join(audio_parts),
        embedded_files=embedded_desc,
        cover_bytes=cover_bytes,
    )


def _dir_size_bytes(directory: Path) -> int:
    total = 0
    for p in directory.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _inspect_song_folder_core(song_dir: Path, root_path: Path, kind: str, size: int) -> FileMetadataSummary:
    files_by_lower = {p.name.lower(): p for p in song_dir.iterdir() if p.is_file()}
    ini_path = files_by_lower.get("song.ini")
    mid_path = files_by_lower.get("notes.mid")
    chart_path = files_by_lower.get("notes.chart")

    meta = parse_song_ini(ini_path, fallback_folder_name=song_dir.name)
    parsed = None
    warning = ""

    if mid_path is not None:
        try:
            pm = parse_midi_file(mid_path, force_five_lane=meta.five_lane_drums, ini_delay_ms=meta.delay_ms)
            if pm.difficulties:
                parsed = pm
        except Exception as exc:
            warning = f"MIDI parse warning: {exc}"

    if parsed is None and chart_path is not None:
        try:
            pc = parse_chart_file(chart_path, force_five_lane=meta.five_lane_drums, ini_delay_ms=meta.delay_ms)
            if pc.chart_meta:
                meta = parse_song_ini(ini_path, fallback_folder_name=song_dir.name, chart_meta=pc.chart_meta)
            if pc.difficulties:
                parsed = pc
        except Exception as exc:
            warning = f"Chart parse warning: {exc}"

    diff_counts: dict[str, int] = {}
    if parsed is not None:
        for d in DIFFICULTY_ORDER:
            if d in parsed.difficulties and parsed.difficulties[d]:
                diff_counts[d] = len(parsed.difficulties[d])
    elif not warning:
        warning = "No drum tracks found (guitar/bass only)" if (mid_path or chart_path) else "No notes.mid or notes.chart found"

    plan = classify_stems(song_dir)
    if plan.has_isolated_drums:
        audio_info = f"Isolated drums ({len(plan.drum_stems)} drum + {len(plan.backing_stems)} backing stems)"
    elif plan.all_music_stems:
        names = ", ".join(p.name for p in plan.all_music_stems[:4])
        if len(plan.all_music_stems) > 4:
            names += f" (+{len(plan.all_music_stems) - 4} more)"
        audio_info = f"Full mix ({names})"
    else:
        audio_info = "No audio files found"
        if not warning:
            warning = "No audio files found"

    art_path = find_album_art(song_dir)
    cover_bytes = art_path.read_bytes() if (art_path and art_path.is_file()) else None
    embedded = sorted(p.name for p in song_dir.iterdir() if p.is_file())

    return FileMetadataSummary(
        path=root_path,
        kind=kind,
        size_bytes=size,
        title=meta.title,
        artist=meta.artist,
        album=meta.album,
        genre=meta.genre,
        charter=meta.charter,
        year=meta.year,
        source_format=(parsed.source_format if parsed else ("notes.mid" if mid_path else ("notes.chart" if chart_path else "unknown"))),
        has_drumless=plan.has_isolated_drums,
        has_difficulties=len(diff_counts) > 1,
        single_difficulty=(next(iter(diff_counts)) if len(diff_counts) == 1 else ""),
        difficulty_note_counts=diff_counts,
        audio_info=audio_info,
        embedded_files=embedded,
        cover_bytes=cover_bytes,
        warning=warning,
    )


def inspect_incoming_item(item: Path) -> FileMetadataSummary:
    """Inspect a single top-level item in `incoming/` (.zip, folder, or .rb3con) quickly."""
    if item.is_dir():
        size = _dir_size_bytes(item)
        chart_files = [
            p for p in sorted(item.rglob("*")) if p.is_file() and p.name.lower() in CHART_FILENAMES
        ]
        if not chart_files:
            return FileMetadataSummary(
                path=item,
                kind="folder",
                size_bytes=size,
                title=item.name,
                warning="Folder contains no notes.mid or notes.chart",
            )
        summary = _inspect_song_folder_core(chart_files[0].parent, item, "folder", size)
        distinct_dirs = {c.parent.resolve() for c in chart_files}
        if len(distinct_dirs) > 1:
            summary.audio_info += f" | Pack of {len(distinct_dirs)} songs"
        return summary

    if not item.is_file():
        return FileMetadataSummary(path=item, kind="unknown", size_bytes=0, title=item.name, warning="Missing item")

    size = item.stat().st_size

    if item.suffix.lower() == ".dbvr":
        return inspect_dbvr_file(item)

    if is_stfs_con_file(item):
        return FileMetadataSummary(
            path=item,
            kind="rb3con",
            size_bytes=size,
            title=item.stem,
            artist="(Unpacked via Onyx CLI on convert)",
            source_format="Rock Band 3 CON (.rb3con)",
            audio_info="Stems extracted by Onyx CLI during conversion",
        )

    if item.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(item, "r") as zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                chart_entries = [
                    i for i in infos if Path(i.filename).name.lower() in CHART_FILENAMES
                ]
                if not chart_entries:
                    return FileMetadataSummary(
                        path=item,
                        kind="zip",
                        size_bytes=size,
                        title=item.stem,
                        warning="Zip archive contains no notes.mid or notes.chart",
                    )

                # Group entries in the first song's parent folder inside the zip
                first_dir = str(Path(chart_entries[0].filename).parent)
                same_dir_entries = [
                    i for i in infos if str(Path(i.filename).parent) == first_dir
                ]
                distinct_dirs = {str(Path(c.filename).parent) for c in chart_entries}

                # Extract ONLY tiny metadata/chart/cover files (skip multi-MB audio!) into temp dir
                with tempfile.TemporaryDirectory(prefix="dbvr_insp_") as tmp_s:
                    tmp_dir = Path(tmp_s)
                    audio_names: list[str] = []
                    drum_stems: list[str] = []
                    backing_stems: list[str] = []
                    art_entry: zipfile.ZipInfo | None = None
                    art_rank = 999

                    for info in same_dir_entries:
                        bname = Path(info.filename).name
                        bl = bname.lower()
                        ext = Path(bname).suffix.lower()
                        if bl in ("song.ini", "notes.mid", "notes.chart"):
                            (tmp_dir / bname).write_bytes(zf.read(info))
                        elif bl in PREFERRED_ART_NAMES:
                            r = PREFERRED_ART_NAMES.index(bl)
                            if r < art_rank:
                                art_rank = r
                                art_entry = info
                        elif ext in AUDIO_EXTENSIONS:
                            audio_names.append(bname)
                            stem = Path(bname).stem.lower()
                            if _PREVIEW_STEM_RE.match(stem) or _CROWD_STEM_RE.match(stem):
                                continue
                            if _DRUM_STEM_RE.match(stem):
                                drum_stems.append(bname)
                            else:
                                backing_stems.append(bname)

                    if art_entry is not None:
                        (tmp_dir / Path(art_entry.filename).name).write_bytes(zf.read(art_entry))

                    fallback_folder = Path(first_dir).name if first_dir not in (".", "") else item.stem
                    ini_p = next((p for p in tmp_dir.iterdir() if p.name.lower() == "song.ini"), None)
                    mid_p = next((p for p in tmp_dir.iterdir() if p.name.lower() == "notes.mid"), None)
                    cht_p = next((p for p in tmp_dir.iterdir() if p.name.lower() == "notes.chart"), None)

                    meta = parse_song_ini(ini_p, fallback_folder_name=fallback_folder)
                    parsed = None
                    warning = ""

                    if mid_p is not None:
                        try:
                            pm = parse_midi_file(mid_p, force_five_lane=meta.five_lane_drums, ini_delay_ms=meta.delay_ms)
                            if pm.difficulties:
                                parsed = pm
                        except Exception as exc:
                            warning = f"MIDI parse warning: {exc}"
                    if parsed is None and cht_p is not None:
                        try:
                            pc = parse_chart_file(cht_p, force_five_lane=meta.five_lane_drums, ini_delay_ms=meta.delay_ms)
                            if pc.chart_meta:
                                meta = parse_song_ini(ini_p, fallback_folder_name=fallback_folder, chart_meta=pc.chart_meta)
                            if pc.difficulties:
                                parsed = pc
                        except Exception as exc:
                            warning = f"Chart parse warning: {exc}"

                    diff_counts: dict[str, int] = {}
                    if parsed is not None:
                        for d in DIFFICULTY_ORDER:
                            if d in parsed.difficulties and parsed.difficulties[d]:
                                diff_counts[d] = len(parsed.difficulties[d])
                    elif not warning:
                        warning = "No drum tracks found (guitar/bass only)"

                    has_drumless = bool(drum_stems and backing_stems)
                    if has_drumless:
                        audio_info = f"Isolated drums ({len(drum_stems)} drum + {len(backing_stems)} backing stems)"
                    elif audio_names:
                        shown = ", ".join(sorted(audio_names)[:4])
                        if len(audio_names) > 4:
                            shown += f" (+{len(audio_names) - 4} more)"
                        audio_info = f"Full mix ({shown})"
                    else:
                        audio_info = "No audio files found"
                        if not warning:
                            warning = "No audio files found in archive"

                    if len(distinct_dirs) > 1:
                        audio_info += f" | Zip pack ({len(distinct_dirs)} songs)"

                    art_p = find_album_art(tmp_dir)
                    cover_bytes = art_p.read_bytes() if art_p else None
                    embedded = sorted(Path(i.filename).name for i in same_dir_entries)

                    return FileMetadataSummary(
                        path=item,
                        kind="zip",
                        size_bytes=size,
                        title=meta.title,
                        artist=meta.artist,
                        album=meta.album,
                        genre=meta.genre,
                        charter=meta.charter,
                        year=meta.year,
                        source_format=parsed.source_format if parsed else "unknown",
                        has_drumless=has_drumless,
                        has_difficulties=len(diff_counts) > 1,
                        single_difficulty=(next(iter(diff_counts)) if len(diff_counts) == 1 else ""),
                        difficulty_note_counts=diff_counts,
                        audio_info=audio_info,
                        embedded_files=embedded,
                        cover_bytes=cover_bytes,
                        warning=warning,
                    )
        except zipfile.BadZipFile as exc:
            return FileMetadataSummary(
                path=item,
                kind="zip",
                size_bytes=size,
                title=item.stem,
                warning=f"Corrupt or invalid zip file: {exc}",
            )

    return FileMetadataSummary(
        path=item,
        kind="unknown",
        size_bytes=size,
        title=item.name,
        warning=f"Unsupported file type: {item.suffix or item.name}",
    )
