# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir spec for DrumBeats VR Auto Converter (Windows x64, Qt 6)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "assets" / "app_icon.ico"), "assets"),
    (str(ROOT / "assets" / "app_icon.png"), "assets"),
]
# Bundle the standalone Windows FFmpeg binary shipped inside imageio-ffmpeg
datas += collect_data_files("imageio_ffmpeg", includes=["binaries/*"])

hiddenimports = [
    "mido.backends.portmidi",
] + collect_submodules("dbvr_auto")

# Trim unused Qt modules and Tcl/Tk so the standalone release stays lean and fast
EXCLUDED_MODULES = [
    "pytest",
    "_pytest",
    "pluggy",
    "numpy",
    "scipy",
    "matplotlib",
    "pandas",
    "unittest",
    "pydoc",
    "doctest",
    "tkinter",
    "_tkinter",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtConcurrent",
    "PySide6.QtDataVisualization",
    "PySide6.QtDBus",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
]

a = Analysis(
    [str(ROOT / "gui_app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=1,
)

# Drop unused large Qt translation catalogs & non-essential image plugins if pulled in
_DROP_DATA_SUBSTRINGS = (
    "translations\\",
    "translations/",
    "qml\\",
    "qml/",
    "qt6pdf",
    "qt6quick",
    "qt6qml",
    "qt6network",
    "qt6opengl",
    "qt6sql",
    "qt6svg",
    "opengl32sw.dll",
    "d3dcompiler_47.dll",
)
a.binaries = [
    b for b in a.binaries
    if not any(tok in b[0].lower() for tok in _DROP_DATA_SUBSTRINGS)
]
a.datas = [
    d for d in a.datas
    if not any(tok in d[0].lower() for tok in _DROP_DATA_SUBSTRINGS)
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DrumBeatsVR_Converter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # Keep UPX disabled to reduce antivirus false positives
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "app_icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DrumBeatsVR_Converter",
)
