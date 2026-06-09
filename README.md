# SoundCloud / YouTube DJ Downloader

A simple macOS desktop app for DJs to **find, preview, download, and prep tracks** from
SoundCloud and YouTube — then send them straight into **rekordbox**.

Built as a friendly GUI on top of the excellent [`yt-dlp`](https://github.com/yt-dlp/yt-dlp),
[`ffmpeg`](https://ffmpeg.org/), and [`mpv`](https://mpv.io/).

> ⚖️ **Use responsibly.** Only download audio you have the right to: your own uploads,
> tracks where the artist enabled downloads, Creative-Commons / royalty-free material, or
> content you otherwise own or have permission to use. Respect SoundCloud's and YouTube's
> Terms of Service and copyright law. This tool is for personal, lawful use — you are
> responsible for how you use it.

---

## Features

- 🔎 **Search** SoundCloud or YouTube right in the app (pick the source with a toggle), or paste a link.
- ▶️ **Instant streaming preview** with a **draggable seek bar** — scrub to any point, even in long DJ mixes. Nothing is downloaded just to listen.
- 🥁 **BPM detection** — shown per track (analyses the first ~2 minutes, so it's fast on long sets).
- ⬇️ **Download** at the best quality the source offers (it always picks the top available bitrate).
- 🎚️ **Format converter** — turn files into **AIFF / WAV / FLAC / ALAC** for rekordbox/CDJ compatibility.
- 🟧 **YouTube → AIFF (CDJ-ready)** — YouTube audio is `opus/webm`, which Pioneer CDJs can't read; the app can auto-convert it to AIFF on save.
- 📀 **Send to rekordbox** — exports a `rekordbox.xml` library bridge (with BPM) you import once.

### A note on audio quality (important)

Streaming platforms only serve **lossy** audio:

| Source | Best available |
|--------|----------------|
| SoundCloud | ~160 kbps AAC (often only 128 kbps) |
| YouTube | ~130 kbps Opus / AAC |

The app already grabs the **highest** stream each platform exposes. **Converting to
FLAC/AIFF does _not_ improve quality** — it only wraps the same lossy audio in a bigger
lossless container (useful for *compatibility*, not fidelity). True lossless only exists
when a SoundCloud uploader enabled an **original-file download**, or when you buy from
stores like Beatport / Bandcamp.

---

## Requirements

- **macOS** (uses the native Aqua UI; tested on macOS 15)
- [Homebrew](https://brew.sh/)
- Python 3.12 (installed via Homebrew below)

The app shells out to these command-line tools (installed by `install.sh`):
`yt-dlp`, `ffmpeg`, `mpv`, `bpm-tools`.

---

## Install

```bash
git clone https://github.com/<your-username>/soundcloud-youtube-dj-downloader.git
cd soundcloud-youtube-dj-downloader
./install.sh
```

`install.sh` installs the command-line tools via Homebrew, a Python 3.12 with Tk, and the
two Python packages (`pygame`, `curl_cffi`). It then builds **`SC Downloader.app`** in the
project folder.

### Run

Double-click **`SC Downloader.app`**, or from the terminal:

```bash
python3.12 sc_downloader.py
```

---

## Usage

1. Choose **Source** (SoundCloud or YouTube).
2. Type in the **search** box → **Search** (or paste a link).
3. **Double-click** a track to stream-preview it; drag the **seek bar** to jump anywhere.
4. Pick a **Quality**, then **⬇ Save to library**.
5. **Find similar** (SoundCloud only) shows related tracks.
6. **Send to rekordbox** to export them with BPM.

**Convert existing files:** pick a target format (AIFF/WAV/FLAC/ALAC), choose files, convert.

### rekordbox import (one-time setup)

1. rekordbox ▸ **Preferences ▸ View ▸ Layout** → tick **rekordbox xml**
2. **Preferences ▸ Advanced ▸ Database ▸ rekordbox xml** → set *Imported Library* to
   `~/Music/SoundCloud/rekordbox.xml`
3. In the left tree, open **rekordbox xml ▸ SC Downloader**, select tracks, right-click ▸
   **Import to Collection**. BPM comes with them.

---

## How it works

- **Search / metadata:** `yt-dlp` (`scsearch`, `ytsearch`, and SoundCloud's `recommended` feed)
- **Preview:** `mpv` streams the resolved audio URL over an IPC socket (instant, seek-able)
- **Download:** `yt-dlp -f bestaudio/best -S abr` (top bitrate), with metadata + artwork
- **BPM:** `ffmpeg` decodes the first ~120 s → piped to `bpm` (bpm-tools)
- **Convert:** `ffmpeg` (`pcm_s16be` AIFF, `pcm_s16le` WAV, `flac`, `alac`)
- **rekordbox:** writes a standard `DJ_PLAYLISTS` XML library

---

## Credits

Standing on the shoulders of [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/),
[bpm-tools](https://www.pogo.org.uk/~mark/bpm-tools/), and [pygame](https://www.pygame.org/).

## License

[MIT](LICENSE)
