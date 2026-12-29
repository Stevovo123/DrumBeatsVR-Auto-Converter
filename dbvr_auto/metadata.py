"""Metadata parser for Clone Hero / Rock Band `song.ini` and fallback naming."""

from __future__ import annotations

import configparser
import re
from pathlib import Path

from dbvr_auto.models import SongMetadata

_TAG_RE = re.compile(r"</?(?:color|size|b|i|u|s|sup|sub|mark|voffset|mspace|sprite)[^>]*>", re.IGNORECASE)


def strip_rich_tags(text: str) -> str:
    """Remove Unity/Clone Hero rich-text markup tags like <color=#fff>...</color>."""
    cleaned = _TAG_RE.sub("", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_int(val: str | None) -> int | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return int(round(float(s)))
    except ValueError:
        return None


def _parse_bool(val: str | None) -> bool | None:
    if val is None:
        return None
    s = val.strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return None


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_song_ini(
    ini_path: Path | None,
    fallback_folder_name: str = "",
    chart_meta: dict[str, str] | None = None,
) -> SongMetadata:
    """Parse `song.ini` with fallback to `.chart` [Song] tags and folder name."""
    values: dict[str, str] = {}

    if ini_path and ini_path.is_file():
        text = _decode_text(ini_path.read_bytes())
        stripped = text.lstrip()
        if not stripped.startswith("["):
            text = "[song]\n" + text

        parser = configparser.RawConfigParser(interpolation=None, strict=False)
        parser.optionxform = str.lower  # type: ignore[assignment]
        try:
            parser.read_string(text)
            for section in parser.sections():
                if section.strip().lower() == "song":
                    for k, v in parser.items(section):
                        values[k.strip().lower()] = v.strip()
                    break
            if not values and parser.sections():
                for k, v in parser.items(parser.sections()[0]):
                    values[k.strip().lower()] = v.strip()
        except configparser.Error:
            # Fallback line-by-line key=value parser for malformed song.ini files
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith(("#", ";", "[")):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    values[k.strip().lower()] = v.strip()

    cm = {k.lower(): v for k, v in (chart_meta or {}).items()}

    # Parse "Artist - Title (Charter)" fallback from folder/archive name
    fb_artist, fb_title, fb_charter = "", "", ""
    if fallback_folder_name:
        name_clean = fallback_folder_name.strip()
        m_ch = re.search(r"\(([^()]+)\)\s*$", name_clean)
        if m_ch:
            fb_charter = m_ch.group(1).strip()
            name_clean = name_clean[: m_ch.start()].strip()
        if " - " in name_clean:
            fb_artist, fb_title = [p.strip() for p in name_clean.split(" - ", 1)]
        else:
            fb_title = name_clean

    title = strip_rich_tags(values.get("name") or cm.get("name") or fb_title) or "Unknown Song"
    artist = strip_rich_tags(values.get("artist") or cm.get("artist") or fb_artist) or "Unknown Artist"
    album = strip_rich_tags(values.get("album") or cm.get("album") or "")
    genre = strip_rich_tags(values.get("genre") or cm.get("genre") or "Rock") or "Rock"
    charter = (
        strip_rich_tags(
            values.get("charter")
            or values.get("frets")
            or cm.get("charter")
            or fb_charter
        )
        or "Unknown"
    )
    year = strip_rich_tags(values.get("year") or cm.get("year") or "").lstrip(", ").strip()

    delay_ms = _parse_int(values.get("delay")) or 0
    preview_raw = _parse_int(values.get("preview_start_time"))
    preview_start_ms = preview_raw if (preview_raw is not None and preview_raw >= 0) else None
    song_length_ms = _parse_int(values.get("song_length"))

    five_lane = _parse_bool(values.get("five_lane_drums")) or False
    pro_drums = _parse_bool(values.get("pro_drums"))
    diff_drums = _parse_int(values.get("diff_drums_real"))
    if diff_drums is None:
        diff_drums = _parse_int(values.get("diff_drums"))

    return SongMetadata(
        title=title,
        artist=artist,
        album=album,
        genre=genre,
        charter=charter,
        year=year,
        delay_ms=delay_ms,
        preview_start_ms=preview_start_ms,
        song_length_ms=song_length_ms,
        five_lane_drums=five_lane,
        pro_drums=pro_drums,
        diff_drums=diff_drums,
    )
