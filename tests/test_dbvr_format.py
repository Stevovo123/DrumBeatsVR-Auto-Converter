"""Tests for DBVR v1 binary format reader/writer."""

from pathlib import Path

import pytest

from dbvr_auto.dbvr_format import (
    DBVR_ALIGNMENT,
    DBVRPackage,
    build_dbvr_package,
    default_dbvr_filename,
    generate_song_id,
    resolve_game_environment,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DBVR = REPO_ROOT / "Sample" / "TEST00029_Slipknot-Duality.dbvr"


@pytest.mark.skipif(not SAMPLE_DBVR.exists(), reason="Sample .dbvr not present")
def test_sample_dbvr_byte_exact_roundtrip():
    """Reading and re-serializing the official sample .dbvr must match byte-for-byte."""
    original_bytes = SAMPLE_DBVR.read_bytes()
    pkg = DBVRPackage.from_bytes(original_bytes)

    m = pkg.metadata
    assert m.song_id == "TEST00029"
    assert m.title == "Duality"
    assert m.artist == "Slipknot"
    assert m.genre == "Nu-Metal"
    assert m.charter == "Rocker"
    assert m.environment == "HauntedAsylum"
    assert m.has_drumless is True
    assert m.has_difficulties is False
    assert m.has_album_cover is True
    assert m.difficulty == 3  # Expert
    assert len(pkg.entries) == 5

    reserialized = pkg.to_bytes()
    assert reserialized == original_bytes


def test_single_difficulty_package_roundtrip():
    pkg, native, cloned = build_dbvr_package(
        song_id="AUTO12345",
        title="Smells Like Teen Spirit",
        artist="Nirvana",
        genre="Grunge",
        charter="TestCharter",
        environment="Studio",
        preview_audio=("preview.ogg", b"OggSpreview"),
        album_cover=("cover.png", b"\x89PNGcover"),
        song_audio=("full_mix.ogg", b"OggSfullmix"),
        drums_audio=None,
        difficulty_midis={"expert": ("notes_expert.mid", b"MThd\x00\x00\x00\x06")},
    )
    assert native == ["expert"]
    assert cloned == {}
    assert pkg.metadata.has_difficulties is False
    assert pkg.metadata.difficulty == 3
    assert pkg.metadata.has_drumless is False
    assert pkg.metadata.environment == "RecordingStudio01"

    raw = pkg.to_bytes()
    parsed = DBVRPackage.from_bytes(raw)
    assert parsed.to_bytes() == raw
    assert parsed.metadata.notes_filename == "notes_expert.mid"


def test_partial_difficulties_fills_all_four_slots():
    pkg, native, cloned = build_dbvr_package(
        song_id="AUTO99999",
        title="Multi Diff",
        artist="Band",
        genre="Rock",
        charter="Charter",
        environment="Synthwave",
        preview_audio=("preview.ogg", b"OggSp"),
        album_cover=("cover.png", b"\x89PNGc"),
        song_audio=("drumless.ogg", b"OggSdless"),
        drums_audio=("drums.ogg", b"OggSdrums"),
        difficulty_midis={
            "hard": ("notes_hard.mid", b"MThdHARD"),
            "expert": ("notes_expert.mid", b"MThdEXPERT"),
        },
    )
    assert native == ["hard", "expert"]
    assert cloned == {"easy": "hard", "medium": "hard"}
    assert pkg.metadata.has_difficulties is True
    assert pkg.metadata.has_drumless is True
    assert pkg.metadata.environment == "Synthwave01"
    assert len(pkg.entries) == 8  # preview, art, song, drums, 4 midis

    raw = pkg.to_bytes()
    parsed = DBVRPackage.from_bytes(raw)
    assert parsed.to_bytes() == raw
    emap = parsed.entry_map()
    assert emap["notes_easy.mid"] == b"MThdHARD"
    assert emap["notes_medium.mid"] == b"MThdHARD"
    assert emap["notes_hard.mid"] == b"MThdHARD"
    assert emap["notes_expert.mid"] == b"MThdEXPERT"


def test_header_alignment_when_exact_multiple_of_32():
    # Ensure exact 32-byte header doesn't add 32 extra 0xDB bytes (matches Form1.PadTo32)
    for pad_len in range(1, 35):
        pkg, _, _ = build_dbvr_package(
            song_id="A" * pad_len,
            title="T",
            artist="B",
            genre="G",
            charter="C",
            environment="Hell",
            preview_audio=("p.ogg", b"123"),
            album_cover=("a.png", b"456"),
            song_audio=("s.ogg", b"789"),
            drums_audio=None,
            difficulty_midis={"easy": ("e.mid", b"000")},
        )
        raw = pkg.to_bytes()
        parsed = DBVRPackage.from_bytes(raw)
        assert parsed.to_bytes() == raw
        # Verify payload start is 32-byte aligned
        payload_start = raw.find(b"p.ogg\x00\x03\x00\x00\x00123")
        assert payload_start % DBVR_ALIGNMENT == 0


def test_helpers():
    assert resolve_game_environment("Haunted Asylum") == "HauntedAsylum"
    assert resolve_game_environment("arctic") == "LVL_Arctic_artonly"
    assert resolve_game_environment("RecordingStudio01") == "RecordingStudio01"
    sid1 = generate_song_id("Nirvana", "Smells Like Teen Spirit", "charter")
    sid2 = generate_song_id("nirvana", "smells like teen spirit", "charter")
    assert sid1 == sid2 and sid1.startswith("AUTO") and len(sid1) == 9
    assert default_dbvr_filename("AUTO00001", "AC/DC", "Back: In Black?") == "AUTO00001_ACDC-Back In Black.dbvr"
