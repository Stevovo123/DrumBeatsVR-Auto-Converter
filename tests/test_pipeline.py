"""End-to-end integration tests for the full conversion pipeline and CLI."""

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import mido
import pytest
from PIL import Image

from dbvr_auto.audio import find_ffmpeg
from dbvr_auto.dbvr_format import STAGE_RANDOM, VALID_GAME_ENVS, DBVRPackage
from dbvr_auto.pipeline import ConversionConfig, format_modio_info, run_batch

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NIRVANA_ZIP = (
    REPO_ROOT / "Sample" / "Nirvana - Smells Like Teen Spirit (metalli3212, highfine).zip"
)


def _gen_wav(ffmpeg: Path, out: Path, freq: int, dur: float = 4.0) -> None:
    subprocess.run(
        [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={dur}:sample_rate=44100",
            "-ac",
            "2",
            str(out),
        ],
        check=True,
    )


def _make_multistem_rb_midi_zip(ffmpeg: Path, zip_path: Path, tmp_dir: Path) -> None:
    song_dir = tmp_dir / "src_multistem"
    song_dir.mkdir(parents=True)
    (song_dir / "song.ini").write_text(
        "[song]\n"
        "name = Test <color=#ff0000>Multistem</color>\n"
        "artist = Demo Band\n"
        "genre = Metal\n"
        "charter = AutoTester\n"
        "preview_start_time = 1000\n",
        encoding="utf-8",
    )
    _gen_wav(ffmpeg, song_dir / "guitar.wav", 440, 5.0)
    _gen_wav(ffmpeg, song_dir / "bass.wav", 110, 5.0)
    _gen_wav(ffmpeg, song_dir / "drums_1.wav", 70, 5.0)
    _gen_wav(ffmpeg, song_dir / "drums_2.wav", 200, 5.0)

    mid = mido.MidiFile(type=1, ticks_per_beat=480)
    t0 = mido.MidiTrack(
        [
            mido.MetaMessage("set_tempo", tempo=500_000, time=0),
            mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0),
            mido.MetaMessage("end_of_track", time=0),
        ]
    )
    # Build PART DRUMS with Hard (84..88) and Expert (96..100) + raw 0xFF Phase Shift sysex patch
    t1 = mido.MidiTrack(
        [
            mido.MetaMessage("track_name", name="PART DRUMS", time=0),
            # Placeholder sysex with 0x7F that we patch to raw 0xFF in the saved binary
            mido.Message("sysex", data=[0x50, 0x53, 0x00, 0x00, 0x7F, 0x05, 0x01], time=0),
            mido.Message("note_on", note=84, velocity=100, time=0),   # Hard Kick
            mido.Message("note_on", note=96, velocity=100, time=0),   # Expert Kick
            mido.Message("note_on", note=98, velocity=100, time=0),   # Expert Open Hi-Hat
            mido.Message("note_off", note=84, velocity=0, time=120),
            mido.Message("note_off", note=96, velocity=0, time=0),
            mido.Message("note_off", note=98, velocity=0, time=0),
            mido.Message("sysex", data=[0x50, 0x53, 0x00, 0x00, 0x7F, 0x05, 0x00], time=0),
            mido.Message("note_on", note=100, velocity=100, time=360),  # Expert Low Tom (112)
            mido.Message("note_on", note=112, velocity=100, time=0),
            mido.Message("note_off", note=100, velocity=0, time=120),
            mido.Message("note_off", note=112, velocity=0, time=0),
            mido.MetaMessage("end_of_track", time=0),
        ]
    )
    mid.tracks.extend([t0, t1])
    mid_path = song_dir / "notes.mid"
    mid.save(mid_path)
    # Patch sysex diff byte from 0x7F to raw 0xFF to simulate real Phase Shift exports
    raw_mid = mid_path.read_bytes().replace(
        bytes([0x50, 0x53, 0x00, 0x00, 0x7F, 0x05]),
        bytes([0x50, 0x53, 0x00, 0x00, 0xFF, 0x05]),
    )
    mid_path.write_bytes(raw_mid)

    with zipfile.ZipFile(zip_path, "w") as zf:
        for f in song_dir.iterdir():
            zf.write(f, arcname=f"Demo Band - Test Multistem/{f.name}")


