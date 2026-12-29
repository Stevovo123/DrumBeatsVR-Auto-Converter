"""Modern Qt 6 (PySide6) desktop GUI for DrumBeats VR Auto Converter (PSVR2)."""

from __future__ import annotations

import ctypes
import html
import io
import json
import os
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

from PIL import Image
from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QObject,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from dbvr_auto.audio import find_ffmpeg
from dbvr_auto.dbvr_format import (
    DIFFICULTY_ORDER,
    ENV_TO_GAME_ENV,
    STAGE_RANDOM,
    UNIQUE_STAGE_NAMES,
)
from dbvr_auto.inspector import (
    FileMetadataSummary,
    inspect_dbvr_file,
    inspect_incoming_item,
)
from dbvr_auto.pipeline import ConversionConfig, run_batch
from dbvr_auto.unpacker import find_onyx_cli, is_stfs_con_file
from dbvr_auto.usb_sync import (
    discover_output_dbvr_files,
    list_removable_drives,
    sync_to_usb,
)


def get_app_base_dir() -> Path:
    """Return writable app directory (folder containing .exe when frozen, else repo root)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_resource_dir() -> Path:
    """Return read-only bundled assets directory (_MEIPASS when frozen, else repo root)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


BASE_DIR = get_app_base_dir()

# Refined studio-dark color system
BG_CANVAS = "#0B0E14"
BG_SURFACE = "#131823"
BG_ELEVATED = "#182030"
BG_RECESSED = "#0E121B"
BG_HOVER = "#1C2538"
BORDER_SUBTLE = "#1E2738"
BORDER_STRONG = "#2C3952"

FG_PRIMARY = "#F8FAFC"
FG_SECONDARY = "#94A3B8"
FG_MUTED = "#64748B"

ACCENT = "#EA580C"
ACCENT_HOVER = "#F97316"
USB_BLUE = "#0284C7"
USB_BLUE_HOVER = "#0EA5E9"
SUCCESS = "#22C55E"
WARNING = "#F59E0B"
ERROR = "#EF4444"

BLUE_CYMBAL_CHOICES: list[tuple[str, str]] = [
    ("Auto (Ride / Left Crash)", "auto"),
    ("Always Ride", "ride"),
    ("Always Left Cymbal", "left"),
]
BLUE_LABEL_TO_MODE = {label: mode for label, mode in BLUE_CYMBAL_CHOICES}
BLUE_MODE_TO_LABEL = {mode: label for label, mode in BLUE_CYMBAL_CHOICES}

QUALITY_CHOICES: list[tuple[str, int]] = [
    ("Compact (~96 kbps)", 2),
    ("Standard (~128 kbps)", 4),
    ("High (~192 kbps)", 6),
    ("Ultra (~256 kbps)", 8),
]
QUALITY_LABEL_TO_INT = {label: q for label, q in QUALITY_CHOICES}
QUALITY_INT_TO_LABEL = {q: label for label, q in QUALITY_CHOICES}

FORMAT_FRIENDLY: dict[str, str] = {
    "chart": "Clone Hero (.chart)",
    "midi": "Rock Band / Clone Hero (.mid)",
    "DBVR v1": "DrumBeats VR (.dbvr)",
}

DIFF_LABELS = {"easy": "Easy", "medium": "Medium", "hard": "Hard", "expert": "Expert"}
STAGE_CHOICES: tuple[str, ...] = (STAGE_RANDOM, *UNIQUE_STAGE_NAMES)
AUTO_USB_LABEL = "Auto-detect removable USB drive"
ONYX_RELEASES_URL = "https://github.com/mtolly/onyx/releases"


APP_STYLESHEET = f"""
* {{
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    outline: none;
}}

QMainWindow, QDialog {{
    background-color: {BG_CANVAS};
    color: {FG_PRIMARY};
}}

QWidget {{
    color: {FG_PRIMARY};
}}

QFrame#HeaderBar {{
    background-color: {BG_CANVAS};
    border-bottom: 1px solid {BORDER_SUBTLE};
}}

QFrame#SegmentedNav {{
    background-color: {BG_RECESSED};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
}}

QPushButton#NavTab {{
    background-color: transparent;
    color: {FG_SECONDARY};
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 12.5px;
    font-weight: 600;
}}
QPushButton#NavTab:hover {{
    color: {FG_PRIMARY};
    background-color: rgba(255, 255, 255, 10);
}}
QPushButton#NavTab[active="true"] {{
    background-color: {BG_ELEVATED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_STRONG};
}}

QFrame#Card {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 12px;
}}

QFrame#QuickStrip {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
}}

QFrame#RecessedBox {{
    background-color: {BG_RECESSED};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
}}

QFrame#DropZone {{
    background-color: {BG_RECESSED};
    border: 1.5px dashed {BORDER_STRONG};
    border-radius: 12px;
}}
QFrame#DropZone[dragOver="true"] {{
    background-color: #1A1412;
    border: 1.5px dashed {ACCENT_HOVER};
}}

QFrame#FooterDock {{
    background-color: #0E131D;
    border-top: 1px solid {BORDER_SUBTLE};
}}

QFrame#LogDrawer {{
    background-color: #090C12;
    border-top: 1px solid {BORDER_SUBTLE};
}}

QFrame#SeparatorV {{
    background-color: {BORDER_SUBTLE};
    max-width: 1px;
    min-width: 1px;
}}

QFrame#SeparatorH {{
    background-color: {BORDER_SUBTLE};
    max-height: 1px;
    min-height: 1px;
}}

QLabel#AppTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {FG_PRIMARY};
}}
QLabel#AppSubtitle {{
    font-size: 11px;
    color: {FG_MUTED};
}}
QLabel#SectionTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {FG_PRIMARY};
}}
QLabel#SectionHint {{
    font-size: 11px;
    color: {FG_MUTED};
}}
QLabel#FieldLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {FG_SECONDARY};
}}
QLabel#SettingTitle {{
    font-size: 12.5px;
    font-weight: 600;
    color: {FG_PRIMARY};
}}
QLabel#SettingDesc {{
    font-size: 11px;
    color: {FG_MUTED};
}}
QLabel#MetaKey {{
    font-size: 11.5px;
    color: {FG_MUTED};
}}
QLabel#MetaVal {{
    font-size: 12px;
    color: {FG_PRIMARY};
}}
QLabel#InspTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {FG_PRIMARY};
}}
QLabel#InspArtist {{
    font-size: 12.5px;
    color: {FG_SECONDARY};
}}
QLabel#WarnText {{
    font-size: 11px;
    font-weight: 600;
    color: {WARNING};
}}

QPushButton {{
    background-color: {BG_ELEVATED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: #222D44;
    border-color: #3A4B6C;
}}
QPushButton:pressed {{
    background-color: #182133;
}}
QPushButton:disabled {{
    background-color: #131823;
    color: #475569;
    border-color: #1B2333;
}}

QPushButton#PrimaryBtn {{
    background-color: {ACCENT};
    color: #FFFFFF;
    border: none;
    border-radius: 9px;
    padding: 8px 20px;
    font-size: 13px;
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: {ACCENT_HOVER};
}}
QPushButton#PrimaryBtn:pressed {{
    background-color: #C2410C;
}}
QPushButton#PrimaryBtn:disabled {{
    background-color: #3D2419;
    color: #9A7B6D;
}}

QPushButton#UsbBtn {{
    background-color: {USB_BLUE};
    color: #FFFFFF;
    border: none;
    border-radius: 9px;
    padding: 8px 18px;
    font-size: 12.5px;
    font-weight: 700;
}}
QPushButton#UsbBtn:hover {{
    background-color: {USB_BLUE_HOVER};
}}
QPushButton#UsbBtn:pressed {{
    background-color: #0369A1;
}}
QPushButton#UsbBtn:disabled {{
    background-color: #143247;
    color: #678CA3;
}}

QPushButton#AccentOutlineBtn {{
    background-color: rgba(234, 88, 12, 24);
    color: #FDBA74;
    border: 1px solid rgba(234, 88, 12, 110);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#AccentOutlineBtn:hover {{
    background-color: rgba(234, 88, 12, 48);
    color: #FFFFFF;
    border-color: {ACCENT_HOVER};
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    color: {FG_SECONDARY};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#GhostBtn:hover {{
    background-color: {BG_ELEVATED};
    color: {FG_PRIMARY};
    border-color: {BORDER_SUBTLE};
}}

QPushButton#DangerGhostBtn {{
    background-color: transparent;
    color: #F87171;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#DangerGhostBtn:hover {{
    background-color: rgba(239, 68, 68, 30);
    border-color: rgba(239, 68, 68, 100);
    color: #FCA5A5;
}}

QPushButton#CopyBtn {{
    background-color: {BG_RECESSED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}
QPushButton#CopyBtn:hover {{
    background-color: {BG_HOVER};
    border-color: {ACCENT_HOVER};
    color: #FFFFFF;
}}
QPushButton#CopyBtn[copied="true"] {{
    background-color: #112B1E;
    border-color: #22C55E;
    color: #4ADE80;
}}

QPushButton#StatusPill {{
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#StatusPill[state="ok"] {{
    background-color: #0F291E;
    color: #4ADE80;
    border: 1px solid #1B4D36;
}}
QPushButton#StatusPill[state="muted"] {{
    background-color: {BG_SURFACE};
    color: {FG_SECONDARY};
    border: 1px solid {BORDER_SUBTLE};
}}
QPushButton#StatusPill[state="muted"]:hover {{
    background-color: {BG_ELEVATED};
    color: {FG_PRIMARY};
    border-color: {BORDER_STRONG};
}}
QPushButton#StatusPill[state="err"] {{
    background-color: #2D1215;
    color: #F87171;
    border: 1px solid #5B2027;
}}

QLineEdit {{
    background-color: {BG_RECESSED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus {{
    border-color: {ACCENT_HOVER};
}}

QComboBox {{
    background-color: {BG_RECESSED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    padding: 5px 28px 5px 10px;
    font-size: 12px;
    min-height: 22px;
}}
QComboBox:hover {{
    border-color: {BORDER_STRONG};
}}
QComboBox:focus {{
    border-color: {ACCENT_HOVER};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
}}
QComboBox QAbstractItemView {{
    background-color: {BG_ELEVATED};
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
    outline: none;
}}

QListWidget#SongList {{
    background-color: transparent;
    border: none;
    outline: none;
}}
QListWidget#SongList::item {{
    background-color: transparent;
    border: none;
    padding: 0px;
    margin: 0px;
}}
QListWidget#SongList::item:selected {{
    background-color: transparent;
}}

QFrame#SongRow {{
    background-color: {BG_RECESSED};
    border: 1px solid transparent;
    border-radius: 10px;
}}
QFrame#SongRow:hover {{
    background-color: #161D2C;
    border-color: {BORDER_SUBTLE};
}}
QFrame#SongRow[selected="true"] {{
    background-color: #1A2336;
    border: 1px solid rgba(249, 115, 22, 165);
}}

QFrame#DiffCard {{
    background-color: {BG_RECESSED};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
}}
QFrame#DiffCard[state="packed"] {{
    background-color: #0F231A;
    border-color: #1D4A34;
}}
QFrame#DiffCard[state="autogen"] {{
    background-color: #0D1F30;
    border-color: #1A4266;
}}

QPlainTextEdit#ContentsBox {{
    background-color: {BG_RECESSED};
    color: {FG_SECONDARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    padding: 6px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
}}

QTextEdit#LogConsole {{
    background-color: #090C12;
    color: #CBD5E1;
    border: none;
    padding: 6px 12px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
}}

QProgressBar {{
    background-color: #1A2234;
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
}}
QProgressBar::chunk {{
    background-color: {ACCENT_HOVER};
    border-radius: 3px;
}}

QSplitter::handle {{
    background-color: transparent;
    width: 10px;
}}

QScrollArea {{
    background-color: {BG_CANVAS};
    border: none;
}}
QWidget#ScrollContent {{
    background-color: {BG_CANVAS};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px 0px;
}}
QScrollBar::handle:vertical {{
    background: #273248;
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3B4C6E;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    margin: 0px 2px;
}}
QScrollBar::handle:horizontal {{
    background: #273248;
    border-radius: 3px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #3B4C6E;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0px;
}}

QToolTip {{
    background-color: #1E273B;
    color: {FG_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 11.5px;
}}

QMessageBox {{
    background-color: {BG_SURFACE};
}}
"""


