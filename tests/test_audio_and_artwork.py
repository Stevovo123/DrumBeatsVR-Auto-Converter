"""Tests for FFmpeg audio mixing/conversion, album artwork PNG conversion, and USB sync."""

import io
import subprocess
from pathlib import Path

from PIL import Image

from dbvr_auto.artwork import prepare_cover_png
from dbvr_auto.audio import classify_stems, find_ffmpeg, probe_duration_seconds, process_song_audio
from dbvr_auto.usb_sync import discover_output_dbvr_files, sync_to_usb


def _gen_sine_wav(ffmpeg: Path, out_path: Path, freq: int, duration: float = 4.0) -> Path:
    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq}:duration={duration}:sample_rate=44100",
        "-ac",
        "2",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path


def test_audio_multi_stem_with_isolated_drums(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    song_dir = tmp_path / "song_stems"
    song_dir.mkdir()
    _gen_sine_wav(ffmpeg, song_dir / "guitar.wav", 440, 6.0)
    _gen_sine_wav(ffmpeg, song_dir / "bass.wav", 110, 6.0)
    _gen_sine_wav(ffmpeg, song_dir / "drums_1.wav", 80, 6.0)
    _gen_sine_wav(ffmpeg, song_dir / "drums_2.wav", 220, 6.0)

    plan = classify_stems(song_dir)
    assert plan.has_isolated_drums is True
    assert len(plan.backing_stems) == 2
    assert len(plan.drum_stems) == 2

    work_dir = tmp_path / "work"
    res = process_song_audio(song_dir, work_dir, ffmpeg=ffmpeg, preview_start_ms=1000)

    assert res.has_drumless is True
    assert res.song_ogg.name == "drumless.ogg" and res.song_ogg.exists()
    assert res.drums_ogg is not None and res.drums_ogg.name == "drums.ogg" and res.drums_ogg.exists()
    assert res.preview_ogg.exists()
    assert res.song_ogg.read_bytes()[:4] == b"OggS"
    assert res.drums_ogg.read_bytes()[:4] == b"OggS"
    assert res.preview_ogg.read_bytes()[:4] == b"OggS"

    dur_song = probe_duration_seconds(ffmpeg, res.song_ogg)
    dur_drums = probe_duration_seconds(ffmpeg, res.drums_ogg)
    assert dur_song is not None and 5.5 <= dur_song <= 6.5
    assert dur_drums is not None and 5.5 <= dur_drums <= 6.5


def test_audio_single_stem_no_drums(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    song_dir = tmp_path / "single"
    song_dir.mkdir()
    _gen_sine_wav(ffmpeg, song_dir / "song.wav", 330, 5.0)

    work_dir = tmp_path / "work"
    res = process_song_audio(song_dir, work_dir, ffmpeg=ffmpeg, trim_start_seconds=0.5)

    assert res.has_drumless is False
    assert res.song_ogg.name == "full_mix.ogg" and res.song_ogg.exists()
    assert res.drums_ogg is None
    assert res.preview_ogg.exists()
    dur = probe_duration_seconds(ffmpeg, res.song_ogg)
    assert dur is not None and 4.2 <= dur <= 4.8


def test_artwork_jpg_conversion_and_fallback(tmp_path: Path):
    song_dir = tmp_path / "art_song"
    song_dir.mkdir()
    # Non-square JPG
    img = Image.new("RGB", (800, 500), color=(120, 40, 200))
    img.save(song_dir / "album.jpg", format="JPEG")

    png_bytes, desc = prepare_cover_png(song_dir, title="Song", artist="Band")
    assert "album.jpg" in desc
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(io.BytesIO(png_bytes)) as parsed:
        assert parsed.size == (600, 600)
        assert parsed.mode == "RGB"

    # Fallback when missing
    empty_dir = tmp_path / "no_art"
    empty_dir.mkdir()
    fb_bytes, fb_desc = prepare_cover_png(empty_dir, title="Missing Cover", artist="No Art Band")
    assert "fallback" in fb_desc
    assert fb_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(io.BytesIO(fb_bytes)) as parsed:
        assert parsed.size == (600, 600)


def test_usb_sync_folder_copy_and_skip(tmp_path: Path):
    ready_dir = tmp_path / "ready_for_usb"
    ready_dir.mkdir()
    (ready_dir / "AUTO00001_Band-Song.dbvr").write_bytes(b"RVBDtest123")

    fake_usb = tmp_path / "fake_usb"
    fake_usb.mkdir()

    res1 = sync_to_usb(ready_dir, usb_drive=str(fake_usb))
    assert res1.target_dir == fake_usb / "DRUMBEATSVR"
    assert res1.copied == ["AUTO00001_Band-Song.dbvr"]
    assert res1.up_to_date == []
    assert (fake_usb / "DRUMBEATSVR" / "AUTO00001_Band-Song.dbvr").read_bytes() == b"RVBDtest123"

    # Second run skips unchanged files
    res2 = sync_to_usb(ready_dir, usb_drive=str(fake_usb))
    assert res2.copied == []
    assert res2.up_to_date == ["AUTO00001_Band-Song.dbvr"]


def test_usb_sync_discovers_per_song_modio_folders_and_copies_flat_dbvr_only(tmp_path: Path):
    out_dir = tmp_path / "output"
    song_folder = out_dir / "blink-182 - Adam's Song"
    song_folder.mkdir(parents=True)
    (song_folder / "AUTO12345_blink-182-Adam's Song.dbvr").write_bytes(b"RVBDmodio1")
    (song_folder / "AUTO12345_blink-182-Adam's Song.zip").write_bytes(b"PK\x03\x04zipdata")
    (song_folder / "album.jpg").write_bytes(b"\xff\xd8\xffjpeg")
    (song_folder / "modio_info.txt").write_text("Name:\nblink-182 - Adam's Song\n", encoding="utf-8")
    # Also mix in a flat legacy .dbvr at the root
    (out_dir / "AUTO99999_Flat-Track.dbvr").write_bytes(b"RVBDflat2")

    found = discover_output_dbvr_files(out_dir)
    assert {p.name for p in found} == {
        "AUTO12345_blink-182-Adam's Song.dbvr",
        "AUTO99999_Flat-Track.dbvr",
    }

    fake_usb = tmp_path / "fake_usb"
    fake_usb.mkdir()
    res = sync_to_usb(out_dir, usb_drive=str(fake_usb))
    usb_files = sorted(p.name for p in (fake_usb / "DRUMBEATSVR").iterdir())
    assert usb_files == [
        "AUTO12345_blink-182-Adam's Song.dbvr",
        "AUTO99999_Flat-Track.dbvr",
    ]
    assert set(res.copied) == set(usb_files)
