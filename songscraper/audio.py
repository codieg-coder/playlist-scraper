"""Identify the songs playing in the video's audio with Shazam.

Shazam's free endpoint only allows a request every so often, and it refuses the rest
("rate limited"). Speed therefore comes from sending fewer requests, not from sending them
faster. The soundtrack is cut into 10-second chunks, but only a coarse sample is checked
first (every third chunk). The gaps in between are only filled in where the chunks on either
side found different songs (or nothing). One song playing over the whole video costs a
few requests; a fast montage still gets every chunk checked.
"""
from __future__ import annotations

import asyncio
import io
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from aiohttp_retry import ExponentialRetry
from shazamio import Shazam
from shazamio.client import HTTPClient
from shazamio.exceptions import RateLimited

RATE = 16000


def _decode(video: Path, out: Path) -> bool:
    """Decode the soundtrack to 16 kHz mono WAV. False if the video has no audio."""
    r = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-i", str(video), "-vn",
         "-ac", "1", "-ar", str(RATE), "-f", "wav", str(out)],
        capture_output=True,
    )
    return r.returncode == 0 and out.exists() and out.stat().st_size > 1000


def _chunks(wav_path: Path, window: float, step: float, max_windows: int):
    with wave.open(str(wav_path), "rb") as w:
        rate, width, total = w.getframerate(), w.getsampwidth(), w.getnframes()
        pcm = w.readframes(total)
    duration = total / rate
    t = 0.0
    while t < duration and max_windows > 0:
        length = min(window, duration - t)
        if length < 3:
            break
        a, b = int(t * rate) * width, int((t + length) * rate) * width
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(width)
            out.setframerate(rate)
            out.writeframes(pcm[a:b])
        yield t, buf.getvalue()
        t += step
        max_windows -= 1


def _proxy() -> str | None:
    # aiohttp (used by shazamio) ignores proxy settings unless told; pass them through.
    return os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or None


def _key(res: dict | None) -> str | None:
    track = (res or {}).get("track")
    if not track:
        return None
    return track.get("key") or f"{track.get('title')}|{track.get('subtitle')}"


async def _recognize_all(video: Path, window: float, step: float, max_windows: int,
                         time_limit: float, progress=None) -> tuple[list[dict], str | None]:
    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "audio.wav"
        if not _decode(video, wav_path):
            return [], None
        chunks = list(_chunks(wav_path, window, step, max_windows))
    if not chunks:
        return [], None

    # Our own patient retry on refusals, instead of shazamio's default of 20 silent
    # retries with up to a minute between them.
    http = HTTPClient(retry_options=ExponentialRetry(attempts=2, max_timeout=3,
                                                     statuses={500, 502, 503, 504}))
    shazam = Shazam(http_client=http)
    results: dict[int, dict | None] = {}
    deadline = time.monotonic() + time_limit
    note: str | None = None
    last_error: Exception | None = None
    failures = 0

    async def check(i: int) -> bool:
        """Recognize chunk i. False when we ran out of time."""
        nonlocal last_error, failures
        wait = 5.0
        while True:
            try:
                results[i] = await shazam.recognize(chunks[i][1], proxy=_proxy())
                return True
            except RateLimited as e:
                last_error = e
                if time.monotonic() + wait > deadline:
                    return False
                if progress:
                    progress(f"Shazam is limiting requests, waiting {int(wait)}s")
                await asyncio.sleep(wait)
                wait = min(wait * 2, 40)
            except Exception as e:  # connection problem: count it, move on
                last_error = e
                failures += 1
                results[i] = None
                return True

    def say():
        if progress:
            progress(f"Listening to audio ({len(results)} chunks checked)")

    try:
        # coarse pass: every 3rd chunk plus the last one
        n = len(chunks)
        todo = sorted(set(range(0, n, 3)) | {n - 1})
        stopped = False
        for i in todo:
            say()
            if not await check(i):
                stopped = True
                break
        # fill in gaps where the neighbours disagree or found nothing
        while not stopped:
            known = sorted(results)
            gaps = []
            for a, b in zip(known, known[1:]):
                if b - a > 1 and (_key(results[a]) is None or _key(results[a]) != _key(results[b])):
                    gaps.append((a + b) // 2)
            if not gaps:
                break
            for i in gaps:
                say()
                if not await check(i):
                    stopped = True
                    break
        if stopped:
            note = (f"Shazam kept refusing requests, so only {len(results)} of {n} audio "
                    f"chunks were checked. Try again in a few minutes for the rest.")
    finally:
        try:
            await http.close()
        except Exception:
            pass

    if failures and failures >= max(1, len(results) - 1):
        raise RuntimeError(f"couldn't reach Shazam ({last_error})")
    if not results and last_error:
        raise RuntimeError(f"Shazam refused every request ({last_error})")

    found: list[dict] = []
    seen: dict[str, dict] = {}
    for i in sorted(results):
        res, k = results[i], _key(results[i])
        if not k:
            continue
        if k in seen:
            continue
        track = res["track"]
        song = {
            "title": track.get("title", ""),
            "artist": track.get("subtitle", ""),
            "raw": f"{track.get('title', '')} - {track.get('subtitle', '')}",
            "time": round(chunks[i][0], 1),
            "shazam_url": track.get("url", ""),
            "cover": (track.get("images") or {}).get("coverart", ""),
        }
        seen[k] = song
        found.append(song)
    return found, note


def songs_from_audio(video: Path, window: float = 12.0, step: float = 10.0,
                     max_windows: int = 40, time_limit: float = 150.0,
                     progress=None) -> tuple[list[dict], str | None]:
    """Find the songs in the soundtrack. Returns (songs, note); note explains partial results."""
    return asyncio.run(_recognize_all(video, window, step, max_windows, time_limit, progress))
