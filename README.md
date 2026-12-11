# Playlist Scraper

Paste TikTok or Instagram Reels links (or upload video files) and get back every song in them, with
Spotify / YouTube Music / Apple Music links and CSV or text exports.

![screenshot](screenshot.png)

## How it finds songs

It uses four sources and merges the results, removing duplicates:

| Source | What it catches |
|---|---|
| **Audio (Shazam)** | Identifies the songs in the soundtrack, 10 seconds at a time, so it catches every song in a montage, not just the first. Usually the most reliable source. |
| **On-screen text (OCR)** | Song lists written on the video: "1. Bye bye bye", "Midnight City - M83", with or without artists. |
| **Caption** | Song lists in the post description (numbered lists, `-`/`–`/`by` separators). Hashtags, mentions, links and emoji are stripped. |
| **Post metadata** | The "sound" TikTok attaches to the video, if it's a real song. |

Each song is tagged with the source(s) that found it. A song found by more than one source is more likely to be right.

**Catalog check.** Text from the screen and caption is looked up in Apple's free iTunes catalog. That fixes OCR misspellings ("Vis Jackson" → *Ms. Jackson*), adds the artist when the video only shows titles, prefers the original recording over covers, karaoke and remixes, and drops readings that aren't songs at all. When most of the songs come from one year (for example "songs turning 25 this year"), that year is used to pick the right version of a common title. A clear "Song - Artist" line that isn't in the catalog is kept, marked **unverified**.

**About speed.** Shazam's free service only accepts a request every so often and refuses the rest. To work around that, the app checks a sample of the audio first and only fills in the parts where the song seems to change. If Shazam keeps refusing for more than about 2½ minutes, the app stops and tells you how much of the audio it got through; on-screen text usually covers the rest. Running several videos back to back uses up Shazam's allowance faster.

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
- OCR works best on clear overlay text. Fancy fonts, handwriting, or text that's only on screen for a moment can be missed.
- If the catalog check can't be reached, text results are shown unchecked and may contain misreadings. The app says so when that happens.
- Use it for your own music discovery, and respect the platforms' terms and creators' content.

## Project layout

```
app.py                  Flask web UI + background jobs
cli.py                  command-line interface
templates/index.html    the page
songscraper/
  fetch.py              yt-dlp download + post metadata
  audio.py              Shazam recognition, coarse-to-fine, rate-limit aware
  ocr.py                frame sampling + Tesseract, voting and junk filtering
  verify.py             iTunes catalog check: fix spellings, add artists, drop non-songs
  textparse.py          "Song - Artist" line parser
  pipeline.py           runs everything, merges/dedupes, exports
```
