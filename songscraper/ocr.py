"""Read song lists that are written on screen in the video.

Text overlays on TikTok/Reels are thin bright (or dark) strokes over busy footage, so a
fixed brightness cut-off doesn't work: a pale background is as bright as the text. Instead
each frame is compared with a blurred copy of itself, which keeps thin strokes and drops
broad areas (a "top-hat" filter). Words come back with confidence scores, which lets us drop
the junk that list numbers, emoji and edges turn into. The same overlay is read in many
frames, so readings are grouped and voted on. The pipeline then checks each reading against
a music catalog (see verify.py).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

# Tesseract spreads one image over all cores by default; we run one image per core instead,
# which is much faster than both fighting over the same cores.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import pytesseract  # noqa: E402
from PIL import Image, ImageChops, ImageFilter, ImageOps  # noqa: E402

from .textparse import clean_line, parse_song_line  # noqa: E402

# The Windows Tesseract installer doesn't add itself to PATH; look in its usual folders.
if os.name == "nt" and not shutil.which("tesseract"):
    for _p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
               r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
               os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break

_SHORT_OK = {"i", "a", "im", "in", "it", "my", "me", "we", "oh", "do", "be", "go", "no", "so",
             "up", "on", "to", "of", "or", "is", "if", "u", "you", "the", "all", "one", "two",
             "why", "who", "how", "hey", "bad", "out", "her", "his", "she", "he", "and", "not",
             "love", "say", "got", "get", "let", "can", "mr", "ms", "mrs", "dr", "big", "old",
             "new", "way", "day", "boy", "man", "run", "fun", "sun", "sky", "car", "ice", "hot"}


def extract_frames(video: Path, outdir: Path, fps: float = 1.0, max_frames: int = 180) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(video),
            "-vf", f"fps={fps},scale='min(1080,iw)':-2",
            "-frames:v", str(max_frames),
            str(outdir / "f%04d.png"),
        ],
        check=True,
    )
    return sorted(outdir.glob("f*.png"))


def _tophat(img: Image.Image, dark: bool = False) -> Image.Image:
    """Keep thin strokes brighter (or darker) than their surroundings; black text on white."""
    g = ImageOps.grayscale(img)
    if dark:
        g = ImageOps.invert(g)
    background = g.filter(ImageFilter.GaussianBlur(12))
    strokes = ImageOps.autocontrast(ImageChops.subtract(g, background))
    return ImageOps.invert(strokes.point(lambda p: 255 if p > 60 else 0))


def _clean_word(w: str) -> str:
    if w == "|":
        return "I"                                  # capital I is often read as a bar
    if w in ("-", "–", "—", "~"):
        return "-"                                  # "Song - Artist" separator: keep it
    w = re.sub(r"[.:;=_~|]+(?=\w)", " ", w)        # "the.dogs:out" -> "the dogs out"
    w = re.sub(r"[=>—–_~|«»“”\"(){}\[\]<]+", "", w)
    return w.strip(" .,:;!?-")


def _lines_from(img: Image.Image) -> list[str]:
    d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT)
    groups: dict[tuple, list[tuple[str, float]]] = {}
    for i, raw in enumerate(d["text"]):
        if not raw.strip():
            continue
        conf = float(d["conf"][i])
        w = _clean_word(raw)
        if not w:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        groups.setdefault(key, []).append((w, conf, d["top"][i]))
    lines = []
    for words in sorted(groups.values(), key=lambda ws: min(t for _, _, t in ws)):
        words = [(w, c) for w, c, _ in words]
        # Short low-confidence bits are almost always list numbers, emoji or edges.
        kept = [(w, c) for w, c in words
                if c >= 60 or (len(w) > 3 and c >= 25) or (w.lower() in _SHORT_OK and c >= 40)]
        # a leading list number ("4 Ms Jackson") is not part of the title
        while kept and re.fullmatch(r"\d{1,2}[.)]?", kept[0][0]):
            kept.pop(0)
        if not kept:
            continue
        if sum(c for _, c in kept) / len(kept) < 60:
            continue
        lines.append(" ".join(w for w, _ in kept))
    return lines


def _ocr_frame(path: Path) -> list[str]:
    with Image.open(path) as im:
        im = im.convert("RGB")
        # light text (most overlays) and dark text (text on white boxes)
        light, dark = _lines_from(_tophat(im)), _lines_from(_tophat(im, dark=True))
    return light + [l for l in dark if l not in light]


def all_text(clusters: list[dict]) -> str:
    return "\n".join(c["variants"][0]["raw"] for c in clusters)


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b).ratio() > 0.8


# Video titles, not songs: "Songs turning 27 years old in 2027", "Part 2", "Guess the song"
_HEADING = re.compile(r"\bsongs\b|years?\s*old|playlist|\bpart\s*\d|guess|challenge|"
                      r"\btop\s*\d+|\bthrowback|\bhits\b", re.I)


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _is_fragment(short: str, long: str) -> bool:
    """True if `short` is (roughly) a piece of `long`: "my life" in "it's my life"."""
    a, b = _squash(short), _squash(long)
    if not a or len(a) >= len(b):
        return False
    if a in b:
        return True
    n = len(a)
    best = max(SequenceMatcher(None, a, b[i:i + n]).ratio() for i in range(len(b) - n + 1))
    return best >= 0.8


def read_video_text(video: Path, fps: float = 1.0, min_frames: int = 2,
                    progress=None) -> tuple[list[dict], list[str]]:
    """OCR sampled frames and group the readings.

    Returns (clusters, frame_texts). Each cluster is one piece of on-screen text, with its
    readings ("variants", best first), when it first appeared and in how many frames.
    frame_texts is each frame's text top to bottom (used to spot hints like a year).
    """
    with tempfile.TemporaryDirectory() as td:
        frames = extract_frames(video, Path(td), fps=fps)
        workers = max(2, min(8, os.cpu_count() or 2))
        results: list[list[str]] = [[] for _ in frames]
        with ThreadPoolExecutor(workers) as pool:
            for n, (i, lines) in enumerate(
                    zip(range(len(frames)), pool.map(_ocr_frame, frames)), 1):
                results[i] = lines
                if progress and n % 5 == 0:
                    progress(f"Reading on-screen text ({n}/{len(frames)} frames)")

    clusters: list[dict] = []
    frame_texts = list(dict.fromkeys("\n".join(r) for r in results if r))
    for i, frame_lines in enumerate(results):
        for line in frame_lines:
            song = parse_song_line(line, require_separator=False)
            if not song:
                continue
            key = clean_line(song["raw"]).lower()
            for c in clusters:
                if any(_similar(key, v) for v in c["counts"]):
                    break
            else:
                c = {"counts": Counter(), "parsed": {}, "first": i / fps, "frames": set()}
                clusters.append(c)
            c["counts"][key] += 1
            c["parsed"].setdefault(key, song)
            c["frames"].add(i)

    # Real overlay lines stay on screen for a while; misreads flicker in a few frames.
    # Compare with the steadier lines (upper quartile), since junk drags a median down.
    headings = [c for c in clusters if any(_HEADING.search(k) for k in c["counts"])]
    counts = sorted(len(c["frames"]) for c in clusters
                    if len(c["frames"]) >= min_frames and c not in headings)
    typical = counts[int(len(counts) * 0.75)] if counts else 0
    floor = max(min_frames, round(0.12 * typical))
    texts = lambda c: list(c["counts"])  # noqa: E731
    out = []
    for c in clusters:
        n = len(c["frames"])
        if n < floor or c in headings:
            continue
        # very short readings ("Wis", "lite") are usually misread fragments, and easily
        # match some obscure song, so they need to be on screen for longer
        if len(_squash(c["counts"].most_common(1)[0][0])) < 5 and n < 0.3 * typical:
            continue
        # drop pieces of a steadier line ("my life" when "it's my life" is on screen)
        if any(o is not c and len(o["frames"]) >= n and
               any(_is_fragment(t, ot) for t in texts(c)[:1] for ot in texts(o)[:2])
               for o in clusters):
            continue
        out.append({
            "variants": [c["parsed"][k] for k, _ in c["counts"].most_common(3)],
            "time": round(c["first"], 1),
            "frames": len(c["frames"]),
        })
    out.sort(key=lambda c: c["time"])
    return out, frame_texts