def _apply_win11_dark_titlebar(widget: QWidget) -> None:
    """Enable native Windows 11 dark title bar blended with the obsidian header."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        dwmapi = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win11/Win10 20H1+, 19 fallback)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        # DWMWA_CAPTION_COLOR = 35 (COLORREF 0x00BBGGRR for #0B0E14 -> 0x00140E0B)
        caption_bgr = ctypes.c_int(0x00140E0B)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
        # DWMWA_TEXT_COLOR = 36 (COLORREF for #F8FAFC -> 0x00FCFAF8)
        text_bgr = ctypes.c_int(0x00FCFAF8)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_bgr), ctypes.sizeof(text_bgr))
    except Exception:
        pass


def _fmt_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def _nearest_quality_label(q: int) -> str:
    if q in QUALITY_INT_TO_LABEL:
        return QUALITY_INT_TO_LABEL[q]
    closest = min(QUALITY_INT_TO_LABEL, key=lambda k: abs(k - q))
    return QUALITY_INT_TO_LABEL[closest]


def _make_placeholder_pixmap(size: int, radius: int = 10) -> QPixmap:
    """Draw a crisp HiDPI dark studio drum emblem placeholder."""
    dpr = 2
    px = size * dpr
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, QColor("#151C2B"))
    p.setPen(QPen(QColor("#26324A"), 1.0))
    p.drawPath(path)

    cx, cy = size / 2.0, size / 2.0
    r_outer = size * 0.27
    r_mid = size * 0.17
    r_inner = max(3.5, size * 0.08)

    p.setPen(QPen(QColor(ACCENT_HOVER), max(2.0, size * 0.038)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r_outer, r_outer)

    p.setPen(QPen(QColor(249, 115, 22, 85), 1.2))
    p.drawEllipse(QPointF(cx, cy), r_mid, r_mid)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ACCENT_HOVER))
    p.drawEllipse(QPointF(cx, cy), r_inner, r_inner)
    p.end()
    return pm


def _rounded_cover_pixmap(cover_bytes: bytes | None, size: int, radius: int = 10) -> QPixmap:
    """Load, square-crop, and clip album art bytes into a crisp HiDPI rounded QPixmap."""
    if not cover_bytes:
        return _make_placeholder_pixmap(size, radius)

    dpr = 2
    px = size * dpr
    try:
        with Image.open(io.BytesIO(cover_bytes)) as raw:
            im = raw.convert("RGBA")
            w, h = im.size
            if w != h:
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                im = im.crop((left, top, left + side, top + side))
            im = im.resize((px, px), Image.Resampling.LANCZOS)
            data = im.tobytes("raw", "RGBA")
            qimg = QImage(data, px, px, px * 4, QImage.Format.Format_RGBA8888).copy()
    except Exception:
        return _make_placeholder_pixmap(size, radius)

    src = QPixmap.fromImage(qimg)
    src.setDevicePixelRatio(dpr)

    out = QPixmap(px, px)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)

    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0.0, 0.0, float(size), float(size)), radius, radius)
    p.setClipPath(clip)
    p.drawPixmap(0, 0, src)
    p.setClipping(False)

    p.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
    border = QPainterPath()
    border.addRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), radius, radius)
    p.drawPath(border)
    p.end()
    return out


def _apply_dark_palette(app: QApplication) -> None:
    """Apply a dark base QPalette so Fusion never paints white scroll viewports or startup flashes."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG_CANVAS))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(FG_PRIMARY))
    pal.setColor(QPalette.ColorRole.Base, QColor(BG_RECESSED))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(BG_SURFACE))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(BG_ELEVATED))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(FG_PRIMARY))
    pal.setColor(QPalette.ColorRole.Text, QColor(FG_PRIMARY))
    pal.setColor(QPalette.ColorRole.Button, QColor(BG_ELEVATED))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(FG_PRIMARY))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(FG_MUTED))
    app.setPalette(pal)


def _make_pill(text: str, bg: str, fg: str, border: str = "transparent") -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setFixedHeight(22)
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    lbl.setStyleSheet(
        f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
        "border-radius: 6px; padding: 0px 8px; font-size: 10.5px; font-weight: 700;"
    )
    return lbl


class ToggleSwitch(QAbstractButton):
    """Smooth animated iOS / Windows 11 style pill toggle switch."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thumb_pos = 1.0 if checked else 0.0
        self._hovered = False
        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        super().setChecked(checked)
        self.toggled.connect(self._animate_toggle)

    def _get_thumb_pos(self) -> float:
        return self._thumb_pos

    def _set_thumb_pos(self, val: float) -> None:
        self._thumb_pos = float(val)
        self.update()

    thumbPos = Property(float, _get_thumb_pos, _set_thumb_pos)

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(checked)
        self._anim.stop()
        self._thumb_pos = 1.0 if checked else 0.0
        self.update()

    def _animate_toggle(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._thumb_pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def enterEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def paintEvent(self, _event: object) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        radius = h / 2.0

        # Track color interpolation
        if self.isChecked():
            track_color = QColor(ACCENT_HOVER if self._hovered else ACCENT)
            border_color = track_color
        else:
            track_color = QColor("#32405B" if self._hovered else "#253045")
            border_color = QColor("#435578" if self._hovered else "#32415E")

        p.setPen(QPen(border_color, 1.0))
        p.setBrush(track_color)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        # Circular thumb
        margin = 3.0
        diam = h - 2.0 * margin
        x = margin + self._thumb_pos * (w - 2.0 * margin - diam)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawEllipse(QRectF(x, margin + 0.8, diam, diam))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, margin, diam, diam))
        p.end()


class ModernComboBox(QComboBox):
    """QComboBox with a crisp vector chevron indicator."""

    def paintEvent(self, event: object) -> None:  # noqa: N802
        super().paintEvent(event)  # type: ignore[arg-type]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(FG_SECONDARY if self.isEnabled() else FG_MUTED), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx = self.width() - 14.0
        cy = self.height() / 2.0
        p.drawLine(QPointF(cx - 4.0, cy - 2.0), QPointF(cx, cy + 2.2))
        p.drawLine(QPointF(cx, cy + 2.2), QPointF(cx + 4.0, cy - 2.0))
        p.end()


class SongRowWidget(QFrame):
    """Modern elevated song row with album thumbnail, title/artist, pills, and file size."""

    def __init__(
        self,
        summary: FileMetadataSummary,
        *,
        is_output: bool,
        thumb: QPixmap,
        has_modio_pack: bool = False,
        stage_override: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SongRow")
        self.setProperty("selected", False)
        self.setFixedHeight(62)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 12, 8)
        row.setSpacing(11)

        # Mini album thumbnail
        lbl_thumb = QLabel()
        lbl_thumb.setFixedSize(44, 44)
        lbl_thumb.setPixmap(thumb)
        row.addWidget(lbl_thumb)

        # Title + subtitle
        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 1, 0, 1)
        txt_col.setSpacing(2)

        title_lbl = QLabel(summary.title or summary.path.name)
        title_lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {FG_PRIMARY};")
        title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        txt_col.addWidget(title_lbl)

        sub_parts = [summary.artist or "Unknown Artist"]
        if is_output and summary.environment:
            sub_parts.append(summary.environment)
        elif not is_output:
            fmt_short = summary.kind.upper()
            sub_parts.append(fmt_short)
        if summary.charter and summary.charter.lower() != "unknown":
            sub_parts.append(f"Chart: {summary.charter}")
        sub_lbl = QLabel("  ·  ".join(sub_parts))
        sub_lbl.setStyleSheet(f"font-size: 11px; color: {FG_SECONDARY};")
        sub_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        txt_col.addWidget(sub_lbl)

        row.addLayout(txt_col, 1)

        # Pill badges
        pills = QHBoxLayout()
        pills.setContentsMargins(0, 0, 0, 0)
        pills.setSpacing(5)

        if not is_output and stage_override:
            pills.addWidget(_make_pill(f"Stage: {stage_override}", "#1E1B3A", "#A5B4FC", "#3730A3"))

        if is_output:
            if summary.has_difficulties:
                pills.addWidget(_make_pill("E · M · H · X", "#10281D", "#4ADE80", "#1E4D36"))
            elif summary.single_difficulty:
                lbl_d = DIFF_LABELS.get(summary.single_difficulty, summary.single_difficulty)
                pills.addWidget(_make_pill(f"{lbl_d} only", "#2B1E0D", "#FBBF24", "#543A16"))
            if has_modio_pack:
                pills.addWidget(_make_pill("MOD.IO", "#2E190C", "#FB923C", "#5E3114"))
        else:
            short_codes = {"easy": "E", "medium": "M", "hard": "H", "expert": "X"}
            native = [d for d in DIFFICULTY_ORDER if d in summary.difficulty_note_counts]
            if len(native) == 4:
                pills.addWidget(_make_pill("E · M · H · X", "#10281D", "#4ADE80", "#1E4D36"))
            elif len(native) == 1:
                pills.addWidget(_make_pill(f"{DIFF_LABELS[native[0]]} only", "#2B1E0D", "#FBBF24", "#543A16"))
            elif native:
                pills.addWidget(
                    _make_pill(" · ".join(short_codes[d] for d in native), "#0E2236", "#38BDF8", "#1B4469")
                )
            elif summary.kind == "rb3con":
                pills.addWidget(_make_pill("ONYX", "#241438", "#C084FC", "#46266E"))
            else:
                pills.addWidget(_make_pill("NO DRUMS", "#2C1417", "#F87171", "#58242A"))

        if summary.has_drumless:
            pills.addWidget(_make_pill("DRUMLESS", "#0C2932", "#22D3EE", "#164E63"))

        row.addLayout(pills)

        size_lbl = QLabel(_fmt_size(summary.size_bytes))
        size_lbl.setFixedWidth(58)
        size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        size_lbl.setStyleSheet(f"font-size: 11px; color: {FG_MUTED}; font-weight: 600;")
        row.addWidget(size_lbl)

    def set_selected(self, selected: bool) -> None:
        if self.property("selected") != selected:
            self.setProperty("selected", selected)
            self.style().unpolish(self)
            self.style().polish(self)


class _WorkerSignals(QObject):
    log_line = Signal(str)
    progress = Signal(int, int, str)
    finished = Signal(str, bool, object)


class QuickGuideDialog(QDialog):
    """Refined PSVR2 setup, mod.io upload, and Onyx CLI reference dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quick Guide — DrumBeats VR Converter")
        self.resize(620, 540)
        self.setMinimumSize(520, 440)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel("Quick Guide & PSVR2 Setup")
        hdr.setObjectName("AppTitle")
        lay.addWidget(hdr)

        sub = QLabel("Convert Chorus Encore (.zip / folders) and Rhythmverse (.rb3con) drum charts to PSVR2 .dbvr.")
        sub.setObjectName("AppSubtitle")
        lay.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.viewport().setStyleSheet(f"background-color: {BG_CANVAS};")
        body = QWidget()
        body.setObjectName("ScrollContent")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 6, 0)
        body_lay.setSpacing(10)

        sections = [
            (
                "1. Add Songs (Drag & Drop Supported)",
                "Drag and drop Chorus Encore (.zip / song folders) or Rhythmverse (.rb3con) files "
                "straight onto the app window, or click '+ Add Songs'. Click any item in Input Queue "
                "to preview its cover art, stems, and native difficulties.",
            ),
            (
                "2. Automatic Difficulties",
                "Many Chorus Encore charts only include Expert drums. Leave 'Auto Difficulties' ON to "
                "musically generate playable Easy, Medium, and Hard charts while keeping any native charts untouched.",
            ),
            (
                "3. mod.io Upload Pack (Per-Song Folder)",
                "With 'mod.io Folder' ON, each converted song is saved in its own subfolder containing:\n"
                "  • The .dbvr file (used by PSVR2 USB Sync)\n"
                "  • A zipped .dbvr ready to upload directly to mod.io\n"
                "  • Your original untouched album cover image\n"
                "  • modio_info.txt with ready-to-copy Name & Summary\n"
                "You can also use the one-click 'Copy Name', 'Copy Summary', and 'Open Folder' buttons in the Inspector.",
            ),
            (
                "4. Sync to PS5 / PSVR2 USB",
                "Plug in a FAT32 or exFAT USB drive, select it in the USB bar, and click 'Sync to USB' "
                "(or leave Auto-sync ON in Settings). Only the flat .dbvr files are copied into your USB "
                "drive's root DRUMBEATSVR folder. Plug into PS5 and open Main Menu → Play → Custom.",
            ),
            (
                "5. Optional: Rhythmverse (.rb3con) Support",
                "If a Rhythmverse page offers a Clone Hero (.zip) download, use that directly.\n"
                "For .rb3con files, download 'onyx-command-line' from GitHub, unzip onyx.exe, and click "
                "the 'Onyx' status pill in the top bar (or configure it in Settings).",
            ),
        ]

        for heading, text in sections:
            card = QFrame()
            card.setObjectName("Card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 11, 14, 11)
            cl.setSpacing(4)
            h_lbl = QLabel(heading)
            h_lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 700; color: {FG_PRIMARY};")
            t_lbl = QLabel(text)
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet(f"font-size: 11.5px; color: {FG_SECONDARY}; line-height: 1.4;")
            cl.addWidget(h_lbl)
            cl.addWidget(t_lbl)
            body_lay.addWidget(card)

        body_lay.addStretch(1)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_onyx = QPushButton("Download Onyx CLI (GitHub)")
        btn_onyx.clicked.connect(lambda: webbrowser.open(ONYX_RELEASES_URL))
        btn_close = QPushButton("Close")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_onyx)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

    def showEvent(self, event: object) -> None:  # noqa: N802
        super().showEvent(event)  # type: ignore[arg-type]
        _apply_win11_dark_titlebar(self)


