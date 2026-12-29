# DrumBeats VR Custom Songs — Quick & Easy Guide

Convert drum charts from **Chorus Encore** and **RhythmVerse** into ready-to-play **DrumBeats VR** (`.dbvr`) songs in a few clicks — no MIDI editing, no audio mixing, and no manual packing.

---

## What You Need (2 Free Windows Apps)

1. **Chart Manager** — Search, preview, and download drum songs from Chorus Encore & RhythmVerse (and import Spotify playlists!): [chartmanager.app](https://chartmanager.app/)
2. **DrumBeats VR Auto Converter** — Download & unzip **[`DrumBeatsVR_Converter_Win64.zip`](https://github.com/Stevovo123/DrumBeatsVR-Auto-Converter/releases/latest)** *(standalone — no Python or FFmpeg install needed)*.
3. *(PSVR2 only)* A **FAT32 or exFAT** USB flash drive.

---

## One-Time Setup (2 Minutes)

1. Unzip **`DrumBeatsVR_Converter_Win64.zip`** and double-click **`DrumBeatsVR_Converter.exe`**.
   *(First time only: if Windows SmartScreen pops up, click **More info → Run anyway**.)*

![DrumBeats VR Auto Converter welcome screen](docs/screenshots/guide_00_welcome.png)

2. Open **Chart Manager**, go to its **Settings**, and set its **Songs folder** to your converter's **`input`** folder (for example, `C:\DrumBeatsVR_Converter\input`).
   *Tip: Click **Open Input Folder** in the converter and copy the address bar path!*
3. *(Optional)* Open the **Settings** tab in DrumBeats VR Auto Converter and change **Leaderboard Song ID Prefix** (`AUTO`) to your own 3–6 letter tag if you plan to upload to mod.io. Everything else is already pre-configured for you!

![Settings tab with recommended defaults enabled](docs/screenshots/guide_04_settings.png)

---

## Step 1: Download Drum Songs in Chart Manager

1. Open **Chart Manager → Settings** and select the same **`input`** folder (for example, `C:\DrumBeatsVR_Converter\input`) you did previously.

![Chart Manager Settings with Songs folder set to C:\DrumBeatsVR_Converter\input](docs/screenshots/chart_manager_01_settings.jpg)

2. Open **Chart Manager → Search** and turn on the **Drums** filter.

![Chart Manager Search with the Drums filter selected](docs/screenshots/chart_manager_02_search_drums.jpg)

3. Click **Play** on any album cover to preview the song, then click **Download** *(or paste a public **Spotify playlist** link to grab a whole setlist at once)*.
4. Chart Manager automatically extracts `.zip` and converts Rock Band `.rb3con` files straight into your converter's `input` folder.

---

## Step 2: Pick Stages & Convert

1. Switch to **DrumBeats VR Auto Converter** and click **Refresh** in **Input Queue**. Songs you've downloaded via Chart Manager will automatically appear.
2. Choose your **Stage** in the top bar — pick a favorite venue or choose **`Random`** to mix it up automatically.
   - *Want a specific song on a specific stage?* Click that song and change **`Song Stage`** on the right.
3. *(PSVR2)* Plug in your USB drive and leave **PSVR2 USB** on *Auto-detect* (or click **Refresh** to select it).
4. Click **`Convert Songs`**.

![Input Queue with Random global stage and per-song Synthwave override](docs/screenshots/guide_01_input_stages.png)

The app automatically converts the drum charts, generates any missing Easy/Medium/Hard difficulties, encodes **High (~192 kbps)** audio (with **Drumless Mode** whenever stems exist), packs mod.io folders, and syncs `.dbvr` files straight to your PS5 USB drive!

![Completed conversion showing Activity Log and USB sync](docs/screenshots/guide_02_convert_log.png)

---

## Step 3: Play in VR

### PlayStation 5 / PSVR2
1. Safely eject your USB drive *(click **`Sync to USB`** first if it wasn't plugged in during conversion)*.
2. Plug the USB drive into your PS5 and launch **DrumBeats VR**.
3. Go to **Main Menu → Play → Custom**.

### PCVR (Steam)
- **Play immediately:** In **Output Library**, click a song → **`Open Song Folder`**, and copy the **`.dbvr`** file into:
  ```text
  <SteamLibrary>\steamapps\common\DrumBeatsVR\DrumBeatsVR-BETA\DrumBeatsVR\Songs
  ```
  Launch DrumBeats VR → **Main Menu → Play → Custom**.
- **Or via mod.io:** Upload in Step 4, then go to **Main Menu → More Songs** in-game and subscribe.

### Meta Quest
1. Upload your converted song to **mod.io** (Step 4 below).
2. In DrumBeats VR on Quest, open **Main Menu → More Songs**, subscribe to your song, then play under **Main Menu → Play → Custom**.

---

## Step 4: Upload to mod.io (Optional — ~30 Seconds)

*Always test your song in-game first to confirm sync and playability!*

1. Open the **Output Library** tab, select your song, and click **`Open Folder`**.
2. Go to [mod.io/g/drumbeats-vr](https://mod.io/g/drumbeats-vr) and click **Add Song**.
3. Paste the fields straight from the Inspector:
   - **Name:** Click **`Copy Name`** → paste
   - **Summary:** Click **`Copy Summary`** → paste
   - **Cover Image:** Drag in `album.jpg` / `album.png` from the opened folder
   - **Mod File:** Drag in the **`.zip`** file *(not the raw `.dbvr`)* from the opened folder

![Output Library with one-click mod.io Copy Name, Copy Summary, and Open Folder buttons](docs/screenshots/guide_03_output_modio.png)

---

## FAQ

### Q: How does Auto-generate missing difficulties work? Does it change Expert?
- **A: Expert (and any difficulty the charter created) is never edited musically** — every hit, ghost note, accent, and timing stays 1:1.
- Many Chorus Encore songs only include **Expert**. With **Auto Diffs** ON, the converter automatically generates playable **Easy, Medium, and Hard** charts downward from Expert so DrumBeats VR shows all 4 difficulty options in-game.

### Q: How does Drumless Mode work?
A: - If a downloaded song includes separated instrument stems (very common on **RhythmVerse** charts), the converter automatically packs `drumless.ogg` + `drums.ogg` and marks the song **`DRUMLESS`**. DrumBeats VR then lets you mute the original drums while you play.
- Single-track songs still work great using `full_mix.ogg`.

### Q: What is inside each song's mod.io upload folder?
A: With **mod.io Folder** ON (default), each song gets its own folder in `output/<Artist> - <Title>/`:
- `XXXX12345_Artist-Title.dbvr` — the raw game file (used by **Sync to USB**)
- `XXXX12345_Artist-Title.zip` — the zipped `.dbvr` ready to upload to mod.io
- `album.jpg` / `album.png` — your original untouched album art (falls back to `cover.png` if none existed)
- `modio_info.txt` — saved copy of the mod.io Name & Summary

*USB Sync ignores `.zip`, `.txt`, and images — it copies only the flat `.dbvr` files to your PS5 USB drive.*

### Q: What do the 5 switches in Settings do?
A: All 5 are ON by default for a hands-off experience:
- **Auto-generate missing difficulties:** Creates Easy/Medium/Hard for Expert-only charts.
- **Create mod.io upload folder:** Outputs per-song folders with `.zip`, cover art, and `modio_info.txt`. Turn OFF for flat `.dbvr` files only.
- **Skip existing `.dbvr` files:** Skips songs already in `output/`.
- **Archive processed inputs:** Moves converted source files from `input/` to `archive/` to keep your queue tidy.
- **Auto-sync to USB after convert:** Copies new `.dbvr` files to your connected PS5 USB drive automatically (skips quietly if no USB is plugged in).

### Q: How do `Random` stages and per-song stage overrides work?
A: - Choosing **`Random`** in the top **Stage** dropdown assigns a random stage to each song from all 8 venues (`Arctic`, `Haunted Asylum`, `Hell`, `Highschool`, `Moon`, `Ocean`, `Studio`, `Synthwave`), shuffling them so consecutive songs in a batch don't repeat.
- Clicking any song in **Input Queue** lets you override its **`Song Stage`** individually (marked with a `Stage: ...` pill). Overrides are saved automatically and can be cleared anytime with **`Reset`**.

### Q: My song disappeared from Input Queue — how do I re-convert it with different settings?
A: Because **Archive processed inputs** is ON, the original file was moved into the `archive/` folder next to `DrumBeatsVR_Converter.exe`. Move it back to `input/`, turn **Skip existing `.dbvr` files** OFF (or delete the old entry in **Output Library**), and click **Convert Songs**.

### Q: Why was a song skipped with "no drum tracks/notes"?
A: That chart only contained guitar or bass. Enable the **Drums** filter in Chart Manager before downloading.

### Q: Do I need Onyx CLI for RhythmVerse (`.rb3con`) files?
A: - **If you use Chart Manager:** **No!** Chart Manager bundles Onyx and converts `.rb3con` files automatically while downloading.
- **If you drag raw `.rb3con` files directly into the converter:** Click **`○ Onyx Optional`** in the top right (or go to **Settings → Get Onyx**), download `onyx-command-line` from GitHub, unzip `onyx.exe`, and select it once.

### Q: My PS5 doesn't show my USB drive or custom songs
A: 1. Make sure the USB drive is formatted as **FAT32** or **exFAT** (PS5 cannot read NTFS).
2. Make sure your `.dbvr` files sit directly inside `<USB>:\DRUMBEATSVR\` (not inside subfolders and not zipped). Clicking **`Sync to USB`** sets this up automatically.

### Q: What audio quality should I use?
A: **High (~192 kbps)** is the default and gives crisp sound at a reasonable file size. You can adjust it in **Settings** (`Compact ~96 kbps` to `Ultra ~256 kbps`).

### Q: Can I still edit a song in the official DrumBeats VR Packer?
A: Yes! Every `.dbvr` created by this app works natively with the official [Custom Song Packer Utility](https://www.drumbeatsvr.com/customs-packer) (*File → Open → Packed DBVR*).

---

### Helpful Links
- **Chart Manager:** [chartmanager.app](https://chartmanager.app/)
- **DrumBeats VR on mod.io:** [mod.io/g/drumbeats-vr](https://mod.io/g/drumbeats-vr)
- **Official Guides:** [Platform Guide](https://mod.io/g/drumbeats-vr/r/custom-songs-platform-guide) · [Packer Utility Guide](https://mod.io/g/drumbeats-vr/r/using-the-custom-song-packer-utility) · [Charting Guide](https://mod.io/g/drumbeats-vr/r/creating-charts-for-drumbeats-vr-simple)
