"""FFmpeg audio stem classification, mixing, OGG conversion, and preview generation."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SUBPROCESS_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

AUDIO_EXTENSIONS = (".flac", ".wav", ".ogg", ".opus", ".mp3", ".m4a")
# Priority order if the same stem exists in multiple formats (prefer lossless/cleanest)
_EXT_PRIORITY = {ext: idx for idx, ext in enumerate(AUDIO_EXTENSIONS)}

_DRUM_STEM_RE = re.compile(r"^(?:drums?(?:[_-]?\d+)?|kick|snare|cymbals?)$", re.IGNORECASE)
_PREVIEW_STEM_RE = re.compile(r"^preview$", re.IGNORECASE)
_CROWD_STEM_RE = re.compile(r"^crowd$", re.IGNORECASE)
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


@dataclass
class StemPlan:
    drum_stems: list[Path] = field(default_factory=list)
    backing_stems: list[Path] = field(default_factory=list)
    crowd_stems: list[Path] = field(default_factory=list)
    preview_file: Path | None = None

    @property
    def has_isolated_drums(self) -> bool:
        return bool(self.drum_stems and self.backing_stems)

    @property
    def all_music_stems(self) -> list[Path]:
        if self.drum_stems or self.backing_stems:
            return self.backing_stems + self.drum_stems
        return list(self.crowd_stems)


@dataclass
class ProcessedAudio:
    has_drumless: bool
    song_ogg: Path
    drums_ogg: Path | None
    preview_ogg: Path
    summary: str


def find_ffmpeg(explicit_path: str | Path | None = None) -> Path:
    """Locate FFmpeg binary: explicit arg -> bundled frozen path -> system PATH -> imageio-ffmpeg."""
    if explicit_path:
        p = Path(explicit_path)
        if p.is_file():
            return p
        raise FileNotFoundError(f"Specified FFmpeg executable not found: {p}")

    # When running as a PyInstaller frozen app, check beside the exe and inside _MEIPASS first
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        for search_dir in (exe_dir, meipass, meipass / "imageio_ffmpeg" / "binaries"):
            if search_dir.is_dir():
                for candidate in sorted(search_dir.glob("ffmpeg*.exe")):
                    if candidate.is_file():
                        return candidate

    on_path = shutil.which("ffmpeg")
    if on_path:
        return Path(on_path)

    try:
        import imageio_ffmpeg  # type: ignore[import-untyped]

        bundled = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if bundled.is_file():
            return bundled
    except Exception:
        pass

    raise RuntimeError(
        "FFmpeg not found. Install FFmpeg on PATH or install Python package `imageio-ffmpeg`."
    )


def _run_ffmpeg(ffmpeg: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    cmd = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_SUBPROCESS_FLAGS,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed (exit {proc.returncode}): {proc.stderr.strip()}")
    return proc


def probe_duration_seconds(ffmpeg: Path, audio_path: Path) -> float | None:
    """Determine audio duration in seconds using `ffmpeg -i` (no ffprobe needed)."""
    proc = subprocess.run(
        [str(ffmpeg), "-hide_banner", "-i", str(audio_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_SUBPROCESS_FLAGS,
        check=False,
    )
    m = _DURATION_RE.search(proc.stderr)
    if not m:
        return None
    hours, mins, secs = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return hours * 3600.0 + mins * 60.0 + secs


def classify_stems(song_dir: Path) -> StemPlan:
    """Inspect audio files in a song folder and group them into drums/backing/preview."""
    best_by_stem: dict[str, Path] = {}
    for item in sorted(song_dir.iterdir()):
        if not item.is_file():
            continue
        ext = item.suffix.lower()
        if ext not in _EXT_PRIORITY:
            continue
        stem_key = item.stem.lower()
        if stem_key not in best_by_stem:
            best_by_stem[stem_key] = item
        else:
            prev_ext = best_by_stem[stem_key].suffix.lower()
            if _EXT_PRIORITY[ext] < _EXT_PRIORITY[prev_ext]:
                best_by_stem[stem_key] = item

    plan = StemPlan()
    for stem_key, path in sorted(best_by_stem.items()):
        if _PREVIEW_STEM_RE.match(stem_key):
            plan.preview_file = path
        elif _DRUM_STEM_RE.match(stem_key):
            plan.drum_stems.append(path)
        elif _CROWD_STEM_RE.match(stem_key):
            plan.crowd_stems.append(path)
        else:
            plan.backing_stems.append(path)

    return plan


def _mix_or_convert_to_ogg(
    ffmpeg: Path,
    inputs: list[Path],
    output_ogg: Path,
    *,
    trim_start_seconds: float = 0.0,
    vorbis_quality: int = 6,
) -> Path:
    """Convert a single audio file or mix multiple stems into 44.1kHz stereo Vorbis OGG."""
    if not inputs:
        raise ValueError("No audio inputs provided for mixing/conversion")

    output_ogg.parent.mkdir(parents=True, exist_ok=True)
    args: list[str] = []
    for inp in inputs:
        args.extend(["-i", str(inp)])

    trim_filter = (
        f"atrim=start={trim_start_seconds:.6f},asetpts=PTS-STARTPTS"
        if trim_start_seconds > 0.001
        else ""
    )

    if len(inputs) == 1:
        if trim_filter:
            args.extend(["-af", trim_filter])
    else:
        # Rock Band / Clone Hero stems are mastered to sum directly at unity gain;
        # normalize=0 preserves true volume while alimiter prevents digital clipping.
        labels = "".join(f"[{i}:a]" for i in range(len(inputs)))
        chain = f"{labels}amix=inputs={len(inputs)}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95"
        if trim_filter:
            chain = f"{chain},{trim_filter}"
        args.extend(["-filter_complex", f"{chain}[out]", "-map", "[out]"])

    args.extend(
        [
            "-vn",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libvorbis",
            "-q:a",
            str(vorbis_quality),
            str(output_ogg),
        ]
    )
    _run_ffmpeg(ffmpeg, args)
    return output_ogg


def _create_preview_ogg(
    ffmpeg: Path,
    *,
    source_inputs: list[Path],
    existing_preview: Path | None,
    output_ogg: Path,
    preview_start_ms: int | None,
    vorbis_quality: int = 6,
) -> Path:
    """Create a lightweight <=30s stereo Vorbis `preview.ogg` with smooth fades."""
    output_ogg.parent.mkdir(parents=True, exist_ok=True)

    if existing_preview and existing_preview.is_file():
        dur = probe_duration_seconds(ffmpeg, existing_preview) or 30.0
        clip_len = min(30.0, max(1.0, dur))
        args = [
            "-i",
            str(existing_preview),
            "-t",
            f"{clip_len:.3f}",
            "-vn",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libvorbis",
            "-q:a",
            str(vorbis_quality),
            str(output_ogg),
        ]
        _run_ffmpeg(ffmpeg, args)
        return output_ogg

    total_dur = probe_duration_seconds(ffmpeg, source_inputs[0]) or 120.0
    target_len = min(30.0, max(5.0, total_dur))

    if preview_start_ms is not None and preview_start_ms >= 0:
        start_sec = preview_start_ms / 1000.0
        if start_sec >= max(0.0, total_dur - 5.0):
            start_sec = max(0.0, total_dur * 0.25)
    else:
        start_sec = max(0.0, min(total_dur * 0.25, max(0.0, total_dur - target_len)))

    clip_len = min(30.0, max(1.0, total_dur - start_sec))
    fade_in = min(1.0, clip_len * 0.15)
    fade_out = min(2.0, clip_len * 0.25)
    fade_out_start = max(0.0, clip_len - fade_out)

    fade_chain = (
        f"afade=t=in:st=0:d={fade_in:.2f},afade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}"
    )

    args = []
    for inp in source_inputs:
        args.extend(["-ss", f"{start_sec:.3f}", "-t", f"{clip_len:.3f}", "-i", str(inp)])

    if len(source_inputs) == 1:
        args.extend(["-af", fade_chain])
    else:
        labels = "".join(f"[{i}:a]" for i in range(len(source_inputs)))
        fc = (
            f"{labels}amix=inputs={len(source_inputs)}:duration=longest:"
            f"dropout_transition=0:normalize=0,alimiter=limit=0.95,{fade_chain}[out]"
        )
        args.extend(["-filter_complex", fc, "-map", "[out]"])

    args.extend(
        [
            "-vn",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libvorbis",
            "-q:a",
            str(vorbis_quality),
            str(output_ogg),
        ]
    )
    _run_ffmpeg(ffmpeg, args)
    return output_ogg


def process_song_audio(
    song_dir: Path,
    work_dir: Path,
    *,
    ffmpeg: Path,
    preview_start_ms: int | None = None,
    trim_start_seconds: float = 0.0,
    vorbis_quality: int = 6,
) -> ProcessedAudio:
    """Process song audio stems into DrumBeats VR-ready OGG tracks.

    - If both isolated drum stem(s) and non-drum backing stem(s) exist:
        Exports `drumless.ogg` (non-drum stems -> DBVR Song slot) and `drums.ogg`
        (drum stems -> DBVR Drums slot) with `has_drumless=True`.
    - Otherwise:
        Mixes/converts all music stems into `full_mix.ogg` (-> DBVR Song slot)
        with `has_drumless=False`.
    - Always produces a 30s `preview.ogg` (from full mix or existing preview audio).
    """
    plan = classify_stems(song_dir)
    if not plan.all_music_stems:
        raise FileNotFoundError(f"No audio stems found in {song_dir}")

    work_dir.mkdir(parents=True, exist_ok=True)
    preview_ogg = work_dir / "preview.ogg"

    if plan.has_isolated_drums:
        drumless_ogg = work_dir / "drumless.ogg"
        drums_ogg = work_dir / "drums.ogg"

        _mix_or_convert_to_ogg(
            ffmpeg,
            plan.backing_stems,
            drumless_ogg,
            trim_start_seconds=trim_start_seconds,
            vorbis_quality=vorbis_quality,
        )
        _mix_or_convert_to_ogg(
            ffmpeg,
            plan.drum_stems,
            drums_ogg,
            trim_start_seconds=trim_start_seconds,
            vorbis_quality=vorbis_quality,
        )
        _create_preview_ogg(
            ffmpeg,
            source_inputs=[drumless_ogg, drums_ogg],
            existing_preview=plan.preview_file,
            output_ogg=preview_ogg,
            preview_start_ms=preview_start_ms,
            vorbis_quality=vorbis_quality,
        )
        summary = (
            f"drumless.ogg ({len(plan.backing_stems)} backing) + "
            f"drums.ogg ({len(plan.drum_stems)} drum stems)"
        )
        return ProcessedAudio(
            has_drumless=True,
            song_ogg=drumless_ogg,
            drums_ogg=drums_ogg,
            preview_ogg=preview_ogg,
            summary=summary,
        )

    full_mix_ogg = work_dir / "full_mix.ogg"
    music_stems = plan.all_music_stems
    _mix_or_convert_to_ogg(
        ffmpeg,
        music_stems,
        full_mix_ogg,
        trim_start_seconds=trim_start_seconds,
        vorbis_quality=vorbis_quality,
    )
    _create_preview_ogg(
        ffmpeg,
        source_inputs=[full_mix_ogg],
        existing_preview=plan.preview_file,
        output_ogg=preview_ogg,
        preview_start_ms=preview_start_ms,
        vorbis_quality=vorbis_quality,
    )
    if len(music_stems) == 1:
        summary = f"full_mix.ogg (from {music_stems[0].name})"
    else:
        summary = f"full_mix.ogg (mixed {len(music_stems)} stems)"
    return ProcessedAudio(
        has_drumless=False,
        song_ogg=full_mix_ogg,
        drums_ogg=None,
        preview_ogg=preview_ogg,
        summary=summary,
    )
