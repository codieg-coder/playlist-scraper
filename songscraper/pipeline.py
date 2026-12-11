"""Run every extractor on one video and merge the results into one playlist."""
from __future__ import annotations

import csv
import io
import re
import shutil
import tempfile
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote_plus

from . import fetch
from .textparse import songs_from_text


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)          # (feat. x), [remix]
    s = re.sub(r"\b(feat|ft)\.?\b.*", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _same_song(a: dict, b: dict) -> bool:
    ta, tb = _norm(a["title"]), _norm(b["title"])
    aa, ab = _norm(a.get("artist", "")), _norm(b.get("artist", ""))
    def sim(x, y):
        return SequenceMatcher(None, x, y).ratio() if x and y else 0.0
    # straight match, or title/artist written the other way round
    if sim(ta, tb) > 0.85 and (not aa or not ab or sim(aa, ab) > 0.6):
        return True
    if aa and ab and sim(ta, ab) > 0.85 and sim(aa, tb) > 0.85:
        return True
    return False


# Higher = more trustworthy when the same song comes from several places
_SOURCE_RANK = {"audio": 3, "metadata": 2, "caption": 1, "on-screen": 0}


def merge(groups: dict[str, list[dict]]) -> list[dict]:
    merged: list[dict] = []
    for source, songs in groups.items():
        for s in songs:
            s = {**s, "sources": [source]}
            for m in merged:
                if _same_song(m, s):
                    if source not in m["sources"]:
                        # prefer the spelling from the most reliable source
                        if _SOURCE_RANK[source] > max(_SOURCE_RANK[x] for x in m["sources"]):
                            m.update({k: v for k, v in s.items() if k != "sources" and v})
                        m["sources"].append(source)
                    break
            else:
                merged.append(s)
    for m in merged:
        q = f"{m['title']} {m.get('artist', '')}".strip()
        m["links"] = {
            "spotify": f"https://open.spotify.com/search/{quote_plus(q)}",
            "youtube_music": f"https://music.youtube.com/search?q={quote_plus(q)}",
            "apple_music": f"https://music.apple.com/us/search?term={quote_plus(q)}",
        }
    return merged


def scrape(url: str | None = None, video_path: str | Path | None = None,
           use_caption: bool = True, use_ocr: bool = True, use_audio: bool = True,
           cookies_file: str | None = None, progress=None) -> dict:
    """Main entry point. Give either a URL or a local video file."""
    say = progress or (lambda msg: None)
    workdir = Path(tempfile.mkdtemp(prefix="songscraper-"))
    errors: list[str] = []
    groups: dict[str, list[dict]] = {}
    info: dict = {}
    try:
        if url:
            say("Downloading video")
            got = fetch.fetch_video(url, workdir, cookies_file)
            video, info = got["path"], got["info"]
            groups["metadata"] = fetch.metadata_songs(info)
            if use_caption:
                groups["caption"] = songs_from_text(fetch.caption_text(info))
        elif video_path:
            video = Path(video_path)
        else:
            raise ValueError("Give a URL or a video file.")

        if use_audio:
            say("Identifying songs in the audio")
            try:
                from .audio import songs_from_audio
                groups["audio"] = songs_from_audio(video, progress=say)
            except Exception as e:
                errors.append(f"Audio recognition failed: {e}")
        if use_ocr:
            say("Reading on-screen text")
            try:
                from .ocr import songs_from_video_text
                groups["on-screen"] = songs_from_video_text(video)
            except Exception as e:
                errors.append(f"On-screen text reading failed: {e}")

        say("Merging results")
        return {
            "url": url,
            "title": info.get("title") or (Path(video_path).name if video_path else ""),
            "uploader": info.get("uploader") or info.get("channel") or "",
            "caption": fetch.caption_text(info) if info else "",
            "songs": merge(groups),
            "by_source": {k: len(v) for k, v in groups.items()},
            "errors": errors,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def to_csv(songs: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["title", "artist", "found_by", "time_s", "spotify_search"])
    for s in songs:
        w.writerow([s["title"], s.get("artist", ""), "+".join(s["sources"]),
                    s.get("time", ""), s["links"]["spotify"]])
    return buf.getvalue()


def to_text(songs: list[dict]) -> str:
    """'Artist - Title' per line: paste into TuneMyMusic / Soundiiz to build a real playlist."""
    return "\n".join(
        f"{s['artist']} - {s['title']}" if s.get("artist") else s["title"] for s in songs
    )
