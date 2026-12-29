"""End-to-end conversion pipeline turning unpacked song folders into `.dbvr` packages."""

from __future__ import annotations

import random
import shutil
import tempfile
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dbvr_auto.artwork import find_album_art, prepare_cover_png
from dbvr_auto.audio import find_ffmpeg, process_song_audio
from dbvr_auto.chart_parser import parse_chart_file
from dbvr_auto.dbvr_format import (
    DIFFICULTY_ORDER,
    INDEX_TO_DIFFICULTY,
    STAGE_RANDOM,
    UNIQUE_STAGE_NAMES,
    DBVRPackage,
    build_dbvr_package,
    default_dbvr_filename,
    generate_song_id,
    is_random_environment,
    resolve_game_environment,
    sanitize_filename,
)
from dbvr_auto.dbvr_midi import export_difficulty_midi_bytes, resolve_chart_blue_cymbals
from dbvr_auto.difficulty_reducer import fill_missing_difficulties
from dbvr_auto.metadata import parse_song_ini
from dbvr_auto.midi_parser import parse_midi_file
from dbvr_auto.models import ParsedDrumChart, SongMetadata
from dbvr_auto.unpacker import (
    DiscoveredSong,
    UnpackSkippedError,
    find_onyx_cli,
    unpack_incoming_item,
)

DIFF_LABELS = {"easy": "Easy", "medium": "Medium", "hard": "Hard", "expert": "Expert"}


@dataclass
class ConversionConfig:
    input_dir: Path
    output_dir: Path
    environment: str = "Studio"
    stage_overrides: dict[str, str] = field(default_factory=dict)
    song_id_prefix: str = "AUTO"
    blue_cymbal_mode: str = "auto"  # "auto" | "ride" | "left"
    auto_difficulties: bool = True
    modio_pack: bool = True
    vorbis_quality: int = 6
    ffmpeg_path: Path | None = None
    onyx_path: Path | None = None
    apps_dir: Path | None = None
    skip_existing: bool = False
    archive_dir: Path | None = None


@dataclass
class SongSuccess:
    source_label: str
    title: str
    artist: str
    song_id: str
    output_path: Path
    size_bytes: int
    source_format: str
    native_difficulties: list[str]
    generated_difficulties: list[str]
    cloned_slots: dict[str, str]
    note_counts: dict[str, int]
    audio_summary: str
    cover_summary: str
    environment_label: str = ""
    modio_dir: Path | None = None
    modio_zip_path: Path | None = None
    modio_info_path: Path | None = None
    modio_cover_path: Path | None = None


class _RandomStageBag:
    """Shuffled bag picker so consecutive random songs spread cleanly across all 8 stages."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._bag: list[str] = []

    def next_stage(self) -> str:
        if not self._bag:
            self._bag = list(UNIQUE_STAGE_NAMES)
            self._rng.shuffle(self._bag)
        return self._bag.pop()


def _lookup_stage_override(item: Path, overrides: dict[str, str]) -> str | None:
    """Find a per-song stage override matching the item's resolved path or filename."""
    if not overrides:
        return None
    resolved_str = str(item.resolve())
    resolved_lower = resolved_str.lower()
    name_lower = item.name.lower()
    for key, val in overrides.items():
        if not val:
            continue
        k_norm = key.strip()
        if k_norm == resolved_str or k_norm.lower() == resolved_lower:
            return val
        try:
            if str(Path(k_norm).resolve()).lower() == resolved_lower:
                return val
        except OSError:
            pass
        if k_norm.lower() == name_lower:
            return val
    return None


@dataclass
class SongSkipped:
    source_label: str
    reason: str


@dataclass
class BatchReport:
    succeeded: list[SongSuccess] = field(default_factory=list)
    skipped: list[SongSkipped] = field(default_factory=list)


