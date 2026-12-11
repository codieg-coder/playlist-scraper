"""Identify the songs playing in the video's audio with Shazam."""
from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

from shazamio import Shazam

_SESSIONS: list = []


def _duration(video: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(video)],
        capture_output=True, text=True,
    ).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def _has_audio(video: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True,
    ).stdout.strip()
    return bool(out)


def _cut(video: Path, start: float, length: float, out: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}",
         "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(out)],
        check=True,
    )


async def _recognize_all(video: Path, window: float, step: float, max_windows: int,
                         progress=None) -> list[dict]:
    dur = _duration(video)
    if dur <= 0 or not _has_audio(video):
        return []
    starts = []
    t = 0.0
    while t < dur and len(starts) < max_windows:
        starts.append(t)
        t += step
    shazam = Shazam()
    _SESSIONS.append(shazam)
    found: list[dict] = []
    seen: set[str] = set()
    failures, last_error = 0, None
    with tempfile.TemporaryDirectory() as td:
        for i, start in enumerate(starts):
            if progress:
                progress(f"Listening to audio {int(start)}s / {int(dur)}s")
            seg = Path(td) / f"seg{i}.wav"
            length = min(window, dur - start)
            if length < 3:
                break
            _cut(video, start, length, seg)
            try:
                res = await shazam.recognize(str(seg))
            except Exception as e:  # network hiccup / rate limit — skip this window
                failures, last_error = failures + 1, e
                await asyncio.sleep(2)
                continue
            track = res.get("track")
            if track:
                key = track.get("key") or f"{track.get('title')}|{track.get('subtitle')}"
                if key not in seen:
                    seen.add(key)
                    found.append({
                        "title": track.get("title", ""),
                        "artist": track.get("subtitle", ""),
                        "raw": f"{track.get('title', '')} - {track.get('subtitle', '')}",
                        "time": round(start, 1),
                        "shazam_url": track.get("url", ""),
                        "cover": (track.get("images") or {}).get("coverart", ""),
                    })
            await asyncio.sleep(0.8)  # be polite to the endpoint
    if failures and not found and failures >= len(starts) - 1:
        raise RuntimeError(f"couldn't reach Shazam ({last_error})")
    return found


async def _run(video, window, step, max_windows, progress):
    try:
        return await _recognize_all(video, window, step, max_windows, progress)
    finally:
        for s in list(_SESSIONS):
            try:
                await s.close()
            except Exception:
                pass
        _SESSIONS.clear()


def songs_from_audio(video: Path, window: float = 12.0, step: float = 10.0,
                     max_windows: int = 40, progress=None) -> list[dict]:
    """Slide a window across the audio and Shazam each chunk.

    Catches every song in a montage/'playlist' video, not just the first one.
    """
    return asyncio.run(_run(video, window, step, max_windows, progress))
