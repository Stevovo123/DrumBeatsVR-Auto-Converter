"""Tests for the read-only metadata inspector and desktop GUI state."""

from pathlib import Path

import pytest

from dbvr_auto.gui import DrumBeatsGUI
from dbvr_auto.inspector import inspect_dbvr_file, inspect_incoming_item

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DUALITY = REPO_ROOT / "Sample" / "TEST00029_Slipknot-Duality.dbvr"
SAMPLE_NIRVANA_ZIP = (
    REPO_ROOT / "Sample" / "Nirvana - Smells Like Teen Spirit (metalli3212, highfine).zip"
)
SAMPLE_NIRVANA_DIR = (
    REPO_ROOT / "Sample" / "Nirvana - Smells Like Teen Spirit (metalli3212, highfine)"
)
OUTPUT_NIRVANA_DBVR = (
    REPO_ROOT / "output" / "AUTO44633_Nirvana-Smells Like Teen Spirit.dbvr"
)


@pytest.mark.skipif(not SAMPLE_DUALITY.exists(), reason="Sample Duality .dbvr not present")
def test_inspect_sample_single_diff_drumless_dbvr():
    s = inspect_dbvr_file(SAMPLE_DUALITY)
    assert s.kind == "dbvr"
    assert s.song_id == "TEST00029"
    assert s.title == "Duality"
    assert s.artist == "Slipknot"
    assert s.genre == "Nu-Metal"
    assert s.charter == "Rocker"
    assert s.environment == "Haunted Asylum"
    assert s.has_drumless is True
    assert s.has_difficulties is False
    assert s.single_difficulty == "expert"
    assert s.difficulty_note_counts == {"expert": 2064}
    assert s.cover_bytes is not None and s.cover_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(s.embedded_files) == 5


@pytest.mark.skipif(not OUTPUT_NIRVANA_DBVR.exists(), reason="Output Nirvana .dbvr not present")
def test_inspect_ready_4diff_nirvana_dbvr():
    s = inspect_dbvr_file(OUTPUT_NIRVANA_DBVR)
    assert s.kind == "dbvr"
    assert s.title == "Smells Like Teen Spirit"
    assert s.artist == "Nirvana"
    assert s.has_difficulties is True
    assert s.has_drumless is False
    assert s.environment == "Studio"
    assert set(s.difficulty_note_counts.keys()) == {"easy", "medium", "hard", "expert"}
    assert s.difficulty_note_counts["easy"] < s.difficulty_note_counts["medium"] < s.difficulty_note_counts["hard"] < s.difficulty_note_counts["expert"]


@pytest.mark.skipif(not SAMPLE_NIRVANA_ZIP.exists(), reason="Sample Nirvana zip not present")
def test_inspect_incoming_zip_and_folder_and_rb3con(tmp_path: Path):
    sz = inspect_incoming_item(SAMPLE_NIRVANA_ZIP)
    assert sz.kind == "zip"
    assert sz.title == "Smells Like Teen Spirit"
    assert sz.artist == "Nirvana"
    assert sz.genre == "Grunge"
    assert sz.difficulty_note_counts == {"expert": 2038}
    assert sz.has_drumless is False
    assert sz.cover_bytes is not None

    if SAMPLE_NIRVANA_DIR.exists():
        sd = inspect_incoming_item(SAMPLE_NIRVANA_DIR)
        assert sd.kind == "folder"
        assert sd.title == sz.title
        assert sd.difficulty_note_counts == sz.difficulty_note_counts

    fake_con = tmp_path / "song.rb3con"
    fake_con.write_bytes(b"CON " + b"\x00" * 32)
    sc = inspect_incoming_item(fake_con)
    assert sc.kind == "rb3con"
    assert sc.title == "song"