def _find_case_insensitive(directory: Path, filename: str) -> Path | None:
    target = filename.lower()
    for p in directory.iterdir():
        if p.is_file() and p.name.lower() == target:
            return p
    return None


def _load_drum_chart(
    song_dir: Path,
    meta: SongMetadata,
) -> tuple[ParsedDrumChart, SongMetadata]:
    """Load drum chart from `notes.mid` or `notes.chart`, updating metadata with chart tags."""
    mid_path = _find_case_insensitive(song_dir, "notes.mid")
    chart_path = _find_case_insensitive(song_dir, "notes.chart")

    parsed: ParsedDrumChart | None = None
    chart_meta: dict[str, str] = {}

    if mid_path is not None:
        parsed_mid = parse_midi_file(
            mid_path,
            force_five_lane=meta.five_lane_drums,
            ini_delay_ms=meta.delay_ms,
        )
        if parsed_mid.difficulties:
            parsed = parsed_mid

    if parsed is None and chart_path is not None:
        parsed_chart = parse_chart_file(
            chart_path,
            force_five_lane=meta.five_lane_drums,
            ini_delay_ms=meta.delay_ms,
        )
        chart_meta = parsed_chart.chart_meta
        if parsed_chart.difficulties:
            parsed = parsed_chart

    if parsed is None:
        if mid_path or chart_path:
            raise UnpackSkippedError("Chart contains no drum tracks/notes (guitar/bass only)")
        raise UnpackSkippedError("No notes.mid or notes.chart found")

    # Re-parse song.ini with chart [Song] fallback tags if chart was used
    if chart_meta:
        ini_path = _find_case_insensitive(song_dir, "song.ini")
        meta = parse_song_ini(ini_path, fallback_folder_name=song_dir.name, chart_meta=chart_meta)

    return parsed, meta


def default_song_folder_name(artist: str, title: str) -> str:
    """Build a clean per-song output folder name like `blink-182 - Adam's Song`."""
    safe_artist = sanitize_filename(artist, fallback="Unknown Artist", max_len=50)
    safe_title = sanitize_filename(title, fallback="Unknown Song", max_len=60)
    return f"{safe_artist} - {safe_title}"


def _resolve_song_output_dir(
    output_dir: Path,
    artist: str,
    title: str,
    song_id: str,
    out_filename: str,
) -> Path:
    """Return the per-song folder path, appending `(song_id)` only if another chart owns the base folder."""
    base_dir = output_dir / default_song_folder_name(artist, title)
    if base_dir.is_dir():
        existing_dbvrs = [p.name.lower() for p in base_dir.iterdir() if p.is_file() and p.suffix.lower() == ".dbvr"]
        if existing_dbvrs and out_filename.lower() not in existing_dbvrs:
            safe_id = sanitize_filename(song_id, fallback="AUTO00000", max_len=24)
            return output_dir / f"{default_song_folder_name(artist, title)} ({safe_id})"
    return base_dir


def format_modio_info(
    artist: str,
    title: str,
    packed_difficulties: list[str],
) -> str:
    """Format the ready-to-copy mod.io Name and Summary text for `modio_info.txt`."""
    clean_artist = (artist or "Unknown Artist").strip()
    clean_title = (title or "Unknown Song").strip()
    display_name = f"{clean_artist} - {clean_title}"

    ordered_labels = [DIFF_LABELS[d] for d in DIFFICULTY_ORDER if d in packed_difficulties]
    if not ordered_labels:
        ordered_labels = ["Expert"]
    diff_list = " ".join(f"- {lbl}" for lbl in ordered_labels)
    summary = f"{display_name} | Difficulty: {diff_list}"

    return f"Name:\n{display_name}\n\nSummary:\n{summary}\n"