class DrumBeatsGUI(QMainWindow):
    """Main modern Qt 6 desktop application window."""

    def __init__(self, base_dir: Path | None = None) -> None:
        super().__init__()
        self.base_dir = (base_dir or BASE_DIR).resolve()
        self.settings_path = self.base_dir / "gui_settings.json"

        self.setWindowTitle("DrumBeats VR Auto Converter (PSVR2)")
        self._apply_window_icon()
        self.setAcceptDrops(True)

        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            win_w = min(1240, int(avail.width() * 0.90))
            win_h = min(840, int(avail.height() * 0.88))
        else:
            win_w, win_h = 1180, 780
        self.resize(win_w, win_h)
        self.setMinimumSize(980, 660)

        # Runtime state
        self._signals = _WorkerSignals()
        self._signals.log_line.connect(self._append_log)
        self._signals.progress.connect(self._on_progress)
        self._signals.finished.connect(self._on_worker_finished)

        self._worker_thread: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._inspect_cache: dict[tuple[str, float, int], FileMetadataSummary] = {}
        self._thumb_cache: dict[tuple[str, float, int], QPixmap] = {}
        self._input_summaries: list[FileMetadataSummary] = []
        self._output_summaries: list[FileMetadataSummary] = []
        self._current_summary: FileMetadataSummary | None = None
        self._usb_label_to_value: dict[str, str | None] = {AUTO_USB_LABEL: None}
        self._log_open = False
        self._active_tab = 0  # 0=Input Queue, 1=Output Library, 2=Settings
        self._has_unread_logs = False

        # Persisted settings state (ALL 5 toggles enabled by default)
        self._input_dir = str(self.base_dir / "input")
        self._output_dir = str(self.base_dir / "output")
        self._usb_selection = AUTO_USB_LABEL
        self._auto_diffs = True
        self._modio_pack = True
        self._skip_existing = True
        self._archive_input = True
        self._auto_sync_usb = True
        self._environment = "Studio"
        self._stage_overrides: dict[str, str] = {}
        self._blue_cymbal_mode = "auto"
        self._vorbis_quality = 6
        self._id_prefix = "AUTO"
        self._onyx_path = ""

        self._load_settings_values()
        self._build_ui()
        self._apply_values_to_widgets()
        self._refresh_toolchain_status()
        self.refresh_usb_drives(preserve_selection=True)
        self.refresh_all_lists()

    # ------------------------------------------------------------------ Public Properties (clean test/API access)
    @property
    def auto_difficulties(self) -> bool:
        return bool(self.sw_auto_diffs.isChecked())

    @auto_difficulties.setter
    def auto_difficulties(self, value: bool) -> None:
        self._set_auto_diffs(bool(value))

    @property
    def modio_pack(self) -> bool:
        return bool(self.sw_modio_pack.isChecked())

    @modio_pack.setter
    def modio_pack(self, value: bool) -> None:
        self._set_modio_pack(bool(value))

    @property
    def skip_existing(self) -> bool:
        return bool(self.sw_skip_existing.isChecked())

    @skip_existing.setter
    def skip_existing(self, value: bool) -> None:
        self.sw_skip_existing.setChecked(bool(value))

    @property
    def archive_input(self) -> bool:
        return bool(self.sw_archive_input.isChecked())

    @archive_input.setter
    def archive_input(self, value: bool) -> None:
        self.sw_archive_input.setChecked(bool(value))

    @property
    def auto_sync_usb(self) -> bool:
        return bool(self.sw_auto_sync_usb.isChecked())

    @auto_sync_usb.setter
    def auto_sync_usb(self, value: bool) -> None:
        self.sw_auto_sync_usb.setChecked(bool(value))

    @property
    def selected_stage(self) -> str:
        return self.cmb_quick_env.currentText() or "Studio"

    @selected_stage.setter
    def selected_stage(self, value: str) -> None:
        self._set_global_stage(value)

    @property
    def stage_overrides(self) -> dict[str, str]:
        return dict(self._stage_overrides)

    # ------------------------------------------------------------------ Window Chrome & Icon
    def showEvent(self, event: object) -> None:  # noqa: N802
        super().showEvent(event)  # type: ignore[arg-type]
        _apply_win11_dark_titlebar(self)

    def _find_asset(self, filename: str) -> Path | None:
        for base in (get_bundle_resource_dir(), self.base_dir):
            p = base / "assets" / filename
            if p.is_file():
                return p
        return None

    def _apply_window_icon(self) -> None:
        for fname in ("app_icon.ico", "app_icon.png"):
            p = self._find_asset(fname)
            if p is not None:
                self.setWindowIcon(QIcon(str(p)))
                return

    # ------------------------------------------------------------------ UI Construction
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_lay = QVBoxLayout(root)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # 1. Top Header Bar
        main_lay.addWidget(self._build_header_bar())

        # 2. Central Workspace Container
        content = QWidget()
        content_lay = QVBoxLayout(content)
        content_lay.setContentsMargins(16, 12, 16, 12)
        content_lay.setSpacing(10)

        # Compact Quick-Controls Strip (visible on Input & Output tabs)
        self.quick_strip = self._build_quick_strip()
        content_lay.addWidget(self.quick_strip)

        # Stacked main view: Index 0 = Library Split View (Input / Output), Index 1 = Settings View
        self.main_stack = QStackedWidget()
        self.main_stack.addWidget(self._build_library_split_view())
        self.main_stack.addWidget(self._build_settings_view())
        content_lay.addWidget(self.main_stack, 1)

        main_lay.addWidget(content, 1)

        # 3. Collapsible Activity Log Drawer (hidden by default for clean studio look)
        self.log_drawer = self._build_log_drawer()
        self.log_drawer.setVisible(False)
        main_lay.addWidget(self.log_drawer)

        # 4. Bottom Action Dock
        main_lay.addWidget(self._build_footer_dock())

    def _build_header_bar(self) -> QFrame:
        hdr = QFrame()
        hdr.setObjectName("HeaderBar")
        hdr.setFixedHeight(62)
        lay = QHBoxLayout(hdr)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(14)

        # App emblem + title
        logo_lbl = QLabel()
        logo_lbl.setFixedSize(36, 36)
        png = self._find_asset("app_icon.png")
        if png is not None:
            logo_lbl.setPixmap(_rounded_cover_pixmap(png.read_bytes(), 36, radius=9))
        else:
            logo_lbl.setPixmap(_make_placeholder_pixmap(36, radius=9))
        lay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        t_lbl = QLabel("DrumBeats VR Converter")
        t_lbl.setObjectName("AppTitle")
        s_lbl = QLabel("Chorus Encore & Rhythmverse → PSVR2 .dbvr")
        s_lbl.setObjectName("AppSubtitle")
        title_col.addWidget(t_lbl)
        title_col.addWidget(s_lbl)
        lay.addLayout(title_col)

        lay.addSpacing(12)

        # Segmented Navigation Pill Bar
        nav_frame = QFrame()
        nav_frame.setObjectName("SegmentedNav")
        nav_lay = QHBoxLayout(nav_frame)
        nav_lay.setContentsMargins(4, 4, 4, 4)
        nav_lay.setSpacing(3)

        self.btn_nav_input = QPushButton("Input Queue (0)")
        self.btn_nav_input.setObjectName("NavTab")
        self.btn_nav_input.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_input.clicked.connect(lambda: self.select_tab(0))

        self.btn_nav_output = QPushButton("Output Library (0)")
        self.btn_nav_output.setObjectName("NavTab")
        self.btn_nav_output.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_output.clicked.connect(lambda: self.select_tab(1))

        self.btn_nav_settings = QPushButton("Settings")
        self.btn_nav_settings.setObjectName("NavTab")
        self.btn_nav_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_settings.clicked.connect(lambda: self.select_tab(2))

        nav_lay.addWidget(self.btn_nav_input)
        nav_lay.addWidget(self.btn_nav_output)
        nav_lay.addWidget(self.btn_nav_settings)
        lay.addWidget(nav_frame)

        lay.addStretch(1)

        # Status pills + Guide button
        self.pill_ffmpeg = QPushButton("● FFmpeg Ready")
        self.pill_ffmpeg.setObjectName("StatusPill")
        self.pill_ffmpeg.setProperty("state", "ok")
        self.pill_ffmpeg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pill_ffmpeg.setToolTip("Bundled FFmpeg handles audio stem mixing, drumless tracks, and OGG conversion.")
        lay.addWidget(self.pill_ffmpeg)

        self.pill_onyx = QPushButton("○ Onyx Optional")
        self.pill_onyx.setObjectName("StatusPill")
        self.pill_onyx.setProperty("state", "muted")
        self.pill_onyx.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill_onyx.setToolTip("Click to configure onyx.exe for unpacking Rhythmverse .rb3con files.")
        self.pill_onyx.clicked.connect(self._browse_onyx)
        lay.addWidget(self.pill_onyx)

        btn_guide = QPushButton("Quick Guide")
        btn_guide.setObjectName("GhostBtn")
        btn_guide.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_guide.setToolTip("Open PSVR2 USB setup, mod.io upload tips, and Onyx CLI guide.")
        btn_guide.clicked.connect(self.show_help_dialog)
        lay.addWidget(btn_guide)

        self._update_nav_styles()
        return hdr

    def _build_quick_strip(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("QuickStrip")
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(9)

        lbl_usb = QLabel("PSVR2 USB:")
        lbl_usb.setObjectName("FieldLabel")
        lay.addWidget(lbl_usb)

        self.cmb_usb = ModernComboBox()
        self.cmb_usb.setMinimumWidth(185)
        self.cmb_usb.setToolTip("FAT32/exFAT USB drive for PS5. Sync copies only .dbvr files flat into DRUMBEATSVR.")
        self.cmb_usb.currentTextChanged.connect(self._on_usb_changed)
        lay.addWidget(self.cmb_usb, 1)

        btn_ref_usb = QPushButton("Refresh")
        btn_ref_usb.setObjectName("GhostBtn")
        btn_ref_usb.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref_usb.clicked.connect(lambda: self.refresh_usb_drives(preserve_selection=True))
        lay.addWidget(btn_ref_usb)

        btn_pick_usb = QPushButton("Pick...")
        btn_pick_usb.setObjectName("GhostBtn")
        btn_pick_usb.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pick_usb.setToolTip("Pick a USB drive or custom DRUMBEATSVR folder manually.")
        btn_pick_usb.clicked.connect(self._browse_usb_folder)
        lay.addWidget(btn_pick_usb)

        sep1 = QFrame()
        sep1.setObjectName("SeparatorV")
        sep1.setFixedHeight(22)
        lay.addWidget(sep1)

        # Global DrumBeats VR Stage selector right on main screen (includes Random!)
        lbl_stage = QLabel("Stage:")
        lbl_stage.setObjectName("FieldLabel")
        lbl_stage.setToolTip(
            "Default DrumBeats VR venue for converted songs. Pick 'Random' to assign a random stage to each song, "
            "or select an individual song in Input Queue to override its stage."
        )
        self.cmb_quick_env = ModernComboBox()
        self.cmb_quick_env.addItems(list(STAGE_CHOICES))
        self.cmb_quick_env.setFixedWidth(142)
        self.cmb_quick_env.setToolTip(lbl_stage.toolTip())
        self.cmb_quick_env.currentTextChanged.connect(self._on_quick_stage_changed)
        lay.addWidget(lbl_stage)
        lay.addWidget(self.cmb_quick_env)

        sep2 = QFrame()
        sep2.setObjectName("SeparatorV")
        sep2.setFixedHeight(22)
        lay.addWidget(sep2)

        # Quick live toggle 1: Auto Difficulties
        lbl_auto = QLabel("Auto Diffs")
        lbl_auto.setObjectName("FieldLabel")
        lbl_auto.setToolTip("Automatically generate playable Easy, Medium, and Hard charts for Expert-only songs.")
        self.sw_quick_auto_diffs = ToggleSwitch(checked=True)
        self.sw_quick_auto_diffs.setToolTip(lbl_auto.toolTip())
        self.sw_quick_auto_diffs.toggled.connect(self._on_quick_auto_diffs_toggled)
        lay.addWidget(lbl_auto)
        lay.addWidget(self.sw_quick_auto_diffs)

        lay.addSpacing(6)

        # Quick live toggle 2: mod.io Folder
        lbl_modio = QLabel("mod.io Folder")
        lbl_modio.setObjectName("FieldLabel")
        lbl_modio.setToolTip(
            "Save each song in its own folder with .dbvr, zipped .dbvr for mod.io, original album art, and modio_info.txt."
        )
        self.sw_quick_modio = ToggleSwitch(checked=True)
        self.sw_quick_modio.setToolTip(lbl_modio.toolTip())
        self.sw_quick_modio.toggled.connect(self._on_quick_modio_toggled)
        lay.addWidget(lbl_modio)
        lay.addWidget(self.sw_quick_modio)

        return strip

    def _build_library_split_view(self) -> QSplitter:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left Pane: Input Queue / Output Library stack inside a sleek Card
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(12, 12, 12, 12)
        left_lay.setSpacing(10)

        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self._build_input_pane())
        self.list_stack.addWidget(self._build_output_pane())
        left_lay.addWidget(self.list_stack, 1)

        # Right Pane: Metadata & mod.io Inspector Card
        right_card = self._build_inspector_card()

        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setStretchFactor(0, 62)
        splitter.setStretchFactor(1, 38)
        splitter.setSizes([720, 440])
        return splitter

    def _build_input_pane(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Toolbar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        btn_add = QPushButton("+ Add Songs")
        btn_add.setObjectName("AccentOutlineBtn")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.setToolTip("Add Chorus Encore (.zip) or Rhythmverse (.rb3con) files to your Input Folder.")
        btn_add.clicked.connect(self._add_input_files)
        bar.addWidget(btn_add)

        btn_ref = QPushButton("Refresh")
        btn_ref.setObjectName("GhostBtn")
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self.refresh_input_list)
        bar.addWidget(btn_ref)

        btn_insp = QPushButton("Inspect File...")
        btn_insp.setObjectName("GhostBtn")
        btn_insp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_insp.clicked.connect(self._inspect_external_file)
        bar.addWidget(btn_insp)

        bar.addStretch(1)

        btn_open_in = QPushButton("Open Input Folder")
        btn_open_in.setObjectName("GhostBtn")
        btn_open_in.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open_in.clicked.connect(lambda: self._open_folder(self.ent_input.text()))
        bar.addWidget(btn_open_in)
        lay.addLayout(bar)

        # Stacked Empty Drop Zone / Song List
        self.input_view_stack = QStackedWidget()

        # Empty drop zone
        self.drop_zone = QFrame()
        self.drop_zone.setObjectName("DropZone")
        self.drop_zone.setProperty("dragOver", False)
        dz_lay = QVBoxLayout(self.drop_zone)
        dz_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_lay.setSpacing(8)

        dz_icon = QLabel()
        dz_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_icon.setPixmap(_make_placeholder_pixmap(54, radius=14))
        dz_lay.addWidget(dz_icon)

        dz_title = QLabel("Drop songs here to queue them")
        dz_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_title.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {FG_PRIMARY};")
        dz_lay.addWidget(dz_title)

        dz_sub = QLabel("Supports Chorus Encore (.zip / song folders) and Rhythmverse (.rb3con)")
        dz_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_sub.setStyleSheet(f"font-size: 11.5px; color: {FG_MUTED};")
        dz_lay.addWidget(dz_sub)

        dz_btn = QPushButton("+ Browse for Songs")
        dz_btn.setObjectName("AccentOutlineBtn")
        dz_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dz_btn.clicked.connect(self._add_input_files)
        dz_lay.addSpacing(4)
        dz_lay.addWidget(dz_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # Song list
        self.list_input = QListWidget()
        self.list_input.setObjectName("SongList")
        self.list_input.setSpacing(5)
        self.list_input.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_input.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_input.currentRowChanged.connect(self._on_select_input_row)

        self.input_view_stack.addWidget(self.drop_zone)
        self.input_view_stack.addWidget(self.list_input)
        lay.addWidget(self.input_view_stack, 1)
        return page

    def _build_output_pane(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Toolbar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        btn_ref = QPushButton("Refresh")
        btn_ref.setObjectName("GhostBtn")
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self.refresh_output_list)
        bar.addWidget(btn_ref)

        btn_open_song = QPushButton("Open Song Folder")
        btn_open_song.setObjectName("AccentOutlineBtn")
        btn_open_song.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open_song.setToolTip("Open the selected song's folder containing .dbvr, mod.io .zip, cover art, and modio_info.txt.")
        btn_open_song.clicked.connect(self._open_selected_output_folder)
        bar.addWidget(btn_open_song)

        btn_insp = QPushButton("Inspect .dbvr...")
        btn_insp.setObjectName("GhostBtn")
        btn_insp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_insp.clicked.connect(self._inspect_external_dbvr)
        bar.addWidget(btn_insp)

        bar.addStretch(1)

        btn_del = QPushButton("Delete")
        btn_del.setObjectName("DangerGhostBtn")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self._delete_selected_dbvr)
        bar.addWidget(btn_del)
        lay.addLayout(bar)

        self.output_view_stack = QStackedWidget()

        # Empty state
        empty_box = QFrame()
        empty_box.setObjectName("DropZone")
        eb_lay = QVBoxLayout(empty_box)
        eb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_lay.setSpacing(6)
        eb_t = QLabel("No converted songs yet")
        eb_t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_t.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {FG_PRIMARY};")
        eb_s = QLabel("Add songs to Input Queue and click 'Convert Songs' to generate .dbvr packages.")
        eb_s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_s.setStyleSheet(f"font-size: 11.5px; color: {FG_MUTED};")
        eb_lay.addWidget(eb_t)
        eb_lay.addWidget(eb_s)

        self.list_output = QListWidget()
        self.list_output.setObjectName("SongList")
        self.list_output.setSpacing(5)
        self.list_output.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_output.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_output.currentRowChanged.connect(self._on_select_output_row)

        self.output_view_stack.addWidget(empty_box)
        self.output_view_stack.addWidget(self.list_output)
        lay.addWidget(self.output_view_stack, 1)
        return page

    def _build_inspector_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # Header + Hero artwork
        hero = QHBoxLayout()
        hero.setSpacing(12)

        self.lbl_cover = QLabel()
        self.lbl_cover.setFixedSize(96, 96)
        self.lbl_cover.setPixmap(_make_placeholder_pixmap(96, radius=12))
        hero.addWidget(self.lbl_cover, alignment=Qt.AlignmentFlag.AlignTop)

        hero_txt = QVBoxLayout()
        hero_txt.setContentsMargins(0, 2, 0, 0)
        hero_txt.setSpacing(3)

        self.lbl_insp_title = QLabel("Select a song to inspect")
        self.lbl_insp_title.setObjectName("InspTitle")
        self.lbl_insp_title.setWordWrap(True)
        hero_txt.addWidget(self.lbl_insp_title)

        self.lbl_insp_artist = QLabel("Click any song in Input Queue or Output Library")
        self.lbl_insp_artist.setObjectName("InspArtist")
        self.lbl_insp_artist.setWordWrap(True)
        hero_txt.addWidget(self.lbl_insp_artist)

        hero_txt.addSpacing(4)
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_insp_badge = _make_pill("READY", BG_ELEVATED, FG_MUTED, BORDER_SUBTLE)
        self.lbl_insp_badge.setVisible(False)
        badge_row.addWidget(self.lbl_insp_badge)
        badge_row.addStretch(1)
        hero_txt.addLayout(badge_row)

        self.lbl_insp_warn = QLabel("")
        self.lbl_insp_warn.setObjectName("WarnText")
        self.lbl_insp_warn.setWordWrap(True)
        self.lbl_insp_warn.setVisible(False)
        hero_txt.addWidget(self.lbl_insp_warn)

        hero_txt.addStretch(1)
        hero.addLayout(hero_txt, 1)
        lay.addLayout(hero)

        # One-click mod.io copy bar (shown when inspecting a .dbvr song)
        self.modio_bar = QFrame()
        self.modio_bar.setObjectName("RecessedBox")
        mb_lay = QHBoxLayout(self.modio_bar)
        mb_lay.setContentsMargins(8, 6, 8, 6)
        mb_lay.setSpacing(6)

        mb_lbl = QLabel("mod.io:")
        mb_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {FG_MUTED};")
        mb_lay.addWidget(mb_lbl)

        self.btn_copy_name = QPushButton("Copy Name")
        self.btn_copy_name.setObjectName("CopyBtn")
        self.btn_copy_name.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_name.clicked.connect(self._copy_modio_name)
        mb_lay.addWidget(self.btn_copy_name)

        self.btn_copy_summary = QPushButton("Copy Summary")
        self.btn_copy_summary.setObjectName("CopyBtn")
        self.btn_copy_summary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_summary.clicked.connect(self._copy_modio_summary)
        mb_lay.addWidget(self.btn_copy_summary)

        mb_lay.addStretch(1)

        self.btn_insp_open_dir = QPushButton("Open Folder")
        self.btn_insp_open_dir.setObjectName("CopyBtn")
        self.btn_insp_open_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_insp_open_dir.clicked.connect(self._open_current_summary_folder)
        mb_lay.addWidget(self.btn_insp_open_dir)

        self.modio_bar.setVisible(False)
        lay.addWidget(self.modio_bar)

        # Per-song Stage Override bar (shown when inspecting an Input Queue song)
        self.stage_override_bar = QFrame()
        self.stage_override_bar.setObjectName("RecessedBox")
        sb_lay = QHBoxLayout(self.stage_override_bar)
        sb_lay.setContentsMargins(10, 6, 8, 6)
        sb_lay.setSpacing(8)

        sb_lbl = QLabel("Song Stage:")
        sb_lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 700; color: {FG_SECONDARY};")
        sb_lay.addWidget(sb_lbl)

        self.cmb_song_stage = ModernComboBox()
        self.cmb_song_stage.setToolTip(
            "Override the DrumBeats VR stage for this specific song only, or leave on Default to use the main Stage selector."
        )
        self._populate_song_stage_choices()
        self.cmb_song_stage.currentIndexChanged.connect(self._on_song_stage_changed)
        sb_lay.addWidget(self.cmb_song_stage, 1)

        self.btn_reset_song_stage = QPushButton("Reset")
        self.btn_reset_song_stage.setObjectName("GhostBtn")
        self.btn_reset_song_stage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_song_stage.setToolTip("Revert this song back to the default Stage selector.")
        self.btn_reset_song_stage.clicked.connect(self._reset_current_song_stage)
        self.btn_reset_song_stage.setVisible(False)
        sb_lay.addWidget(self.btn_reset_song_stage)

        self.stage_override_bar.setVisible(False)
        lay.addWidget(self.stage_override_bar)

        # Metadata key-value panel
        meta_box = QFrame()
        meta_box.setObjectName("RecessedBox")
        kv = QGridLayout(meta_box)
        kv.setContentsMargins(12, 10, 12, 10)
        kv.setHorizontalSpacing(12)
        kv.setVerticalSpacing(5)
        kv.setColumnStretch(1, 1)

        self._meta_captions: dict[str, QLabel] = {}
        self._meta_labels: dict[str, QLabel] = {}
        for r, (key, caption) in enumerate(
            (
                ("song_id", "Song ID"),
                ("genre", "Genre"),
                ("charter", "Charter"),
                ("scene", "Stage"),
                ("drumless", "Drumless"),
                ("audio", "Audio"),
                ("size", "File Size"),
            )
        ):
            cap = QLabel(caption)
            cap.setObjectName("MetaKey")
            val = QLabel("—")
            val.setObjectName("MetaVal")
            val.setWordWrap(True)
            kv.addWidget(cap, r, 0, Qt.AlignmentFlag.AlignTop)
            kv.addWidget(val, r, 1)
            self._meta_captions[key] = cap
            self._meta_labels[key] = val
        lay.addWidget(meta_box)

        # Difficulties 2x2 grid of mini cards
        diff_hdr = QLabel("Difficulties")
        diff_hdr.setObjectName("SectionTitle")
        lay.addWidget(diff_hdr)

        diff_grid = QGridLayout()
        diff_grid.setSpacing(6)
        self._diff_cards: dict[str, QFrame] = {}
        self._diff_status_labels: dict[str, QLabel] = {}
        for idx, d in enumerate(DIFFICULTY_ORDER):
            dcard = QFrame()
            dcard.setObjectName("DiffCard")
            dcard.setProperty("state", "none")
            dl = QVBoxLayout(dcard)
            dl.setContentsMargins(10, 7, 10, 7)
            dl.setSpacing(2)

            name_l = QLabel(DIFF_LABELS[d])
            name_l.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {FG_SECONDARY};")
            stat_l = QLabel("—")
            stat_l.setStyleSheet(f"font-size: 11.5px; font-weight: 600; color: {FG_MUTED};")
            dl.addWidget(name_l)
            dl.addWidget(stat_l)

            diff_grid.addWidget(dcard, idx // 2, idx % 2)
            self._diff_cards[d] = dcard
            self._diff_status_labels[d] = stat_l
        lay.addLayout(diff_grid)

        # Package Contents
        cont_hdr = QLabel("Package Contents")
        cont_hdr.setObjectName("SectionTitle")
        lay.addWidget(cont_hdr)

        self.txt_contents = QPlainTextEdit()
        self.txt_contents.setObjectName("ContentsBox")
        self.txt_contents.setReadOnly(True)
        self.txt_contents.setMinimumHeight(68)
        lay.addWidget(self.txt_contents, 1)

        return card

    def _build_settings_view(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.viewport().setStyleSheet(f"background-color: {BG_CANVAS};")
        container = QWidget()
        container.setObjectName("ScrollContent")
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 4, 0)
        grid.setSpacing(12)
        grid.setColumnStretch(0, 52)
        grid.setColumnStretch(1, 48)

        # Left Card: Conversion & Automation Toggles (All 5 ON by default)
        toggles_card = QFrame()
        toggles_card.setObjectName("Card")
        tl = QVBoxLayout(toggles_card)
        tl.setContentsMargins(18, 16, 18, 16)
        tl.setSpacing(12)

        t_hdr = QLabel("Conversion & Automation")
        t_hdr.setObjectName("SectionTitle")
        t_sub = QLabel("All defaults are enabled for a zero-touch PSVR2 & mod.io workflow.")
        t_sub.setObjectName("SectionHint")
        tl.addWidget(t_hdr)
        tl.addWidget(t_sub)
        tl.addSpacing(4)

        self.sw_auto_diffs = self._add_setting_switch(
            tl,
            "Auto-generate missing difficulties",
            "Musically generate playable Easy, Medium, and Hard charts when a song only includes Expert.",
            checked=True,
            on_toggle=self._on_settings_auto_diffs_toggled,
        )
        self._add_hsep(tl)
        self.sw_modio_pack = self._add_setting_switch(
            tl,
            "Create mod.io upload folder",
            "Save each song in its own folder with .dbvr, zipped .dbvr, original album art, and modio_info.txt.",
            checked=True,
            on_toggle=self._on_settings_modio_toggled,
        )
        self._add_hsep(tl)
        self.sw_skip_existing = self._add_setting_switch(
            tl,
            "Skip existing .dbvr files",
            "Skip converting songs that already exist in your Output Folder.",
            checked=True,
            on_toggle=lambda *_: self.save_settings(),
        )
        self._add_hsep(tl)
        self.sw_archive_input = self._add_setting_switch(
            tl,
            "Archive processed inputs",
            "Move converted source files from Input Folder into ./archive after success.",
            checked=True,
            on_toggle=lambda *_: self.save_settings(),
        )
        self._add_hsep(tl)
        self.sw_auto_sync_usb = self._add_setting_switch(
            tl,
            "Auto-sync to USB after convert",
            "Automatically copy finished .dbvr files to your PS5 USB drive (skips cleanly if no USB is plugged in).",
            checked=True,
            on_toggle=lambda *_: self.save_settings(),
        )
        tl.addStretch(1)
        grid.addWidget(toggles_card, 0, 0, 2, 1)

        # Top-Right Card: Folders & External Tools
        folders_card = QFrame()
        folders_card.setObjectName("Card")
        fl = QVBoxLayout(folders_card)
        fl.setContentsMargins(18, 16, 18, 16)
        fl.setSpacing(10)

        f_hdr = QLabel("Folders & Rhythmverse Tools")
        f_hdr.setObjectName("SectionTitle")
        fl.addWidget(f_hdr)

        # Input Folder
        fl.addWidget(self._field_label("Input Folder"))
        in_row = QHBoxLayout()
        in_row.setSpacing(6)
        self.ent_input = QLineEdit()
        self.ent_input.editingFinished.connect(self._on_input_dir_edited)
        in_row.addWidget(self.ent_input, 1)
        b_in = QPushButton("Browse...")
        b_in.clicked.connect(self._browse_input)
        b_in_open = QPushButton("Open")
        b_in_open.setObjectName("GhostBtn")
        b_in_open.clicked.connect(lambda: self._open_folder(self.ent_input.text()))
        in_row.addWidget(b_in)
        in_row.addWidget(b_in_open)
        fl.addLayout(in_row)

        # Output Folder
        fl.addWidget(self._field_label("Output Folder"))
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self.ent_output = QLineEdit()
        self.ent_output.editingFinished.connect(self._on_output_dir_edited)
        out_row.addWidget(self.ent_output, 1)
        b_out = QPushButton("Browse...")
        b_out.clicked.connect(self._browse_output)
        b_out_open = QPushButton("Open")
        b_out_open.setObjectName("GhostBtn")
        b_out_open.clicked.connect(lambda: self._open_folder(self.ent_output.text()))
        out_row.addWidget(b_out)
        out_row.addWidget(b_out_open)
        fl.addLayout(out_row)

        # Onyx CLI
        fl.addWidget(self._field_label("Onyx CLI Path (optional — only needed for Rhythmverse .rb3con)"))
        onyx_row = QHBoxLayout()
        onyx_row.setSpacing(6)
        self.ent_onyx = QLineEdit()
        self.ent_onyx.setPlaceholderText("Auto-detect from PATH or Apps\\Onyx\\onyx.exe")
        self.ent_onyx.editingFinished.connect(self._on_onyx_edited)
        onyx_row.addWidget(self.ent_onyx, 1)
        b_onyx = QPushButton("Browse...")
        b_onyx.clicked.connect(self._browse_onyx)
        b_onyx_dl = QPushButton("Get Onyx")
        b_onyx_dl.setObjectName("GhostBtn")
        b_onyx_dl.clicked.connect(lambda: webbrowser.open(ONYX_RELEASES_URL))
        onyx_row.addWidget(b_onyx)
        onyx_row.addWidget(b_onyx_dl)
        fl.addLayout(onyx_row)

        grid.addWidget(folders_card, 0, 1)

        # Bottom-Right Card: Audio, Stage & Chart Mapping
        audio_card = QFrame()
        audio_card.setObjectName("Card")
        al = QGridLayout(audio_card)
        al.setContentsMargins(18, 16, 18, 16)
        al.setHorizontalSpacing(14)
        al.setVerticalSpacing(10)
        al.setColumnStretch(0, 1)
        al.setColumnStretch(1, 1)

        a_hdr = QLabel("Audio, Stage & Chart Mapping")
        a_hdr.setObjectName("SectionTitle")
        al.addWidget(a_hdr, 0, 0, 1, 2)

        al.addWidget(self._field_label("DrumBeats VR Stage"), 1, 0)
        al.addWidget(self._field_label("Blue Cymbal Mapping"), 1, 1)

        self.cmb_env = ModernComboBox()
        self.cmb_env.addItems(list(STAGE_CHOICES))
        self.cmb_env.currentTextChanged.connect(self._on_settings_stage_changed)
        al.addWidget(self.cmb_env, 2, 0)

        self.cmb_blue_cymbal = ModernComboBox()
        self.cmb_blue_cymbal.addItems([lbl for lbl, _ in BLUE_CYMBAL_CHOICES])
        self.cmb_blue_cymbal.currentTextChanged.connect(lambda *_: self.save_settings())
        al.addWidget(self.cmb_blue_cymbal, 2, 1)

        al.addWidget(self._field_label("Audio Quality (OGG Vorbis)"), 3, 0)
        al.addWidget(self._field_label("Leaderboard Song ID Prefix"), 3, 1)

        self.cmb_quality = ModernComboBox()
        self.cmb_quality.addItems([lbl for lbl, _ in QUALITY_CHOICES])
        self.cmb_quality.currentTextChanged.connect(lambda *_: self.save_settings())
        al.addWidget(self.cmb_quality, 4, 0)

        self.ent_id_prefix = QLineEdit()
        self.ent_id_prefix.setMaxLength(6)
        self.ent_id_prefix.setPlaceholderText("AUTO")
        self.ent_id_prefix.editingFinished.connect(self.save_settings)
        al.addWidget(self.ent_id_prefix, 4, 1)

        al.setRowStretch(5, 1)
        grid.addWidget(audio_card, 1, 1)
        grid.setRowStretch(2, 1)

        scroll.setWidget(container)
        return scroll

    def _build_log_drawer(self) -> QFrame:
        drawer = QFrame()
        drawer.setObjectName("LogDrawer")
        drawer.setFixedHeight(148)
        lay = QVBoxLayout(drawer)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setStyleSheet(f"background-color: #0D111A; border-bottom: 1px solid {BORDER_SUBTLE};")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 4, 14, 4)
        lbl = QLabel("Activity Log")
        lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {FG_SECONDARY};")
        bl.addWidget(lbl)
        bl.addStretch(1)
        btn_clr = QPushButton("Clear")
        btn_clr.setObjectName("GhostBtn")
        btn_clr.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        btn_clr.clicked.connect(self._clear_log)
        bl.addWidget(btn_clr)
        btn_hide = QPushButton("Hide")
        btn_hide.setObjectName("GhostBtn")
        btn_hide.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        btn_hide.clicked.connect(lambda: self.set_log_open(False))
        bl.addWidget(btn_hide)
        lay.addWidget(bar)

        self.txt_log = QTextEdit()
        self.txt_log.setObjectName("LogConsole")
        self.txt_log.setReadOnly(True)
        lay.addWidget(self.txt_log, 1)
        return drawer

    def _build_footer_dock(self) -> QFrame:
        dock = QFrame()
        dock.setObjectName("FooterDock")
        dock.setFixedHeight(60)
        lay = QHBoxLayout(dock)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(10)

        self.btn_convert = QPushButton("Convert Songs")
        self.btn_convert.setObjectName("PrimaryBtn")
        self.btn_convert.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_convert.clicked.connect(self.start_conversion)
        lay.addWidget(self.btn_convert)

        self.btn_sync = QPushButton("Sync to USB")
        self.btn_sync.setObjectName("UsbBtn")
        self.btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sync.clicked.connect(self.start_usb_sync)
        lay.addWidget(self.btn_sync)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.clicked.connect(self.stop_conversion)
        lay.addWidget(self.btn_stop)

        lay.addSpacing(6)

        prog_col = QVBoxLayout()
        prog_col.setContentsMargins(0, 2, 0, 2)
        prog_col.setSpacing(4)
        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet(f"font-size: 11.5px; color: {FG_SECONDARY}; font-weight: 500;")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        prog_col.addWidget(self.lbl_status)
        prog_col.addWidget(self.progress)
        lay.addLayout(prog_col, 1)

        self.btn_log_toggle = QPushButton("Log ▴")
        self.btn_log_toggle.setObjectName("GhostBtn")
        self.btn_log_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log_toggle.clicked.connect(lambda: self.set_log_open(not self._log_open))
        lay.addWidget(self.btn_log_toggle)

        return dock

    def _field_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("FieldLabel")
        return lbl

    def _add_hsep(self, parent_lay: QVBoxLayout) -> None:
        sep = QFrame()
        sep.setObjectName("SeparatorH")
        parent_lay.addWidget(sep)

    def _add_setting_switch(
        self,
        parent_lay: QVBoxLayout,
        title: str,
        desc: str,
        *,
        checked: bool,
        on_toggle: object,
    ) -> ToggleSwitch:
        row = QHBoxLayout()
        row.setSpacing(14)

        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(2)
        t_l = QLabel(title)
        t_l.setObjectName("SettingTitle")
        d_l = QLabel(desc)
        d_l.setObjectName("SettingDesc")
        d_l.setWordWrap(True)
        txt.addWidget(t_l)
        txt.addWidget(d_l)
        row.addLayout(txt, 1)

        sw = ToggleSwitch(checked=checked)
        sw.toggled.connect(on_toggle)  # type: ignore[arg-type]
        row.addWidget(sw, alignment=Qt.AlignmentFlag.AlignVCenter)
        parent_lay.addLayout(row)
        return sw

    # ------------------------------------------------------------------ Navigation & Drawer
    def select_tab(self, idx: int) -> None:
        self._active_tab = idx
        self._update_nav_styles()
        if idx in (0, 1):
            self.quick_strip.setVisible(True)
            self.main_stack.setCurrentIndex(0)
            self.list_stack.setCurrentIndex(idx)
            if idx == 0 and self.list_input.currentRow() >= 0:
                self._on_select_input_row(self.list_input.currentRow())
            elif idx == 1 and self.list_output.currentRow() >= 0:
                self._on_select_output_row(self.list_output.currentRow())
        else:
            self.quick_strip.setVisible(False)
            self.main_stack.setCurrentIndex(1)

    def _update_nav_styles(self) -> None:
        for idx, btn in enumerate((self.btn_nav_input, self.btn_nav_output, self.btn_nav_settings)):
            btn.setProperty("active", idx == self._active_tab)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def set_log_open(self, opened: bool) -> None:
        self._log_open = opened
        self.log_drawer.setVisible(opened)
        if opened:
            self._has_unread_logs = False
        self.btn_log_toggle.setText("Log ▾" if opened else ("Log ▴ •" if self._has_unread_logs else "Log ▴"))

    # ------------------------------------------------------------------ Drag & Drop
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.drop_zone.setProperty("dragOver", True)
            self.drop_zone.style().unpolish(self.drop_zone)
            self.drop_zone.style().polish(self.drop_zone)

    def dragLeaveEvent(self, _event: object) -> None:  # noqa: N802
        self.drop_zone.setProperty("dragOver", False)
        self.drop_zone.style().unpolish(self.drop_zone)
        self.drop_zone.style().polish(self.drop_zone)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.drop_zone.setProperty("dragOver", False)
        self.drop_zone.style().unpolish(self.drop_zone)
        self.drop_zone.style().polish(self.drop_zone)

        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        in_dir = Path(self.ent_input.text().strip()).resolve()
        in_dir.mkdir(parents=True, exist_ok=True)
        added = 0
        for src in paths:
            if not src.exists():
                continue
            if src.is_file() and not (src.suffix.lower() == ".zip" or is_stfs_con_file(src)):
                continue
            dst = in_dir / src.name
            if src.resolve() == dst.resolve():
                continue
            if src.is_dir():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            added += 1

        if added:
            self._append_log(f"Added {added} item(s) via drag-and-drop into {in_dir}")
            self.select_tab(0)
            self.refresh_input_list()
            event.acceptProposedAction()

    # ------------------------------------------------------------------ Settings Persistence
    def _load_settings_values(self) -> None:
        if not self.settings_path.is_file():
            return
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except Exception:
            return

        in_val = data.get("input_dir") or data.get("incoming_dir")
        if isinstance(in_val, str) and in_val:
            self._input_dir = in_val
        if isinstance(data.get("output_dir"), str) and data["output_dir"]:
            self._output_dir = data["output_dir"]
        if isinstance(data.get("usb_drive"), str) and data["usb_drive"]:
            self._usb_selection = data["usb_drive"]
        if isinstance(data.get("auto_difficulties"), bool):
            self._auto_diffs = data["auto_difficulties"]
        if isinstance(data.get("modio_pack"), bool):
            self._modio_pack = data["modio_pack"]
        if isinstance(data.get("skip_existing"), bool):
            self._skip_existing = data["skip_existing"]
        arch_val = data.get("archive_input") if "archive_input" in data else data.get("archive_incoming")
        if isinstance(arch_val, bool):
            self._archive_input = arch_val
        if isinstance(data.get("auto_sync_usb"), bool):
            self._auto_sync_usb = data["auto_sync_usb"]
        if data.get("environment") == STAGE_RANDOM or data.get("environment") in UNIQUE_STAGE_NAMES:
            self._environment = data["environment"]
        elif data.get("environment") in ENV_TO_GAME_ENV:
            # Normalize legacy "Stage" alias to "Studio"
            self._environment = "Studio" if data["environment"] == "Stage" else data["environment"]
        raw_overrides = data.get("stage_overrides")
        if isinstance(raw_overrides, dict):
            self._stage_overrides = {
                str(k): str(v)
                for k, v in raw_overrides.items()
                if isinstance(k, str)
                and isinstance(v, str)
                and (v == STAGE_RANDOM or v in UNIQUE_STAGE_NAMES or v in ENV_TO_GAME_ENV)
            }
        if data.get("blue_cymbal_mode") in BLUE_MODE_TO_LABEL:
            self._blue_cymbal_mode = data["blue_cymbal_mode"]
        if isinstance(data.get("vorbis_quality"), int) and 1 <= data["vorbis_quality"] <= 9:
            self._vorbis_quality = data["vorbis_quality"]
        if isinstance(data.get("song_id_prefix"), str) and data["song_id_prefix"]:
            self._id_prefix = data["song_id_prefix"]
        if isinstance(data.get("onyx_path"), str):
            self._onyx_path = data["onyx_path"]

    def _apply_values_to_widgets(self) -> None:
        for w in (
            self.ent_input,
            self.ent_output,
            self.ent_onyx,
            self.ent_id_prefix,
            self.cmb_env,
            self.cmb_quick_env,
            self.cmb_blue_cymbal,
            self.cmb_quality,
            self.sw_auto_diffs,
            self.sw_quick_auto_diffs,
            self.sw_modio_pack,
            self.sw_quick_modio,
            self.sw_skip_existing,
            self.sw_archive_input,
            self.sw_auto_sync_usb,
        ):
            w.blockSignals(True)

        self.ent_input.setText(self._input_dir)
        self.ent_output.setText(self._output_dir)
        self.ent_onyx.setText(self._onyx_path)
        self.ent_id_prefix.setText(self._id_prefix)
        self.cmb_env.setCurrentText(self._environment)
        self.cmb_quick_env.setCurrentText(self._environment)
        self._populate_song_stage_choices()
        self.cmb_blue_cymbal.setCurrentText(BLUE_MODE_TO_LABEL.get(self._blue_cymbal_mode, BLUE_MODE_TO_LABEL["auto"]))
        self.cmb_quality.setCurrentText(_nearest_quality_label(self._vorbis_quality))
        self.sw_auto_diffs.setChecked(self._auto_diffs)
        self.sw_quick_auto_diffs.setChecked(self._auto_diffs)
        self.sw_modio_pack.setChecked(self._modio_pack)
        self.sw_quick_modio.setChecked(self._modio_pack)
        self.sw_skip_existing.setChecked(self._skip_existing)
        self.sw_archive_input.setChecked(self._archive_input)
        self.sw_auto_sync_usb.setChecked(self._auto_sync_usb)

        for w in (
            self.ent_input,
            self.ent_output,
            self.ent_onyx,
            self.ent_id_prefix,
            self.cmb_env,
            self.cmb_quick_env,
            self.cmb_blue_cymbal,
            self.cmb_quality,
            self.sw_auto_diffs,
            self.sw_quick_auto_diffs,
            self.sw_modio_pack,
            self.sw_quick_modio,
            self.sw_skip_existing,
            self.sw_archive_input,
            self.sw_auto_sync_usb,
        ):
            w.blockSignals(False)

    def save_settings(self) -> None:
        payload = {
            "input_dir": self.ent_input.text().strip(),
            "output_dir": self.ent_output.text().strip(),
            "usb_drive": self.cmb_usb.currentText().strip() or AUTO_USB_LABEL,
            "auto_difficulties": bool(self.sw_auto_diffs.isChecked()),
            "modio_pack": bool(self.sw_modio_pack.isChecked()),
            "skip_existing": bool(self.sw_skip_existing.isChecked()),
            "archive_input": bool(self.sw_archive_input.isChecked()),
            "auto_sync_usb": bool(self.sw_auto_sync_usb.isChecked()),
            "environment": self.cmb_quick_env.currentText() or "Studio",
            "stage_overrides": dict(self._stage_overrides),
            "blue_cymbal_mode": BLUE_LABEL_TO_MODE.get(self.cmb_blue_cymbal.currentText(), "auto"),
            "vorbis_quality": QUALITY_LABEL_TO_INT.get(self.cmb_quality.currentText(), 6),
            "song_id_prefix": self.ent_id_prefix.text().strip() or "AUTO",
            "onyx_path": self.ent_onyx.text().strip(),
        }
        try:
            self.settings_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def closeEvent(self, event: object) -> None:  # noqa: N802
        self.save_settings()
        if self._worker_thread and self._worker_thread.is_alive():
            ans = QMessageBox.question(
                self,
                "Conversion Running",
                "A conversion is still running. Stop and close?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()  # type: ignore[attr-defined]
                return
            self._cancel_event.set()
        event.accept()  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ Synchronized Toggle Handlers
    def _set_auto_diffs(self, checked: bool) -> None:
        for sw in (self.sw_auto_diffs, self.sw_quick_auto_diffs):
            sw.blockSignals(True)
            sw.setChecked(checked)
            sw.blockSignals(False)
        self.save_settings()
        self._refresh_inspector_view()

    def _on_quick_auto_diffs_toggled(self, checked: bool) -> None:
        self._set_auto_diffs(checked)

    def _on_settings_auto_diffs_toggled(self, checked: bool) -> None:
        self._set_auto_diffs(checked)

    def _set_modio_pack(self, checked: bool) -> None:
        for sw in (self.sw_modio_pack, self.sw_quick_modio):
            sw.blockSignals(True)
            sw.setChecked(checked)
            sw.blockSignals(False)
        self.save_settings()

    def _on_quick_modio_toggled(self, checked: bool) -> None:
        self._set_modio_pack(checked)

    def _on_settings_modio_toggled(self, checked: bool) -> None:
        self._set_modio_pack(checked)

    def _set_global_stage(self, stage_name: str) -> None:
        if stage_name not in STAGE_CHOICES:
            return
        self._environment = stage_name
        for cmb in (self.cmb_quick_env, self.cmb_env):
            cmb.blockSignals(True)
            cmb.setCurrentText(stage_name)
            cmb.blockSignals(False)
        self._populate_song_stage_choices()
        self._refresh_inspector_view()
        self.save_settings()

    def _on_quick_stage_changed(self, text: str) -> None:
        self._set_global_stage(text)

    def _on_settings_stage_changed(self, text: str) -> None:
        self._set_global_stage(text)

    def _populate_song_stage_choices(self) -> None:
        global_stage = getattr(self, "cmb_quick_env", None)
        g_label = global_stage.currentText() if global_stage is not None else self._environment
        if not g_label:
            g_label = "Studio"
        self.cmb_song_stage.blockSignals(True)
        prev_idx = self.cmb_song_stage.currentIndex()
        self.cmb_song_stage.clear()
        self.cmb_song_stage.addItem(f"Default ({g_label})")
        self.cmb_song_stage.addItems(list(STAGE_CHOICES))
        if 0 <= prev_idx < self.cmb_song_stage.count():
            self.cmb_song_stage.setCurrentIndex(prev_idx)
        else:
            self.cmb_song_stage.setCurrentIndex(0)
        self.cmb_song_stage.blockSignals(False)

    def _override_key(self, path: Path) -> str:
        return str(path.resolve())

    def get_song_stage_override(self, path: Path) -> str | None:
        return self._stage_overrides.get(self._override_key(path))

    def set_song_stage_override(self, path: Path, stage_name: str | None) -> None:
        key = self._override_key(path)
        if stage_name and stage_name in STAGE_CHOICES:
            self._stage_overrides[key] = stage_name
        else:
            self._stage_overrides.pop(key, None)
        self.save_settings()
        self._refresh_input_row_widget_for_path(path)
        if self._current_summary and self._override_key(self._current_summary.path) == key:
            self._sync_song_stage_bar(self._current_summary)

    def _sync_song_stage_bar(self, s: FileMetadataSummary) -> None:
        self._populate_song_stage_choices()
        override = self.get_song_stage_override(s.path)
        self.cmb_song_stage.blockSignals(True)
        if override and override in STAGE_CHOICES:
            self.cmb_song_stage.setCurrentIndex(1 + STAGE_CHOICES.index(override))
            self.btn_reset_song_stage.setVisible(True)
        else:
            self.cmb_song_stage.setCurrentIndex(0)
            self.btn_reset_song_stage.setVisible(False)
        self.cmb_song_stage.blockSignals(False)

    def _on_song_stage_changed(self, idx: int) -> None:
        if self._current_summary is None or self._current_summary.kind == "dbvr":
            return
        if idx <= 0:
            self.set_song_stage_override(self._current_summary.path, None)
        else:
            self.set_song_stage_override(self._current_summary.path, STAGE_CHOICES[idx - 1])

    def _reset_current_song_stage(self) -> None:
        if self._current_summary is None or self._current_summary.kind == "dbvr":
            return
        self.set_song_stage_override(self._current_summary.path, None)

    def _refresh_input_row_widget_for_path(self, path: Path) -> None:
        target = self._override_key(path)
        cur_row = self.list_input.currentRow()
        for idx, s in enumerate(self._input_summaries):
            if self._override_key(s.path) == target:
                item = self.list_input.item(idx)
                if item is not None:
                    row_w = SongRowWidget(
                        s,
                        is_output=False,
                        thumb=self._cached_thumb(s),
                        stage_override=self.get_song_stage_override(s.path),
                    )
                    row_w.set_selected(idx == cur_row)
                    self.list_input.setItemWidget(item, row_w)
                break

    # ------------------------------------------------------------------ Toolchain & Browsers
    def _refresh_toolchain_status(self) -> None:
        try:
            find_ffmpeg()
            self.pill_ffmpeg.setText("● FFmpeg Ready")
            self.pill_ffmpeg.setProperty("state", "ok")
        except Exception:
            self.pill_ffmpeg.setText("● FFmpeg Missing")
            self.pill_ffmpeg.setProperty("state", "err")
        self.pill_ffmpeg.style().unpolish(self.pill_ffmpeg)
        self.pill_ffmpeg.style().polish(self.pill_ffmpeg)

        onyx = find_onyx_cli(self.ent_onyx.text().strip() or None, apps_dir=self.base_dir / "Apps")
        if onyx:
            self.pill_onyx.setText("● Onyx Ready")
            self.pill_onyx.setProperty("state", "ok")
        else:
            self.pill_onyx.setText("○ Onyx Optional")
            self.pill_onyx.setProperty("state", "muted")
        self.pill_onyx.style().unpolish(self.pill_onyx)
        self.pill_onyx.style().polish(self.pill_onyx)

    def _open_folder(self, path_str: str) -> None:
        p = Path(path_str.strip())
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))  # type: ignore[attr-defined]
        except Exception as exc:
            QMessageBox.warning(self, "Open Folder", f"Could not open folder:\n{exc}")

    def _on_input_dir_edited(self) -> None:
        self.save_settings()
        self.refresh_input_list()

    def _on_output_dir_edited(self) -> None:
        self.save_settings()
        self.refresh_output_list()

    def _on_onyx_edited(self) -> None:
        self.save_settings()
        self._refresh_toolchain_status()

    def _on_usb_changed(self, _text: str) -> None:
        self.save_settings()

    def _browse_input(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Input Folder", self.ent_input.text())
        if chosen:
            self.ent_input.setText(str(Path(chosen)))
            self.save_settings()
            self.refresh_input_list()

    def _browse_output(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Folder", self.ent_output.text())
        if chosen:
            self.ent_output.setText(str(Path(chosen)))
            self.save_settings()
            self.refresh_output_list()

    def _browse_usb_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select USB Drive or DRUMBEATSVR Folder")
        if chosen:
            p = str(Path(chosen))
            label = f"Custom: {p}"
            self._usb_label_to_value[label] = p
            if self.cmb_usb.findText(label) < 0:
                self.cmb_usb.addItem(label)
            self.cmb_usb.setCurrentText(label)
            self.save_settings()

    def _browse_onyx(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select onyx.exe (Onyx CLI)",
            str(self.base_dir),
            "Onyx Executable (onyx*.exe *.exe);;All Files (*.*)",
        )
        if chosen:
            self.ent_onyx.setText(str(Path(chosen)))
            self.save_settings()
            self._refresh_toolchain_status()

    def refresh_usb_drives(self, *, preserve_selection: bool = True) -> None:
        prev = self.cmb_usb.currentText() or self._usb_selection
        self._usb_label_to_value = {AUTO_USB_LABEL: None}
        labels = [AUTO_USB_LABEL]

        for d in list_removable_drives():
            vol = f" ({d.label})" if d.label else ""
            tag = " [DRUMBEATSVR]" if d.has_dbvr_folder else ""
            lbl = f"{d.root}{vol}{tag}"
            self._usb_label_to_value[lbl] = str(d.root)
            labels.append(lbl)

        if preserve_selection and prev.startswith("Custom: "):
            custom_p = prev[len("Custom: ") :].strip()
            self._usb_label_to_value[prev] = custom_p
            labels.append(prev)

        self.cmb_usb.blockSignals(True)
        self.cmb_usb.clear()
        self.cmb_usb.addItems(labels)
        if preserve_selection and prev in self._usb_label_to_value:
            self.cmb_usb.setCurrentText(prev)
        elif len(labels) == 2 and not preserve_selection:
            self.cmb_usb.setCurrentText(labels[1])
        else:
            self.cmb_usb.setCurrentText(AUTO_USB_LABEL)
        self.cmb_usb.blockSignals(False)

    def _add_input_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Chorus Encore (.zip) or Rhythmverse (.rb3con) Files",
            str(self.base_dir),
            "Supported Charts (*.zip *.rb3con *.con);;Zip Archives (*.zip);;Rock Band 3 CON (*.rb3con *.con);;All Files (*.*)",
        )
        if not files:
            return
        in_dir = Path(self.ent_input.text().strip()).resolve()
        in_dir.mkdir(parents=True, exist_ok=True)
        added = 0
        for f in files:
            src = Path(f)
            dst = in_dir / src.name
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
                added += 1
        self._append_log(f"Added {added} file(s) to {in_dir}")
        self.refresh_input_list()

    def _inspect_external_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Inspect Song Archive or .dbvr File",
            str(self.base_dir),
            "Song Files (*.zip *.dbvr *.rb3con *.con);;DBVR Packages (*.dbvr);;Zip Archives (*.zip);;All Files (*.*)",
        )
        if chosen:
            summary = self._cached_inspect(Path(chosen), is_dbvr=chosen.lower().endswith(".dbvr"))
            self._show_metadata(summary)

    def _inspect_external_dbvr(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Inspect Any .dbvr File",
            str(self.base_dir),
            "DrumBeats VR Song (*.dbvr);;All Files (*.*)",
        )
        if chosen:
            summary = self._cached_inspect(Path(chosen), is_dbvr=True)
            self._show_metadata(summary)

    def _open_selected_output_folder(self) -> None:
        row = self.list_output.currentRow()
        if 0 <= row < len(self._output_summaries):
            self._open_folder(str(self._output_summaries[row].path.parent))
        else:
            self._open_folder(self.ent_output.text())

    def _open_current_summary_folder(self) -> None:
        if self._current_summary is not None:
            self._open_folder(str(self._current_summary.path.parent))

    def _delete_selected_dbvr(self) -> None:
        row = self.list_output.currentRow()
        if not (0 <= row < len(self._output_summaries)):
            return
        summary = self._output_summaries[row]
        out_root = Path(self.ent_output.text().strip()).resolve()
        in_song_subfolder = summary.path.parent.resolve() != out_root
        if in_song_subfolder:
            title = "Delete Song Folder"
            prompt = (
                f"Permanently delete the song folder:\n\n{summary.path.parent.name}\n\n"
                "(includes .dbvr, mod.io .zip, cover art, and modio_info.txt)?"
            )
        else:
            title = "Delete .dbvr File"
            prompt = f"Permanently delete:\n\n{summary.path.name}?"

        if QMessageBox.question(self, title, prompt) != QMessageBox.StandardButton.Yes:
            return
        try:
            if in_song_subfolder:
                shutil.rmtree(summary.path.parent)
                self._append_log(f"Deleted folder {summary.path.parent.name}/")
            else:
                summary.path.unlink()
                self._append_log(f"Deleted {summary.path.name}")
            if self._current_summary and self._current_summary.path == summary.path:
                self._current_summary = None
            self.refresh_output_list()
        except OSError as exc:
            QMessageBox.critical(self, "Delete Failed", str(exc))

    # ------------------------------------------------------------------ Lists & Inspector
    def _cached_inspect(self, path: Path, *, is_dbvr: bool) -> FileMetadataSummary:
        try:
            st = path.stat()
            key = (str(path.resolve()), st.st_mtime, st.st_size)
        except OSError:
            return inspect_dbvr_file(path) if is_dbvr else inspect_incoming_item(path)

        if key in self._inspect_cache:
            return self._inspect_cache[key]
        summary = inspect_dbvr_file(path) if is_dbvr else inspect_incoming_item(path)
        self._inspect_cache[key] = summary
        return summary

    def _cached_thumb(self, summary: FileMetadataSummary) -> QPixmap:
        try:
            st = summary.path.stat()
            key = (str(summary.path.resolve()), st.st_mtime, st.st_size)
        except OSError:
            return _rounded_cover_pixmap(summary.cover_bytes, 44, radius=8)

        if key not in self._thumb_cache:
            self._thumb_cache[key] = _rounded_cover_pixmap(summary.cover_bytes, 44, radius=8)
        return self._thumb_cache[key]

    def refresh_all_lists(self) -> None:
        self.refresh_input_list()
        self.refresh_output_list()

    def refresh_input_list(self) -> None:
        self.list_input.clear()
        self._input_summaries.clear()

        in_dir = Path(self.ent_input.text().strip())
        if not in_dir.is_dir():
            self.btn_nav_input.setText("Input Queue (0)")
            self.input_view_stack.setCurrentIndex(0)
            return

        items = [
            p
            for p in sorted(in_dir.iterdir())
            if not p.name.startswith(".") and p.name.lower() != "readme.txt"
        ]
        # Prune stale stage overrides for files that no longer exist on disk
        stale_keys = [k for k in self._stage_overrides if not Path(k).exists()]
        if stale_keys:
            for k in stale_keys:
                self._stage_overrides.pop(k, None)
            self.save_settings()

        for p in items:
            summary = self._cached_inspect(p, is_dbvr=False)
            self._input_summaries.append(summary)
            item = QListWidgetItem(self.list_input)
            item.setSizeHint(QSize(0, 62))
            row_w = SongRowWidget(
                summary,
                is_output=False,
                thumb=self._cached_thumb(summary),
                stage_override=self.get_song_stage_override(p),
            )
            self.list_input.addItem(item)
            self.list_input.setItemWidget(item, row_w)

        self.btn_nav_input.setText(f"Input Queue ({len(items)})")
        self.input_view_stack.setCurrentIndex(1 if items else 0)
        if items and self._current_summary is None:
            self.list_input.setCurrentRow(0)

    def refresh_output_list(self) -> None:
        self.list_output.clear()
        self._output_summaries.clear()

        out_dir = Path(self.ent_output.text().strip())
        if not out_dir.is_dir():
            self.btn_nav_output.setText("Output Library (0)")
            self.output_view_stack.setCurrentIndex(0)
            return

        files = discover_output_dbvr_files(out_dir)
        out_resolved = out_dir.resolve()
        for p in files:
            summary = self._cached_inspect(p, is_dbvr=True)
            self._output_summaries.append(summary)
            has_modio = (
                p.parent.resolve() != out_resolved
                and (p.parent / "modio_info.txt").is_file()
            )
            item = QListWidgetItem(self.list_output)
            item.setSizeHint(QSize(0, 62))
            row_w = SongRowWidget(
                summary,
                is_output=True,
                thumb=self._cached_thumb(summary),
                has_modio_pack=has_modio,
            )
            self.list_output.addItem(item)
            self.list_output.setItemWidget(item, row_w)

        self.btn_nav_output.setText(f"Output Library ({len(files)})")
        self.output_view_stack.setCurrentIndex(1 if files else 0)

    def _sync_row_highlights(self, lw: QListWidget, selected_row: int) -> None:
        for i in range(lw.count()):
            w = lw.itemWidget(lw.item(i))
            if isinstance(w, SongRowWidget):
                w.set_selected(i == selected_row)

    def _on_select_input_row(self, row: int) -> None:
        self._sync_row_highlights(self.list_input, row)
        if 0 <= row < len(self._input_summaries):
            self._show_metadata(self._input_summaries[row])

    def _on_select_output_row(self, row: int) -> None:
        self._sync_row_highlights(self.list_output, row)
        if 0 <= row < len(self._output_summaries):
            self._show_metadata(self._output_summaries[row])

    def _refresh_inspector_view(self) -> None:
        if self._current_summary is not None:
            self._show_metadata(self._current_summary)

    def _show_metadata(self, s: FileMetadataSummary) -> None:
        self._current_summary = s
        self.lbl_cover.setPixmap(_rounded_cover_pixmap(s.cover_bytes, 96, radius=12))

        self.lbl_insp_title.setText(s.title or s.path.name)
        self.lbl_insp_artist.setText(s.artist or "Unknown Artist")

        badge_styles = {
            "dbvr": ("CONVERTED .DBVR", "#0E2936", "#38BDF8", "#1A4D66"),
            "zip": ("SOURCE .ZIP", "#2F190C", "#FB923C", "#5E3114"),
            "folder": ("SOURCE FOLDER", "#2F190C", "#FB923C", "#5E3114"),
            "rb3con": ("SOURCE .RB3CON", "#241438", "#C084FC", "#46266E"),
        }
        b_txt, b_bg, b_fg, b_bd = badge_styles.get(s.kind, (s.kind.upper(), BG_ELEVATED, FG_MUTED, BORDER_SUBTLE))
        self.lbl_insp_badge.setText(b_txt)
        self.lbl_insp_badge.setStyleSheet(
            f"background-color: {b_bg}; color: {b_fg}; border: 1px solid {b_bd}; "
            "border-radius: 6px; padding: 2px 8px; font-size: 10.5px; font-weight: 700;"
        )
        self.lbl_insp_badge.setVisible(True)

        self.lbl_insp_warn.setText(s.warning)
        self.lbl_insp_warn.setVisible(bool(s.warning))

        # Show one-click mod.io copy bar for .dbvr items, or per-song Stage Override bar for Input items
        is_dbvr = s.kind == "dbvr"
        self.modio_bar.setVisible(is_dbvr)
        self.stage_override_bar.setVisible(not is_dbvr)
        if not is_dbvr:
            self._sync_song_stage_bar(s)

        self._meta_labels["song_id"].setText(s.song_id or "Generated on convert")
        genre_txt = s.genre + (f" ({s.year})" if s.year else "")
        self._meta_labels["genre"].setText(genre_txt or "—")
        self._meta_labels["charter"].setText(s.charter or "—")
        if s.kind == "dbvr":
            self._meta_captions["scene"].setText("Stage")
            self._meta_labels["scene"].setText(s.environment or "—")
        else:
            self._meta_captions["scene"].setText("Format")
            self._meta_labels["scene"].setText(FORMAT_FRIENDLY.get(s.source_format, s.source_format or "—"))
        self._meta_labels["drumless"].setText("Yes (drumless + drums)" if s.has_drumless else "No (full mix)")
        self._meta_labels["audio"].setText(s.audio_info or "—")
        self._meta_labels["size"].setText(_fmt_size(s.size_bytes))

        auto_on = bool(self.sw_auto_diffs.isChecked())
        highest_native_idx = -1
        for idx, d in enumerate(DIFFICULTY_ORDER):
            if d in s.difficulty_note_counts:
                highest_native_idx = idx

        for idx, d in enumerate(DIFFICULTY_ORDER):
            dcard = self._diff_cards[d]
            lbl = self._diff_status_labels[d]
            if d in s.difficulty_note_counts:
                cnt = s.difficulty_note_counts[d]
                tag = "Packed" if s.kind == "dbvr" else "Native"
                dcard.setProperty("state", "packed")
                lbl.setText(f"{cnt:,} notes · {tag}")
                lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 600; color: {SUCCESS};")
            elif s.kind == "dbvr":
                dcard.setProperty("state", "none")
                lbl.setText("Not included")
                lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 600; color: {FG_MUTED};")
            elif s.kind == "rb3con":
                dcard.setProperty("state", "none")
                lbl.setText("After Onyx unpack")
                lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 600; color: {FG_MUTED};")
            elif auto_on and highest_native_idx > idx:
                dcard.setProperty("state", "autogen")
                lbl.setText("Will auto-generate")
                lbl.setStyleSheet("font-size: 11.5px; font-weight: 600; color: #38BDF8;")
            else:
                dcard.setProperty("state", "none")
                lbl.setText("Not in chart")
                lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 600; color: {FG_MUTED};")
            dcard.style().unpolish(dcard)
            dcard.style().polish(dcard)

        self.txt_contents.setPlainText(
            "\n".join(s.embedded_files) if s.embedded_files else "(No file listing available)"
        )

    # ------------------------------------------------------------------ One-Click mod.io Copy Helpers
    def current_modio_name(self) -> str:
        if self._current_summary is None:
            return ""
        s = self._current_summary
        return f"{(s.artist or 'Unknown Artist').strip()} - {(s.title or s.path.stem).strip()}"

    def current_modio_summary(self) -> str:
        if self._current_summary is None:
            return ""
        s = self._current_summary
        name = self.current_modio_name()
        if s.has_difficulties:
            diffs = list(DIFFICULTY_ORDER)
        elif s.single_difficulty:
            diffs = [s.single_difficulty]
        else:
            diffs = [d for d in DIFFICULTY_ORDER if d in s.difficulty_note_counts] or ["expert"]
        diff_txt = " ".join(f"- {DIFF_LABELS[d]}" for d in DIFFICULTY_ORDER if d in diffs)
        return f"{name} | Difficulty: {diff_txt}"

    def _flash_copied(self, btn: QPushButton, original_text: str) -> None:
        btn.setText("✓ Copied")
        btn.setProperty("copied", True)
        btn.style().unpolish(btn)
        btn.style().polish(btn)

        def reset() -> None:
            btn.setText(original_text)
            btn.setProperty("copied", False)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        QTimer.singleShot(1300, reset)

    def _copy_modio_name(self) -> None:
        text = self.current_modio_name()
        if text:
            QApplication.clipboard().setText(text)
            self._flash_copied(self.btn_copy_name, "Copy Name")

    def _copy_modio_summary(self) -> None:
        text = self.current_modio_summary()
        if text:
            QApplication.clipboard().setText(text)
            self._flash_copied(self.btn_copy_summary, "Copy Summary")

    # ------------------------------------------------------------------ Logging & Actions
    def show_help_dialog(self) -> None:
        dlg = QuickGuideDialog(self)
        dlg.exec()

    def _clear_log(self) -> None:
        self.txt_log.clear()

    def _append_log(self, line: str) -> None:
        color = "#CBD5E1"
        if "[OK]" in line:
            color = "#4ADE80"
        elif "[SKIPPED]" in line or "[CANCELLED]" in line:
            color = "#FBBF24"
        elif "[ERROR]" in line or "FATAL" in line:
            color = "#F87171"
        elif "[USB]" in line:
            color = "#38BDF8"

        safe = html.escape(line)
        self.txt_log.append(f'<span style="color:{color}; white-space:pre-wrap;">{safe}</span>')
        if not self._log_open:
            self._has_unread_logs = True
            self.btn_log_toggle.setText("Log ▴ •")

    def _set_busy(self, busy: bool) -> None:
        self.btn_convert.setEnabled(not busy)
        self.btn_sync.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)

    def _selected_usb_arg(self) -> str | None:
        return self._usb_label_to_value.get(self.cmb_usb.currentText())

    def _on_progress(self, cur: int, tot: int, status: str) -> None:
        self.progress.setMaximum(max(1, tot))
        self.progress.setValue(cur)
        self.lbl_status.setText(status)

    def _on_worker_finished(self, status_text: str, switch_to_output: bool, popup: object) -> None:
        self._set_busy(False)
        self.lbl_status.setText(status_text)
        self._inspect_cache.clear()
        self._thumb_cache.clear()
        self.refresh_all_lists()
        if switch_to_output and self.list_output.count() > 0:
            self.select_tab(1)
            self.list_output.setCurrentRow(0)
        if popup is not None:
            title, msg = popup  # type: ignore[misc]
            if "Error" in title:
                QMessageBox.critical(self, title, msg)
            else:
                QMessageBox.information(self, title, msg)

    def start_conversion(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        in_dir = Path(self.ent_input.text().strip()).resolve()
        in_dir.mkdir(parents=True, exist_ok=True)
        pending = [
            p for p in in_dir.iterdir() if not p.name.startswith(".") and p.name.lower() != "readme.txt"
        ]
        if not pending:
            ans = QMessageBox.question(
                self,
                "Input Folder Is Empty",
                f"No songs were found in:\n{in_dir}\n\n"
                "Would you like to browse for Chorus Encore (.zip) or Rhythmverse (.rb3con) files now?",
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._add_input_files()
            return

        self.save_settings()
        self._cancel_event.clear()
        self._set_busy(True)
        self.set_log_open(True)
        self.progress.setMaximum(100)
        self.progress.setValue(0)
        self.lbl_status.setText("Starting conversion...")

        onyx_str = self.ent_onyx.text().strip()
        config = ConversionConfig(
            input_dir=in_dir,
            output_dir=Path(self.ent_output.text().strip()).resolve(),
            environment=self.cmb_quick_env.currentText() or "Studio",
            stage_overrides=dict(self._stage_overrides),
            song_id_prefix=self.ent_id_prefix.text().strip() or "AUTO",
            blue_cymbal_mode=BLUE_LABEL_TO_MODE.get(self.cmb_blue_cymbal.currentText(), "auto"),
            auto_difficulties=bool(self.sw_auto_diffs.isChecked()),
            modio_pack=bool(self.sw_modio_pack.isChecked()),
            vorbis_quality=QUALITY_LABEL_TO_INT.get(self.cmb_quality.currentText(), 6),
            onyx_path=Path(onyx_str) if onyx_str else None,
            apps_dir=self.base_dir / "Apps",
            skip_existing=bool(self.sw_skip_existing.isChecked()),
            archive_dir=(self.base_dir / "archive") if self.sw_archive_input.isChecked() else None,
        )
        auto_sync = bool(self.sw_auto_sync_usb.isChecked())
        usb_arg = self._selected_usb_arg()

        def worker() -> None:
            try:
                report = run_batch(
                    config,
                    verbose=False,
                    log_callback=self._signals.log_line.emit,
                    progress_callback=self._signals.progress.emit,
                    cancel_event=self._cancel_event,
                )
                summary_line = f"Done: {len(report.succeeded)} succeeded, {len(report.skipped)} skipped."
                self._signals.log_line.emit("=" * 72)
                self._signals.log_line.emit(summary_line)

                if auto_sync and not self._cancel_event.is_set():
                    if usb_arg is None and not list_removable_drives():
                        self._signals.log_line.emit(
                            "[USB] No removable USB drive connected — skipped auto-sync "
                            "(plug in your PS5 USB drive and click 'Sync to USB' anytime)."
                        )
                    else:
                        try:
                            res = sync_to_usb(config.output_dir, usb_drive=usb_arg)
                            self._signals.log_line.emit(
                                f"[USB] Synced to {res.target_dir}: {len(res.copied)} copied, "
                                f"{len(res.up_to_date)} up-to-date."
                            )
                        except Exception as exc:
                            self._signals.log_line.emit(f"[ERROR] USB sync failed: {exc}")

                self._signals.finished.emit(summary_line, len(report.succeeded) > 0, None)
            except Exception as exc:
                self._signals.log_line.emit(f"[ERROR] {exc}")
                self._signals.finished.emit(f"Error: {exc}", False, ("Conversion Error", str(exc)))

        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()

    def stop_conversion(self) -> None:
        self._cancel_event.set()
        self.lbl_status.setText("Stopping after current song...")
        self.btn_stop.setEnabled(False)

    def start_usb_sync(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        out_dir = Path(self.ent_output.text().strip()).resolve()
        if not out_dir.is_dir() or not discover_output_dbvr_files(out_dir):
            QMessageBox.information(
                self,
                "No Converted Songs",
                f"No .dbvr files were found in:\n{out_dir}\n\nConvert songs first, then click Sync to USB.",
            )
            return

        self.save_settings()
        self._set_busy(True)
        self.set_log_open(True)
        self.lbl_status.setText("Syncing to USB...")
        usb_arg = self._selected_usb_arg()

        def worker() -> None:
            try:
                res = sync_to_usb(out_dir, usb_drive=usb_arg)
                self._signals.log_line.emit(
                    f"[USB] Target: {res.target_dir} -> {len(res.copied)} copied, "
                    f"{len(res.up_to_date)} already up-to-date."
                )
                for name in res.copied:
                    self._signals.log_line.emit(f"[USB]   -> {name}")
                popup = (
                    "USB Sync Complete",
                    f"Synced to:\n{res.target_dir}\n\n"
                    f"Copied: {len(res.copied)} file(s)\n"
                    f"Already up-to-date: {len(res.up_to_date)} file(s)\n\n"
                    "Safely eject your USB drive and plug it into your PS5!",
                )
                self._signals.finished.emit(f"USB sync complete ({len(res.copied)} copied)", False, popup)
            except Exception as exc:
                self._signals.log_line.emit(f"[ERROR] USB sync failed: {exc}")
                popup = (
                    "USB Sync Notice",
                    f"{exc}\n\nTip: Plug in a FAT32/exFAT USB drive, click Refresh next to PSVR2 USB, "
                    "or click Pick Folder... to choose a folder manually.",
                )
                self._signals.finished.emit("USB sync failed", False, popup)

        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()


def launch_gui() -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    _apply_dark_palette(app)
    app.setStyleSheet(APP_STYLESHEET)

    font = QFont("Segoe UI Variable Text", 9)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)

    win = DrumBeatsGUI()
    win.showMaximized()
    app.exec()
