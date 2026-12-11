"""Download a TikTok / Instagram Reel (or anything yt-dlp supports) plus its metadata."""
from __future__ import annotations

import os
from pathlib import Path

import yt_dlp


class FetchError(RuntimeError):
    pass


def fetch_video(url: str, workdir: Path, cookies_file: str | None = None) -> dict:
    """Download the video into workdir. Returns {'path', 'info'}."""
    workdir.mkdir(parents=True, exist_ok=True)
    cookies_file = cookies_file or os.environ.get("SCRAPER_COOKIES")
    opts = {
        "outtmpl": str(workdir / "video.%(ext)s"),
        "format": "best[ext=mp4]/best",
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "noplaylist": True,
        "writeinfojson": False,
        "getcomments": False,
    }
    if cookies_file:
        opts["cookiefile"] = cookies_file
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            path = Path(ydl.prepare_filename(info))
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "instagram" in url.lower() and ("login" in msg.lower() or "cookies" in msg.lower()):
            msg += (
                "\n\nInstagram usually needs you to be logged in. Export your browser "
                "cookies to a cookies.txt file and set SCRAPER_COOKIES=/path/to/cookies.txt "
                "(or upload the video file directly instead)."
            )
        raise FetchError(msg) from e
    if not path.exists():
        # yt-dlp sometimes remuxes to a different extension
        candidates = sorted(workdir.glob("video.*"))
        if not candidates:
            raise FetchError("Download finished but no video file was found.")
        path = candidates[0]
    return {"path": path, "info": info}


def metadata_songs(info: dict) -> list[dict]:
    """The 'sound' attached to the post (TikTok exposes it; Reels sometimes do)."""
    title = info.get("track") or ""
    artist = info.get("artist") or info.get("creator") or ""
    if isinstance(info.get("artists"), list) and info["artists"]:
        artist = ", ".join(info["artists"])
    if not title:
        return []
    if title.lower().startswith("original sound") or title.lower().startswith("som original"):
        return []  # creator's own audio — Shazam will do better
    return [{"title": title, "artist": artist, "raw": f"{title} - {artist}"}]


def caption_text(info: dict) -> str:
    parts = [info.get("title") or "", info.get("description") or ""]
    # dedupe — for TikTok title and description are often the same string
    seen, out = set(), []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return "\n".join(out)