def _write_modio_pack(
    song_out_dir: Path,
    *,
    dbvr_path: Path,
    source_song_dir: Path,
    fallback_cover_bytes: bytes,
    artist: str,
    title: str,
    packed_difficulties: list[str],
) -> tuple[Path, Path, Path]:
    """Write mod.io upload companions alongside `dbvr_path` inside `song_out_dir`.

    Creates:
      - `<dbvr_stem>.zip` containing the `.dbvr` file at archive root
      - Original source album art copied untouched (or fallback `cover.png` if missing)
      - `modio_info.txt` with ready-to-paste Name and Summary
    """
    song_out_dir.mkdir(parents=True, exist_ok=True)

    zip_path = song_out_dir / f"{dbvr_path.stem}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(dbvr_path, arcname=dbvr_path.name)

    art_src = find_album_art(source_song_dir)
    if art_src is not None and art_src.is_file():
        cover_path = song_out_dir / art_src.name
        if art_src.resolve() != cover_path.resolve():
            shutil.copy2(art_src, cover_path)
    else:
        cover_path = song_out_dir / "cover.png"
        cover_path.write_bytes(fallback_cover_bytes)

    info_path = song_out_dir / "modio_info.txt"
    info_path.write_text(
        format_modio_info(artist, title, packed_difficulties),
        encoding="utf-8",
    )
    return zip_path, info_path, cover_path


