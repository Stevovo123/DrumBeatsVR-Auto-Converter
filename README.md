# DrumBeats VR Auto Converter

Convert **Chorus Encore** (`.zip` / song folders) and **RhythmVerse** (`.rb3con`) drum charts directly into ready-to-play **DrumBeats VR** (`.dbvr`) custom song packages for **PSVR2 (PS5)**, **PCVR (Steam)**, and **Meta Quest** — with zero manual MIDI editing, audio mixing, or packing.

> **[Download Latest Windows Release (`DrumBeatsVR_Converter_Win64.zip`)](https://github.com/Stevovo123/DrumBeatsVR-Auto-Converter/releases/latest)** — Standalone Windows app (no Python or FFmpeg installation required)
>
> **[Read the Quick & Easy Visual Guide (Chart Manager + PSVR2 + mod.io)](GUIDE.md)**

![DrumBeats VR Auto Converter Output Library](docs/screenshots/guide_03_output_modio.png)

---

## Key Features

- **Modern Windows 11 Desktop UI (Qt 6)** — Drag-and-drop `.zip`, `.rb3con`, or song folders straight onto the window, preview album art & metadata, and inspect note counts before converting.
- **Direct `.dbvr` v1 Packing** — Generates official `.dbvr` containers directly in Python without clicking through `DBVRPacker.exe` (100% compatible with the official Packer).
- **Automatic Musical Difficulty Generation** — Keeps all native charter difficulties untouched (including Expert 1:1) and musically generates playable **Easy, Medium, and Hard** charts when lower difficulties are missing.
- **Main-Screen Stage Picker + `Random` + Per-Song Overrides** — Pick a global stage, choose **`Random`** (shuffled across all 8 venues without immediate repeats), or override individual songs in the Input Queue.
- **High-Quality Audio & Automatic Drumless Mode (FFmpeg)** — Encodes **High (~192 kbps)** 44.1 kHz stereo Vorbis audio + a 30-second in-game preview. Automatically packs `drumless.ogg` + `drums.ogg` whenever isolated drum stems exist.
- **One-Click mod.io Upload Packs** — Creates a per-song folder containing the `.dbvr`, a mod.io-ready **`.zip`**, your untouched original album cover, and `modio_info.txt`, plus one-click **`Copy Name`** / **`Copy Summary`** buttons in the Inspector.
- **Direct PSVR2 USB Sync** — Auto-detects FAT32/exFAT removable USB drives and copies only flat `.dbvr` files into `<USB>:\DRUMBEATSVR\`.

---

## Quick Start (Windows)

### Option 1: Standalone Windows App (Recommended)
1. Download **`DrumBeatsVR_Converter_Win64.zip`** from the **[Latest Release](https://github.com/Stevovo123/DrumBeatsVR-Auto-Converter/releases/latest)**.
2. Unzip the folder anywhere on your PC and double-click **`DrumBeatsVR_Converter.exe`**.
   *(First launch: if Windows SmartScreen appears because the app is unsigned, click **More info → Run anyway**.)*
3. Follow the **[Quick & Easy Visual Guide](GUIDE.md)** to connect **[Chart Manager](https://chartmanager.app/)**, convert songs, sync to PS5 USB, or upload to mod.io!

### Option 2: Run from Python Source
1. Install **Python 3.10+** from [python.org/downloads](https://www.python.org/downloads/) *(check **"Add python.exe to PATH"**)*.
2. Clone or download this repository.
3. Double-click **`Setup.bat`** (installs `mido`, `Pillow`, `PySide6-Essentials`, and bundled `FFmpeg`).
4. Double-click **`Launch_GUI.bat`**.

### Building the Standalone `.exe` Yourself
Run **`build_exe.bat`** (installs PyInstaller if needed and outputs `dist\DrumBeatsVR_Converter\DrumBeatsVR_Converter.exe` + `dist\DrumBeatsVR_Converter_Win64.zip`).

---

## Command-Line Usage

You can also run batch conversions headlessly via `convert_songs.py` (or **`Run_Converter.bat`**):

```powershell
# Convert all songs in ./input to ./output
py -3 convert_songs.py

# Convert with Random stages and sync straight to your PS5 USB drive
py -3 convert_songs.py --env Random --sync-usb

# Common options
py -3 convert_songs.py --input D:\Charts --output D:\DBVR --env Synthwave --usb-drive E: --sync-usb
py -3 convert_songs.py --no-auto-difficulties   # Pack native difficulties only
py -3 convert_songs.py --no-modio-pack          # Output flat .dbvr files (no per-song mod.io folder)
py -3 convert_songs.py --blue-cymbal ride       # auto | ride | left
py -3 convert_songs.py --quality 6              # OGG Vorbis quality 1-9 (default: 6 ~ 192 kbps)
py -3 convert_songs.py --skip-existing          # Skip already-converted .dbvr files
py -3 convert_songs.py --archive-input          # Move converted inputs to ./archive
py -3 convert_songs.py --list-usb               # List detected removable USB drives
```

---

## DrumBeats VR MIDI Mapping

Exports Type 1, 2-track, 480 PPQ per-difficulty `.mid` files following the official DrumBeats VR specification:

| MIDI Note | Drum / Cymbal | Notes |
|---:|---|---|
| `35` | Golden Notes | Star Power / Overdrive phrase duration |
| `36` | Kick | Includes Expert+ double kick (`32` / `95`) |
| `38` | Snare | `velocity=1` ghost notes, `100` normal, `127` accent |
| `51` | Closed Hi-Hat | Yellow cymbal |
| `55` | Open Hi-Hat | Phase Shift open hi-hat sysex |
| `60` | Ride | Blue cymbal groove (or always with `--blue-cymbal ride`) |
| `65` | Low Tom (Floor) | Green tom (`112` in RB MIDI) |
| `69` | Mid Tom | Blue tom (`111` in RB MIDI) |
| `71` | High Tom | Yellow tom (`110` in RB MIDI) |
| `77` | Left Cymbal | Isolated Blue cymbal crash (or always with `--blue-cymbal left`) |
| `79` | Right Cymbal | Green cymbal |

---

## Running Tests

```powershell
py -3 -m pytest -v
```

## License

Released under the [MIT License](LICENSE).
