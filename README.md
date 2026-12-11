# Playlist Scraper

Paste TikTok or Instagram Reels links (or upload video files) and get back every song in them, with
Spotify / YouTube Music / Apple Music links and CSV or text exports.

![screenshot](screenshot.png)

## How it finds songs

It uses four sources and merges the results, removing duplicates:

| Source | What it catches |
|---|---|
| **Audio (Shazam)** | Slides a 12-second window across the soundtrack and identifies each chunk, so it catches every song in a montage, not just the first. Usually the most reliable source. |
| **On-screen text (OCR)** | "Songs for a late night drive: 1. Midnight City - M83 …" overlays. Samples 1 frame per second and keeps lines that look like `Song - Artist` or `Song by Artist`. |
| **Caption** | Song lists in the post description (numbered lists, `-`/`–`/`by` separators). Hashtags, mentions, links and emoji are stripped. |
| **Post metadata** | The "sound" TikTok attaches to the video (skipped when it's just "original sound"). |

Each song is tagged with the source(s) that found it. A song found by more than one source is more likely to be right.

## Setup

You need Python 3.10+, **ffmpeg**, and **Tesseract OCR**.

macOS:
```bash
brew install ffmpeg tesseract
```

Ubuntu/Debian:
```bash
sudo apt install ffmpeg tesseract-ocr
```

Windows (PowerShell). After this, close and reopen PowerShell:
```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Git.Git
winget install -e --id Gyan.FFmpeg
winget install -e --id UB-Mannheim.TesseractOCR
```
The app finds Tesseract in its default install folder, so you don't need to add it to PATH.

Then:
```bash
cd playlist-scraper
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

On Windows, use `py` and call the venv's Python directly (this avoids PowerShell's script-blocking policy):
```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

## Use it

**Web app**
```bash
python app.py
```
Open http://127.0.0.1:5000, then paste links (one per line) or upload videos.

**Command line**
```bash
python cli.py "https://www.tiktok.com/@user/video/123..." "https://www.instagram.com/reel/abc/" --csv playlist.csv
```
Options: `--no-audio`, `--no-ocr`, `--no-caption`, `--json`, `--cookies cookies.txt`. You can pass local video files instead of URLs.

**Turning it into a real playlist:** click "Download text list" (or "Copy list") and paste it into
[TuneMyMusic](https://www.tunemymusic.com) or [Soundiiz](https://soundiiz.com). They convert a text list into a Spotify, Apple Music or YouTube Music playlist.

## Instagram notes

Instagram often blocks downloads from people who aren't logged in. If a Reel fails:
1. Install a "Get cookies.txt LOCALLY" browser extension, open instagram.com while logged in, and export `cookies.txt`.
2. Run `SCRAPER_COOKIES=/path/to/cookies.txt python app.py` (or use `--cookies` on the CLI).

Or save the Reel to your device and upload the file.

If TikTok or Instagram downloads start failing, update yt-dlp, because those sites change often:
```bash
pip install -U yt-dlp
```

## Caveats

- Audio recognition uses an unofficial Shazam client (`shazamio`). It works well, but it isn't a supported API and could break or rate-limit.
- With `Song - Artist` text, there's no way to tell which side is the song. The app assumes `Song - Artist`, the usual playlist-post format. The search links work either way.
- OCR works best on clear overlay text. Fancy fonts or text that moves quickly can be missed or misread.
- Use it for your own music discovery, and respect the platforms' terms and creators' content.

## Project layout

```
app.py                  Flask web UI + background jobs
cli.py                  command-line interface
templates/index.html    the page
songscraper/
  fetch.py              yt-dlp download + post metadata
  audio.py              Shazam recognition over sliding windows
  ocr.py                frame sampling + Tesseract, fuzzy de-noising
  textparse.py          "Song - Artist" line parser
  pipeline.py           runs everything, merges/dedupes, exports
```