@pytest.mark.skipif(not SAMPLE_NIRVANA_ZIP.exists(), reason="Sample Nirvana zip not present")
def test_gui_loads_inspector_toggles_and_persists_settings(tmp_path: Path):
    import shutil
    from PySide6.QtWidgets import QApplication

    qapp = QApplication.instance() or QApplication([])

    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    out_dir.mkdir()
    shutil.copy2(SAMPLE_NIRVANA_ZIP, in_dir / SAMPLE_NIRVANA_ZIP.name)
    if OUTPUT_NIRVANA_DBVR.exists():
        # Place output .dbvr inside a per-song mod.io subfolder to verify recursive Output Library discovery
        song_sub = out_dir / "Nirvana - Smells Like Teen Spirit"
        song_sub.mkdir()
        shutil.copy2(OUTPUT_NIRVANA_DBVR, song_sub / OUTPUT_NIRVANA_DBVR.name)
        (song_sub / "modio_info.txt").write_text(
            "Name:\nNirvana - Smells Like Teen Spirit\n", encoding="utf-8"
        )

    app = DrumBeatsGUI(base_dir=tmp_path)
    try:
        qapp.processEvents()
        # All 5 toggles must be ON by default
        assert app.auto_difficulties is True
        assert app.modio_pack is True
        assert app.skip_existing is True
        assert app.archive_input is True
        assert app.auto_sync_usb is True
        assert app.sw_quick_auto_diffs.isChecked() is True
        assert app.sw_quick_modio.isChecked() is True
        assert app.cmb_quality.currentText() == "High (~192 kbps)"

        assert app.list_input.count() == 1
        assert app.lbl_insp_title.text() == "Smells Like Teen Spirit"
        assert app.lbl_insp_artist.text() == "Nirvana"

        # With auto-difficulties ON, Easy should show "Will auto-generate"
        assert "auto-generate" in app._diff_status_labels["easy"].text().lower()

        # Toggling quick switch OFF immediately syncs settings switch & updates inspector badge
        app.sw_quick_auto_diffs.setChecked(False)
        app.sw_quick_modio.setChecked(False)
        app.skip_existing = False
        app.archive_input = False
        app.auto_sync_usb = False
        qapp.processEvents()
        assert app.auto_difficulties is False
        assert app.modio_pack is False
        assert app._diff_status_labels["easy"].text() == "Not in chart"

        # Verify main-screen Stage picker includes Random & syncs with Settings + per-song override
        assert app.cmb_quick_env.findText("Random") >= 0
        app.cmb_quick_env.setCurrentText("Random")
        qapp.processEvents()
        assert app.cmb_env.currentText() == "Random"
        assert app.cmb_song_stage.itemText(0) == "Default (Random)"

        # Override individual song's stage to Synthwave via Inspector dropdown
        nirvana_in = in_dir / SAMPLE_NIRVANA_ZIP.name
        app.cmb_song_stage.setCurrentText("Synthwave")
        qapp.processEvents()
        assert app.get_song_stage_override(nirvana_in) == "Synthwave"

        # Selecting Output .dbvr populates packed 4-difficulty metadata + mod.io copy helpers
        if OUTPUT_NIRVANA_DBVR.exists():
            assert app.list_output.count() == 1
            app.select_tab(1)
            app.list_output.setCurrentRow(0)
            qapp.processEvents()
            assert "Packed" in app._diff_status_labels["easy"].text()
            assert "Packed" in app._diff_status_labels["expert"].text()
            assert app.current_modio_name() == "Nirvana - Smells Like Teen Spirit"
            assert app.current_modio_summary() == (
                "Nirvana - Smells Like Teen Spirit | Difficulty: - Easy - Medium - Hard - Expert"
            )

        # Settings persistence (keep global stage = Random and per-song override = Synthwave)
        app.save_settings()
        assert (tmp_path / "gui_settings.json").is_file()
    finally:
        app.close()
        app.deleteLater()
        qapp.processEvents()

    # Reload into a new GUI instance and verify saved settings & per-song stage override restored
    app2 = DrumBeatsGUI(base_dir=tmp_path)
    try:
        qapp.processEvents()
        assert app2.auto_difficulties is False
        assert app2.modio_pack is False
        assert app2.skip_existing is False
        assert app2.archive_input is False
        assert app2.auto_sync_usb is False
        assert app2.cmb_quick_env.currentText() == "Random"
        assert app2.cmb_env.currentText() == "Random"
        assert app2.get_song_stage_override(in_dir / SAMPLE_NIRVANA_ZIP.name) == "Synthwave"
        # Reset button reverts override back to Default
        app2.set_song_stage_override(in_dir / SAMPLE_NIRVANA_ZIP.name, None)
        assert app2.get_song_stage_override(in_dir / SAMPLE_NIRVANA_ZIP.name) is None
    finally:
        app2.close()
        app2.deleteLater()
        qapp.processEvents()
