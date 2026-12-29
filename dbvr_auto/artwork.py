"""Album cover discovery, PNG conversion, and fallback cover generation."""

from __future__ import annotations

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COVER_SIZE = 600
# Ordered by preference; avoids grabbing widescreen `background.jpg` unless nothing else exists
PREFERRED_ART_NAMES = (
    "album.png",
    "album.jpg",
    "album.jpeg",
    "album.webp",
    "cover.png",
    "cover.jpg",
    "cover.jpeg",
    "cover.webp",
    "label.png",
    "label.jpg",
    "label.jpeg",
    "image.png",
    "image.jpg",
)


def find_album_art(song_dir: Path) -> Path | None:
    """Find best album cover image in a song folder (case-insensitive)."""
    files_by_lower = {
        p.name.lower(): p for p in song_dir.iterdir() if p.is_file()
    }
    for candidate in PREFERRED_ART_NAMES:
        if candidate in files_by_lower:
            return files_by_lower[candidate]
    return None


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def generate_fallback_cover_png(title: str, artist: str, size: int = COVER_SIZE) -> bytes:
    """Generate a clean 600x600 RGB PNG fallback cover when a song has no artwork."""
    img = Image.new("RGB", (size, size), color=(22, 26, 38))
    draw = ImageDraw.Draw(img)

    # Subtle vertical gradient
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(20 + 38 * t)
        g = int(24 + 18 * t)
        b = int(42 + 44 * (1.0 - t))
        draw.line([(0, y), (size, y)], fill=(r, g, b))

    # Accent border
    pad = 28
    draw.rectangle([pad, pad, size - pad, size - pad], outline=(235, 94, 40), width=4)

    font_artist = _load_font(34)
    font_title = _load_font(46)
    font_badge = _load_font(22)

    title_lines = textwrap.wrap(title or "Unknown Song", width=18)[:3]
    artist_lines = textwrap.wrap(artist or "Unknown Artist", width=24)[:2]

    y_cursor = int(size * 0.28)
    for line in artist_lines:
        bbox = draw.textbbox((0, 0), line, font=font_artist)
        w = bbox[2] - bbox[0]
        draw.text(((size - w) / 2, y_cursor), line, fill=(235, 160, 100), font=font_artist)
        y_cursor += 46

    y_cursor += 24
    for line in title_lines:
        bbox = draw.textbbox((0, 0), line, font=font_title)
        w = bbox[2] - bbox[0]
        draw.text(((size - w) / 2, y_cursor), line, fill=(245, 245, 250), font=font_title)
        y_cursor += 58

    badge = "DRUMBEATS VR CUSTOM"
    bbox = draw.textbbox((0, 0), badge, font=font_badge)
    w = bbox[2] - bbox[0]
    draw.text(((size - w) / 2, size - 78), badge, fill=(140, 155, 185), font=font_badge)

    bio = io.BytesIO()
    img.save(bio, format="PNG", optimize=True)
    return bio.getvalue()


def prepare_cover_png(
    song_dir: Path,
    *,
    title: str,
    artist: str,
    size: int = COVER_SIZE,
) -> tuple[bytes, str]:
    """Load & convert album art to a square 600x600 RGB PNG, or generate a fallback.

    Returns (png_bytes, source_description).
    """
    art_path = find_album_art(song_dir)
    if art_path is None:
        return generate_fallback_cover_png(title, artist, size=size), "generated fallback PNG"

    try:
        with Image.open(art_path) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w != h:
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                im = im.crop((left, top, left + side, top + side))
            if im.size != (size, size):
                im = im.resize((size, size), Image.Resampling.LANCZOS)
            bio = io.BytesIO()
            im.save(bio, format="PNG", optimize=True)
            return bio.getvalue(), f"{art_path.name} -> {size}x{size} PNG"
    except Exception:
        return generate_fallback_cover_png(title, artist, size=size), f"fallback PNG ({art_path.name} unreadable)"