def convert_song_directory(
    discovered: DiscoveredSong,
    config: ConversionConfig,
    *,
    ffmpeg: Path,
    work_dir: Path,
    effective_environment: str | None = None,
    stage_note: str = "",
) -> SongSuccess:
    """Convert a single unpacked song directory into a `.dbvr` file (and optional mod.io folder)."""
    song_dir = discovered.song_dir
    ini_path = _find_case_insensitive(song_dir, "song.ini")
    meta = parse_song_ini(ini_path, fallback_folder_name=discovered.fallback_name)

    parsed_chart, meta = _load_drum_chart(song_dir, meta)

    chosen_stage = effective_environment if effective_environment is not None else config.environment
    if is_random_environment(chosen_stage):
        chosen_stage = random.choice(UNIQUE_STAGE_NAMES)
        if not stage_note:
            stage_note = "Random"
    env_label = f"{chosen_stage} ({stage_note})" if stage_note else chosen_stage

    # Resolve Blue Cymbal (Ride vs Left Crash) from native chart context BEFORE reducing
    # difficulties so Ride grooves never flip into Left Crashes on Easy/Medium and
    # isolated Left Crashes get full Crash priority during reduction.
    parsed_chart = resolve_chart_blue_cymbals(parsed_chart, mode=config.blue_cymbal_mode)

    native_diffs = [
        d for d in DIFFICULTY_ORDER if d in parsed_chart.difficulties and parsed_chart.difficulties[d]
    ]
    generated_diffs: list[str] = []
    if config.auto_difficulties and len(native_diffs) < 4:
        parsed_chart, native_diffs, generated_diffs = fill_missing_difficulties(parsed_chart)

    song_id = generate_song_id(
        meta.artist,
        meta.title,
        meta.charter,
        prefix=config.song_id_prefix,
    )
    out_filename = default_dbvr_filename(song_id, meta.artist, meta.title)
    if config.modio_pack:
        song_out_dir = _resolve_song_output_dir(
            config.output_dir, meta.artist, meta.title, song_id, out_filename
        )
        out_path = song_out_dir / out_filename
    else:
        song_out_dir = None
        out_path = config.output_dir / out_filename

    if config.skip_existing and out_path.exists():
        raise UnpackSkippedError(f"Already exists in output folder ({out_filename})")

    # If chart offset is negative, trim audio front so tick 0 lines up cleanly with audio 0.0s
    trim_start = abs(parsed_chart.offset_seconds) if parsed_chart.offset_seconds < -0.0005 else 0.0

    # 1. Process audio stems -> OGG (+ drumless separation when isolated drum stems exist)
    audio = process_song_audio(
        song_dir,
        work_dir / "audio",
        ffmpeg=ffmpeg,
        preview_start_ms=meta.preview_start_ms,
        trim_start_seconds=trim_start,
        vorbis_quality=config.vorbis_quality,
    )

    # 2. Cover art -> 600x600 RGB PNG (embedded inside .dbvr)
    cover_bytes, cover_summary = prepare_cover_png(
        song_dir,
        title=meta.title,
        artist=meta.artist,
    )

    # 3. Export DrumBeats VR MIDIs for every available difficulty
    difficulty_midis: dict[str, tuple[str, bytes]] = {}
    note_counts: dict[str, int] = {}
    for diff in DIFFICULTY_ORDER:
        if diff in parsed_chart.difficulties and parsed_chart.difficulties[diff]:
            midi_bytes = export_difficulty_midi_bytes(
                parsed_chart,
                diff,
                track_title=f"{meta.artist} - {meta.title} ({DIFF_LABELS[diff]})",
                blue_cymbal_mode=config.blue_cymbal_mode,
            )
            difficulty_midis[diff] = (f"notes_{diff}.mid", midi_bytes)
            note_counts[diff] = len(parsed_chart.difficulties[diff])

    if not difficulty_midis:
        raise UnpackSkippedError("No non-empty drum difficulties after MIDI conversion")

    # 4. Pack directly into `.dbvr` v1 binary container
    drums_pair = (audio.drums_ogg.name, audio.drums_ogg.read_bytes()) if audio.drums_ogg else None
    pkg, _, cloned_slots = build_dbvr_package(
        song_id=song_id,
        title=meta.title,
        artist=meta.artist,
        genre=meta.genre,
        charter=meta.charter,
        environment=resolve_game_environment(chosen_stage),
        preview_audio=(audio.preview_ogg.name, audio.preview_ogg.read_bytes()),
        album_cover=("cover.png", cover_bytes),
        song_audio=(audio.song_ogg.name, audio.song_ogg.read_bytes()),
        drums_audio=drums_pair,
        difficulty_midis=difficulty_midis,
    )

    # Self-verify binary integrity before committing to output folder
    raw_bytes = pkg.to_bytes()
    DBVRPackage.from_bytes(raw_bytes)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_bytes)

    modio_zip_path: Path | None = None
    modio_info_path: Path | None = None
    modio_cover_path: Path | None = None
    if config.modio_pack and song_out_dir is not None:
        if pkg.metadata.has_difficulties:
            packed_diffs = list(DIFFICULTY_ORDER)
        else:
            packed_diffs = [INDEX_TO_DIFFICULTY.get(pkg.metadata.difficulty, "expert")]
        modio_zip_path, modio_info_path, modio_cover_path = _write_modio_pack(
            song_out_dir,
            dbvr_path=out_path,
            source_song_dir=song_dir,
            fallback_cover_bytes=cover_bytes,
            artist=meta.artist,
            title=meta.title,
            packed_difficulties=packed_diffs,
        )

    return SongSuccess(
        source_label=discovered.source_label,
        title=meta.title,
        artist=meta.artist,
        song_id=song_id,
        output_path=out_path,
        size_bytes=len(raw_bytes),
        source_format=parsed_chart.source_format,
        native_difficulties=native_diffs,
        generated_difficulties=generated_diffs,
        cloned_slots=cloned_slots,
        note_counts=note_counts,
        audio_summary=audio.summary,
        cover_summary=cover_summary,
        environment_label=env_label,
        modio_dir=song_out_dir,
        modio_zip_path=modio_zip_path,
        modio_info_path=modio_info_path,
        modio_cover_path=modio_cover_path,
    )


