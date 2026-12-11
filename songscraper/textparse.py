"""Pull song names out of free text (captions, comments, OCR'd on-screen text)."""
from __future__ import annotations

import re

# Things that are never part of a song line
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_TAG = re.compile(r"[#@][\w.]+")
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF️‍]+"
)
# "1." "1)" "#1" "01 -" "1:" at the start of a line
_NUM_PREFIX = re.compile(r"^\s*(?:#?\d{1,2}\s*[.,):\-–—]|[•\-*·]|\d{1,2}\s)\s*")
# Split one-line captions like "1. a - b 2. c - d 3. e - f"
_INLINE_NUMS = re.compile(r"\s(?=\d{1,2}[.)]\s)")
_SEPARATORS = re.compile(r"\s+[-–—|~]\s+|\s+by\s+", re.I)
_JUNK_WORDS = {
    "follow", "like", "comment", "share", "subscribe", "link in bio", "part",
    "playlist", "songs", "song", "fyp", "foryou", "foryoupage", "viral",
    "original sound", "save this", "credit", "tiktok", "reels", "repost",
}


def clean_line(line: str) -> str:
    line = _URL.sub(" ", line)
    line = _TAG.sub(" ", line)
    line = _EMOJI.sub(" ", line)
    line = line.replace("“", '"').replace("”", '"').replace("’", "'")
    line = re.sub(r"[\"“”]", "", line)
    line = re.sub(r"\s+", " ", line).strip(" .,:;|~*_-–—\t")
    return line


def split_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw in re.split(r"[\r\n]+", text or ""):
        out.extend(_INLINE_NUMS.split(raw))
    return out


def parse_song_line(line: str, require_separator: bool = True) -> dict | None:
    """Turn 'Song - Artist' / 'Song by Artist' / '3. Artist – Song' into a dict.

    Returns None if the line doesn't look like a song.
    """
    had_number = bool(_NUM_PREFIX.match(line))
    line = _NUM_PREFIX.sub("", line, count=1)
    line = clean_line(line)
    if not (3 <= len(line) <= 90):
        return None
    letters = sum(c.isalpha() for c in line)
    if letters < 0.55 * len(line.replace(" ", "")):
        return None
    if line.lower() in _JUNK_WORDS:
        return None

    parts = _SEPARATORS.split(line, maxsplit=1)
    if len(parts) == 2 and all(len(p.strip()) >= 1 for p in parts):
        a, b = (clean_line(p) for p in parts)
        if not a or not b:
            return None
        # "X by Y" is unambiguous: X is the song.
        if re.search(r"\s+by\s+", line, re.I):
            return {"title": a, "artist": b, "raw": line}
        # "A - B" is ambiguous on the internet; most playlist posts use "Song - Artist".
        return {"title": a, "artist": b, "raw": line}

    if not require_separator or had_number:
        # A bare numbered item like "3. Bohemian Rhapsody" — keep it, no artist.
        if len(line.split()) <= 8:
            return {"title": line, "artist": "", "raw": line}
    return None


def songs_from_text(text: str, require_separator: bool = True) -> list[dict]:
    songs = []
    for line in split_lines(text):
        s = parse_song_line(line, require_separator=require_separator)
        if s:
            songs.append(s)
    return songs