@pytest.mark.skipif(not SAMPLE_NIRVANA_ZIP.exists(), reason="Sample Nirvana zip not present")
def test_end_to_end_nirvana_zip_multistem_and_skips(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    input_dir = tmp_path / "input"
    output = tmp_path / "output"
    input_dir.mkdir()

    # 1. Real Chorus Encore .zip (Nirvana .opus + .chart + album.jpg)
    shutil.copy2(SAMPLE_NIRVANA_ZIP, input_dir / SAMPLE_NIRVANA_ZIP.name)

    # 2. Multi-stem RB MIDI .zip (isolated drums + raw 0xFF Phase Shift sysex + 2 diffs + no art)
    _make_multistem_rb_midi_zip(ffmpeg, input_dir / "multistem_demo.zip", tmp_path)

    # 3. Fake .rb3con (should be cleanly skipped because Onyx is not installed)
    (input_dir / "rhythmverse_song.rb3con").write_bytes(b"CON " + b"\x00" * 64)

    # 4. Guitar-only folder (should be cleanly skipped - no drums)
    guitar_only = input_dir / "Guitar Only Song"
    guitar_only.mkdir()
    (guitar_only / "notes.chart").write_text(
        "[Song]\n{\n  Resolution = 192\n}\n[SyncTrack]\n{\n  0 = B 120000\n}\n[ExpertSingle]\n{\n  0 = N 0 0\n}\n",
        encoding="utf-8",
    )

    # 5. Corrupt zip (should be cleanly skipped)
    (input_dir / "broken.zip").write_bytes(b"not a zip file")

    cfg = ConversionConfig(
        input_dir=input_dir,
        output_dir=output,
        environment="Synthwave",
        song_id_prefix="TEST",
    )
    report = run_batch(cfg, verbose=False)

    assert len(report.succeeded) == 2
    assert len(report.skipped) == 3

    skipped_map = {s.source_label: s.reason for s in report.skipped}
    assert "Onyx" in skipped_map["rhythmverse_song.rb3con"]
    assert "no drum" in skipped_map["Guitar Only Song"].lower()
    assert "zip" in skipped_map["broken.zip"].lower()

    # Inspect Nirvana output .dbvr (default auto_difficulties=True -> all 4 selectable diffs!)
    by_title = {s.title: s for s in report.succeeded}
    nirv = by_title["Smells Like Teen Spirit"]
    assert nirv.artist == "Nirvana"
    assert nirv.native_difficulties == ["expert"]
    assert nirv.generated_difficulties == ["easy", "medium", "hard"]
    assert nirv.cloned_slots == {}
    pkg_n = DBVRPackage.read(nirv.output_path)
    assert pkg_n.metadata.has_drumless is False
    assert pkg_n.metadata.has_difficulties is True
    assert pkg_n.metadata.environment == "Synthwave01"
    emap_n = pkg_n.entry_map()
    assert emap_n["full_mix.ogg"][:4] == b"OggS"
    assert emap_n["preview.ogg"][:4] == b"OggS"
    assert set(pkg_n.metadata.manifest_filenames()) == {
        "preview.ogg",
        "cover.png",
        "full_mix.ogg",
        "notes_easy.mid",
        "notes_medium.mid",
        "notes_hard.mid",
        "notes_expert.mid",
    }
    with Image.open(io.BytesIO(emap_n["cover.png"])) as im:
        assert im.size == (600, 600) and im.format == "PNG"

    # Verify Nirvana mod.io upload folder (per-song folder, zipped .dbvr, untouched source album.jpg, modio_info.txt)
    assert nirv.modio_dir == output / "Nirvana - Smells Like Teen Spirit"
    assert nirv.output_path.parent == nirv.modio_dir
    assert nirv.modio_zip_path is not None and nirv.modio_zip_path.is_file()
    with zipfile.ZipFile(nirv.modio_zip_path, "r") as zf:
        assert zf.namelist() == [nirv.output_path.name]
        assert zf.read(nirv.output_path.name) == nirv.output_path.read_bytes()
    # Original album.jpg preserved byte-for-byte from source archive (not forced to 600x600 PNG)
    assert nirv.modio_cover_path is not None and nirv.modio_cover_path.name.lower() == "album.jpg"
    with zipfile.ZipFile(SAMPLE_NIRVANA_ZIP, "r") as src_zf:
        src_art_entry = next(i for i in src_zf.infolist() if i.filename.lower().endswith("album.jpg"))
        assert nirv.modio_cover_path.read_bytes() == src_zf.read(src_art_entry)
    assert nirv.modio_info_path is not None and nirv.modio_info_path.name == "modio_info.txt"
    assert nirv.modio_info_path.read_text(encoding="utf-8") == (
        "Name:\n"
        "Nirvana - Smells Like Teen Spirit\n\n"
        "Summary:\n"
        "Nirvana - Smells Like Teen Spirit | Difficulty: - Easy - Medium - Hard - Expert\n"
    )

    # Inspect Multi-stem RB MIDI output .dbvr (auto-generates easy & medium from native hard)
    ms = by_title["Test Multistem"]
    assert ms.artist == "Demo Band"
    assert ms.modio_dir == output / "Demo Band - Test Multistem"
    # Source had no album art -> fallback cover.png written into mod.io folder
    assert ms.modio_cover_path is not None and ms.modio_cover_path.name == "cover.png"
    assert ms.modio_cover_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert ms.native_difficulties == ["hard", "expert"]
    assert ms.generated_difficulties == ["easy", "medium"]
    assert ms.cloned_slots == {}
    pkg_m = DBVRPackage.read(ms.output_path)
    assert pkg_m.metadata.has_drumless is True
    assert pkg_m.metadata.has_difficulties is True
    emap_m = pkg_m.entry_map()
    assert "drumless.ogg" in emap_m and "drums.ogg" in emap_m
    assert set(pkg_m.metadata.manifest_filenames()) == {
        "preview.ogg",
        "cover.png",
        "drumless.ogg",
        "drums.ogg",
        "notes_easy.mid",
        "notes_medium.mid",
        "notes_hard.mid",
        "notes_expert.mid",
    }
    # Verify Open Hi-Hat (55) from raw 0xFF Phase Shift sysex and Low Tom (65) from marker 112
    ex_mid = mido.MidiFile(file=io.BytesIO(emap_m["notes_expert.mid"]))
    ex_notes = {m.note for m in ex_mid.tracks[1] if m.type == "note_on" and m.velocity > 0}
    assert ex_notes == {36, 55, 65}

    # Verify auto_difficulties=False packs Nirvana as single-difficulty Expert and updates modio_info.txt
    output_no_auto = tmp_path / "output_no_auto"
    cfg_no_auto = ConversionConfig(
        input_dir=input_dir,
        output_dir=output_no_auto,
        environment="Studio",
        song_id_prefix="TEST",
        auto_difficulties=False,
    )
    rep_no_auto = run_batch(cfg_no_auto, verbose=False)
    nirv_single = {s.title: s for s in rep_no_auto.succeeded}["Smells Like Teen Spirit"]
    pkg_single = DBVRPackage.read(nirv_single.output_path)
    assert pkg_single.metadata.has_difficulties is False
    assert pkg_single.metadata.difficulty == 3
    assert nirv_single.generated_difficulties == []
    assert nirv_single.modio_info_path is not None
    assert nirv_single.modio_info_path.read_text(encoding="utf-8") == (
        "Name:\n"
        "Nirvana - Smells Like Teen Spirit\n\n"
        "Summary:\n"
        "Nirvana - Smells Like Teen Spirit | Difficulty: - Expert\n"
    )

    # Verify modio_pack=False writes flat .dbvr files with no subfolders or mod.io companions
    output_flat = tmp_path / "output_flat"
    cfg_flat = ConversionConfig(
        input_dir=input_dir,
        output_dir=output_flat,
        environment="Studio",
        song_id_prefix="TEST",
        modio_pack=False,
    )
    rep_flat = run_batch(cfg_flat, verbose=False)
    nirv_flat = {s.title: s for s in rep_flat.succeeded}["Smells Like Teen Spirit"]
    assert nirv_flat.modio_dir is None
    assert nirv_flat.modio_zip_path is None
    assert nirv_flat.output_path.parent == output_flat
    assert list(output_flat.glob("*.zip")) == []
    assert [p for p in output_flat.iterdir() if p.is_dir()] == []


def test_modio_info_format_and_folder_collision(tmp_path: Path):
    txt = format_modio_info("blink-182", "Adam's Song", ["easy", "medium", "hard", "expert"])
    assert txt == (
        "Name:\n"
        "blink-182 - Adam's Song\n\n"
        "Summary:\n"
        "blink-182 - Adam's Song | Difficulty: - Easy - Medium - Hard - Expert\n"
    )

    # Two distinct charters of the same Artist - Title should get separate folders without clobbering
    ffmpeg = find_ffmpeg()
    input_dir = tmp_path / "in_collide"
    output_dir = tmp_path / "out_collide"
    input_dir.mkdir()
    for idx, charter in enumerate(("CharterOne", "CharterTwo"), 1):
        sdir = input_dir / f"song_{idx}"
        sdir.mkdir()
        (sdir / "song.ini").write_text(
            f"[song]\nname = Adam's Song\nartist = blink-182\ncharter = {charter}\n",
            encoding="utf-8",
        )
        _gen_wav(ffmpeg, sdir / "song.wav", 330, 3.0)
        # Non-square PNG art preserved untouched
        Image.new("RGB", (512, 320), color=(30 * idx, 100, 180)).save(sdir / "album.png", format="PNG")
        (sdir / "notes.chart").write_text(
            "[Song]\n{\n  Resolution = 192\n}\n"
            "[SyncTrack]\n{\n  0 = B 120000\n}\n"
            "[ExpertDrums]\n{\n  0 = N 0 0\n  192 = N 1 0\n}\n",
            encoding="utf-8",
        )

    rep = run_batch(ConversionConfig(input_dir=input_dir, output_dir=output_dir), verbose=False)
    assert len(rep.succeeded) == 2
    folders = {s.modio_dir.name for s in rep.succeeded if s.modio_dir is not None}
    assert len(folders) == 2
    assert "blink-182 - Adam's Song" in folders
    for s in rep.succeeded:
        assert s.modio_cover_path is not None and s.modio_cover_path.name == "album.png"
        with Image.open(s.modio_cover_path) as raw_art:
            assert raw_art.size == (512, 320)  # Original resolution kept untouched!


def test_random_stage_and_per_song_stage_overrides(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    input_dir = tmp_path / "in_stages"
    input_dir.mkdir()

    song_dirs: dict[str, Path] = {}
    for idx in (1, 2, 3):
        sdir = input_dir / f"song_{idx}"
        sdir.mkdir()
        (sdir / "song.ini").write_text(
            f"[song]\nname = Track {idx}\nartist = Stage Band\ncharter = Tester\n",
            encoding="utf-8",
        )
        _gen_wav(ffmpeg, sdir / "song.wav", 220 + idx * 50, 2.5)
        (sdir / "notes.chart").write_text(
            "[Song]\n{\n  Resolution = 192\n}\n"
            "[SyncTrack]\n{\n  0 = B 120000\n}\n"
            "[ExpertDrums]\n{\n  0 = N 0 0\n  192 = N 1 0\n}\n",
            encoding="utf-8",
        )
        song_dirs[f"Track {idx}"] = sdir

    # Case 1: Global Random + explicit per-song override for Track 2 -> Hell
    out_rand = tmp_path / "out_rand"
    rep_rand = run_batch(
        ConversionConfig(
            input_dir=input_dir,
            output_dir=out_rand,
            environment=STAGE_RANDOM,
            stage_overrides={str(song_dirs["Track 2"].resolve()): "Hell"},
        ),
        verbose=False,
    )
    assert len(rep_rand.succeeded) == 3
    by_t = {s.title: s for s in rep_rand.succeeded}
    assert DBVRPackage.read(by_t["Track 2"].output_path).metadata.environment == "Hell"
    assert by_t["Track 2"].environment_label == "Hell (Override)"

    env1 = DBVRPackage.read(by_t["Track 1"].output_path).metadata.environment
    env3 = DBVRPackage.read(by_t["Track 3"].output_path).metadata.environment
    assert env1 in VALID_GAME_ENVS and env3 in VALID_GAME_ENVS
    assert env1 != env3  # Shuffled bag avoids repeating stages within a small batch
    assert "(Random)" in by_t["Track 1"].environment_label
    assert "(Random)" in by_t["Track 3"].environment_label

    # Case 2: Global Studio + per-song override Track 1 -> Synthwave & Track 3 -> Random
    out_mix = tmp_path / "out_mix"
    rep_mix = run_batch(
        ConversionConfig(
            input_dir=input_dir,
            output_dir=out_mix,
            environment="Studio",
            stage_overrides={
                str(song_dirs["Track 1"].resolve()): "Synthwave",
                str(song_dirs["Track 3"].resolve()): STAGE_RANDOM,
            },
        ),
        verbose=False,
    )
    by_m = {s.title: s for s in rep_mix.succeeded}
    assert DBVRPackage.read(by_m["Track 1"].output_path).metadata.environment == "Synthwave01"
    assert DBVRPackage.read(by_m["Track 2"].output_path).metadata.environment == "RecordingStudio01"
    assert DBVRPackage.read(by_m["Track 3"].output_path).metadata.environment in VALID_GAME_ENVS
    assert "Random override" in by_m["Track 3"].environment_label