def format_difficulties_summary(
    native: list[str],
    generated: list[str] | None = None,
    cloned: dict[str, str] | None = None,
    note_counts: dict[str, int] | None = None,
) -> str:
    generated = generated or []
    cloned = cloned or {}
    note_counts = note_counts or {}

    parts: list[str] = []
    for d in DIFFICULTY_ORDER:
        if d in native:
            cnt = f" ({note_counts[d]})" if d in note_counts else ""
            parts.append(f"{DIFF_LABELS[d]}{cnt}")
        elif d in generated:
            cnt = f" ({note_counts[d]})" if d in note_counts else ""
            parts.append(f"{DIFF_LABELS[d]}*{cnt}")
        elif d in cloned:
            parts.append(f"{DIFF_LABELS[d]}<-{DIFF_LABELS[cloned[d]]}")

    text = ", ".join(parts)
    if generated:
        text += " [*auto-generated]"
    return text


def run_batch(
    config: ConversionConfig,
    *,
    verbose: bool = True,
    log_callback: Callable[[str], None] | None = None,
    progress_callback: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> BatchReport:
    """Process all items in `config.input_dir` and write `.dbvr` files to `config.output_dir`."""
    config.input_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)

    def emit(msg: str) -> None:
        if verbose:
            print(msg)
        if log_callback is not None:
            log_callback(msg)

    ffmpeg = find_ffmpeg(config.ffmpeg_path)
    onyx_exe = find_onyx_cli(config.onyx_path, apps_dir=config.apps_dir)

    emit(f"FFmpeg : {ffmpeg}")
    emit(f"Onyx   : {onyx_exe if onyx_exe else 'Not installed (.rb3con files will be skipped)'}")
    emit(f"Input  : {config.input_dir}")
    emit(f"Output : {config.output_dir}")
    if is_random_environment(config.environment):
        emit("Scene  : Random (each song assigned a random DrumBeats VR stage)")
    else:
        emit(f"Scene  : {config.environment} ({resolve_game_environment(config.environment)})")
    if config.stage_overrides:
        emit(f"Custom : {len(config.stage_overrides)} song stage override(s) configured")
    emit(
        f"Diffs  : {'Auto-generate missing Easy/Medium/Hard' if config.auto_difficulties else 'Native difficulties only'}"
    )
    emit(
        f"Layout : {'Per-song mod.io upload folder (.dbvr + .zip + cover + modio_info.txt)' if config.modio_pack else 'Flat .dbvr files'}"
    )
    emit("-" * 72)

    items = [
        p
        for p in sorted(config.input_dir.iterdir())
        if not p.name.startswith(".") and p.name.lower() != "readme.txt"
    ]
    report = BatchReport()

    if not items:
        emit(f"No songs found in {config.input_dir}.")
        emit("Drop Chorus Encore .zip archives, song folders, or .rb3con files there and re-run.")
        if progress_callback is not None:
            progress_callback(0, 0, "No songs found")
        return report

    stage_bag = _RandomStageBag()

    with tempfile.TemporaryDirectory(prefix="dbvr_auto_") as tmp_root_str:
        tmp_root = Path(tmp_root_str)

        for idx, item in enumerate(items, 1):
            if cancel_event is not None and cancel_event.is_set():
                emit("[CANCELLED] Conversion stopped by user.")
                break

            emit(f"[{idx}/{len(items)}] Processing: {item.name}")
            if progress_callback is not None:
                progress_callback(idx - 1, len(items), f"Processing {item.name}...")

            item_work = tmp_root / f"item_{idx}"
            try:
                discovered_list = unpack_incoming_item(item, item_work, onyx_exe=onyx_exe)
            except UnpackSkippedError as exc:
                report.skipped.append(SongSkipped(source_label=item.name, reason=str(exc)))
                emit(f"  [SKIPPED] {exc}")
                if progress_callback is not None:
                    progress_callback(idx, len(items), f"Skipped {item.name}")
                continue
            except Exception as exc:
                report.skipped.append(SongSkipped(source_label=item.name, reason=f"Unpack error: {exc}"))
                emit(f"  [SKIPPED] Unpack error: {exc}")
                if progress_callback is not None:
                    progress_callback(idx, len(items), f"Skipped {item.name}")
                continue

            item_override = _lookup_stage_override(item, config.stage_overrides)
            item_had_success = False
            for s_idx, disc in enumerate(discovered_list, 1):
                if cancel_event is not None and cancel_event.is_set():
                    emit("[CANCELLED] Conversion stopped by user.")
                    break

                song_work = item_work / f"song_{s_idx}"
                if item_override is not None:
                    if is_random_environment(item_override):
                        eff_stage = stage_bag.next_stage()
                        stage_note = "Random override"
                    else:
                        eff_stage = item_override
                        stage_note = "Override"
                elif is_random_environment(config.environment):
                    eff_stage = stage_bag.next_stage()
                    stage_note = "Random"
                else:
                    eff_stage = config.environment
                    stage_note = ""

                try:
                    res = convert_song_directory(
                        disc,
                        config,
                        ffmpeg=ffmpeg,
                        work_dir=song_work,
                        effective_environment=eff_stage,
                        stage_note=stage_note,
                    )
                    report.succeeded.append(res)
                    item_had_success = True
                    size_mb = res.size_bytes / (1024 * 1024)
                    diff_txt = format_difficulties_summary(
                        res.native_difficulties,
                        res.generated_difficulties,
                        res.cloned_slots,
                        res.note_counts,
                    )
                    emit(f"  [OK] {res.artist} - {res.title} ({res.song_id})")
                    emit(f"       File        : {res.output_path.name} ({size_mb:.2f} MB) | Stage: {res.environment_label}")
                    if res.modio_dir is not None and res.modio_zip_path is not None and res.modio_cover_path is not None:
                        emit(
                            f"       mod.io Pack : {res.modio_dir.name}/ "
                            f"({res.modio_zip_path.name}, {res.modio_cover_path.name}, modio_info.txt)"
                        )
                    emit(f"       Chart       : {res.source_format} | Difficulties: {diff_txt}")
                    emit(f"       Audio       : {res.audio_summary}")
                    emit(f"       Cover Art   : {res.cover_summary}")
                except UnpackSkippedError as exc:
                    report.skipped.append(SongSkipped(source_label=disc.source_label, reason=str(exc)))
                    emit(f"  [SKIPPED] {disc.source_label}: {exc}")
                except Exception as exc:
                    report.skipped.append(SongSkipped(source_label=disc.source_label, reason=str(exc)))
                    emit(f"  [SKIPPED] {disc.source_label}: {exc}")

            if item_had_success and config.archive_dir is not None:
                config.archive_dir.mkdir(parents=True, exist_ok=True)
                dest = config.archive_dir / item.name
                if dest.exists():
                    if dest.is_dir():
                        shutil.rmtree(dest)
                    else:
                        dest.unlink()
                shutil.move(str(item), str(dest))

            if progress_callback is not None:
                progress_callback(idx, len(items), f"Finished {item.name}")

    return report


def print_summary(report: BatchReport) -> None:
    """Print final human-friendly conversion summary table."""
    print()
    print("=" * 72)
    print(f"CONVERSION SUMMARY: {len(report.succeeded)} succeeded, {len(report.skipped)} skipped")
    print("=" * 72)

    if report.succeeded:
        print("\nSucceeded:")
        for s in report.succeeded:
            size_mb = s.size_bytes / (1024 * 1024)
            diff_txt = format_difficulties_summary(
                s.native_difficulties,
                s.generated_difficulties,
                s.cloned_slots,
                s.note_counts,
            )
            print(f"  + {s.artist} - {s.title} -> {s.output_path.name} ({size_mb:.2f} MB)")
            print(f"      Difficulties: {diff_txt} | Audio: {s.audio_summary}")

    if report.skipped:
        print("\nSkipped:")
        for sk in report.skipped:
            print(f"  - {sk.source_label}: {sk.reason}")
    print()
