#!/usr/bin/env python3
"""DrumBeats VR Auto Converter CLI.

Converts Chorus Encore (.zip / folders) and Rhythmverse (.rb3con via Onyx CLI)
drum charts placed in `./input` into ready-to-play PSVR2 `.dbvr` files in
`./output`, with optional direct sync to a USB drive's `DRUMBEATSVR` folder.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dbvr_auto.dbvr_format import ENV_TO_GAME_ENV, STAGE_RANDOM
from dbvr_auto.pipeline import ConversionConfig, print_summary, run_batch
from dbvr_auto.usb_sync import list_removable_drives, sync_to_usb

BASE_DIR = Path(__file__).resolve().parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="convert_songs.py",
        description=(
            "Convert Chorus Encore (.zip / song folders) and Rhythmverse (.rb3con) "
            "drum charts into DrumBeats VR (.dbvr) packages for PSVR2."
        ),
    )
    parser.add_argument(
        "-i",
        "--input",
        "--incoming",
        dest="input_dir",
        type=Path,
        default=BASE_DIR / "input",
        help="Input folder containing source charts (default: ./input)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=BASE_DIR / "output",
        help="Output folder for converted .dbvr files (default: ./output)",
    )
    parser.add_argument(
        "--env",
        default="Studio",
        choices=[STAGE_RANDOM, *sorted(ENV_TO_GAME_ENV.keys())],
        help="DrumBeats VR stage/environment, or 'Random' to assign a random stage per song (default: Studio)",
    )
    parser.add_argument(
        "--id-prefix",
        default="AUTO",
        help="Prefix for deterministic leaderboard SongIDs, e.g. AUTO -> AUTO12345 (default: AUTO)",
    )
    parser.add_argument(
        "--blue-cymbal",
        default="auto",
        choices=("auto", "ride", "left"),
        help=(
            "How 4-lane Pro Drums Blue Cymbal maps to DrumBeats VR: "
            "'auto' (groove -> Ride 60, isolated crash -> Left Cymbal 77), "
            "'ride' (always 60), or 'left' (always 77). Default: auto"
        ),
    )
    parser.add_argument(
        "--no-auto-difficulties",
        action="store_true",
        help=(
            "Disable automatic generation of missing Easy/Medium/Hard charts "
            "(pack only native difficulties present in the source chart)"
        ),
    )
    parser.add_argument(
        "--no-modio-pack",
        action="store_true",
        help=(
            "Output flat .dbvr files directly into ./output instead of creating "
            "per-song mod.io upload folders (.dbvr + .zip + cover + modio_info.txt)"
        ),
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=6,
        choices=range(1, 10),
        metavar="1-9",
        help="OGG Vorbis quality level for FFmpeg (default: 6 ~ 192 kbps)",
    )
    parser.add_argument(
        "--ffmpeg-path",
        type=Path,
        default=None,
        help="Optional explicit path to ffmpeg.exe (otherwise uses PATH or bundled FFmpeg)",
    )
    parser.add_argument(
        "--onyx-path",
        type=Path,
        default=None,
        help="Optional explicit path to onyx.exe for unpacking .rb3con files",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip songs whose output .dbvr already exists in ./output",
    )
    parser.add_argument(
        "--archive-input",
        "--archive-incoming",
        dest="archive_input",
        action="store_true",
        help="Move successfully converted source files from ./input into ./archive",
    )
    parser.add_argument(
        "--sync-usb",
        action="store_true",
        help="After converting, sync ./output/*.dbvr to a connected USB drive's DRUMBEATSVR folder",
    )
    parser.add_argument(
        "--usb-drive",
        default=None,
        help="Explicit USB drive letter or path for --sync-usb (e.g. E: or E:\\DRUMBEATSVR)",
    )
    parser.add_argument(
        "--force-usb-sync",
        action="store_true",
        help="Overwrite matching .dbvr files on USB even when size/timestamp match",
    )
    parser.add_argument(
        "--list-usb",
        action="store_true",
        help="List detected removable USB drives and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Ensure Unicode song titles don't crash older Windows cp1252 consoles
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_usb:
        drives = list_removable_drives()
        if not drives:
            print("No removable USB drives detected.")
        else:
            print("Detected removable USB drives:")
            for d in drives:
                tag = " [has DRUMBEATSVR folder]" if d.has_dbvr_folder else ""
                label = f" ({d.label})" if d.label else ""
                print(f"  - {d.root}{label}{tag}")
        return 0

    config = ConversionConfig(
        input_dir=args.input_dir.resolve(),
        output_dir=args.output.resolve(),
        environment=args.env,
        song_id_prefix=args.id_prefix,
        blue_cymbal_mode=args.blue_cymbal,
        auto_difficulties=not args.no_auto_difficulties,
        modio_pack=not args.no_modio_pack,
        vorbis_quality=args.quality,
        ffmpeg_path=args.ffmpeg_path,
        onyx_path=args.onyx_path,
        apps_dir=BASE_DIR / "Apps",
        skip_existing=args.skip_existing,
        archive_dir=(BASE_DIR / "archive") if args.archive_input else None,
    )

    try:
        report = run_batch(config, verbose=True)
    except Exception as exc:
        print(f"FATAL ERROR: {exc}", file=sys.stderr)
        return 1

    print_summary(report)

    if args.sync_usb:
        try:
            sync_res = sync_to_usb(
                config.output_dir,
                usb_drive=args.usb_drive,
                force=args.force_usb_sync,
            )
            print(f"USB Sync -> {sync_res.target_dir}")
            print(f"  Copied     : {len(sync_res.copied)} file(s)")
            for name in sync_res.copied:
                print(f"    -> {name}")
            print(f"  Up-to-date : {len(sync_res.up_to_date)} file(s)")
        except Exception as exc:
            print(f"USB SYNC ERROR: {exc}", file=sys.stderr)
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
