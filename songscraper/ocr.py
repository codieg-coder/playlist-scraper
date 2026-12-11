"""Read song lists that are written on screen in the video."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

import pytesseract
from PIL import Image, ImageOps

from .textparse import clean_line, parse_song_line

# The Windows Tesseract installer doesn't add itself to PATH; look in its usual folders.
if os.name == "nt" and not shutil.which("tesseract"):
    for _p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
               r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
               os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break


def extract_frames(video: Path, outdir: Path, fps: float = 1.0, max_frames: int = 180) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(video),
            "-vf", f"fps={fps},scale=1080:-2",
            "-frames:v", str(max_frames),
            str(outdir / "f%04d.png"),
        ],
        check=True,
    )
    return sorted(outdir.glob("f*.png"))


def _ocr_image(img: Image.Image) -> list[str]:
    gray = ImageOps.grayscale(img)
    lines: list[str] = []
    # Overlay text is usually white-with-outline or black-on-white; try both polarities.
    for variant in (gray, ImageOps.invert(gray)):
        bw = variant.point(lambda p: 255 if p > 170 else 0)
        txt = pytesseract.image_to_string(bw, config="--psm 6")
        lines.extend(l for l in txt.splitlines() if l.strip())
    return lines


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b).ratio() > 0.8


def songs_from_video_text(video: Path, fps: float = 1.0, min_frames: int = 2) -> list[dict]:
    """OCR sampled frames; keep lines that parse as songs.

    OCR reads the same overlay slightly differently from frame to frame, so similar
    readings are grouped and the most common spelling wins. A group must show up in
    >= min_frames frames, which drops one-off misreads.
    """
    with tempfile.TemporaryDirectory() as td:
        frames = extract_frames(video, Path(td), fps=fps)
        # each cluster: {"variants": Counter, "parsed": {variant: song}, "first": t, "frames": set}
        clusters: list[dict] = []
        for i, f in enumerate(frames):
            with Image.open(f) as img:
                frame_lines = set(_ocr_image(img))
            for line in frame_lines:
                song = parse_song_line(line, require_separator=True)
                if not song:
                    continue
                key = clean_line(song["raw"]).lower()
                for c in clusters:
                    if any(_similar(key, v) for v in c["variants"]):
                        break
                else:
                    c = {"variants": Counter(), "parsed": {}, "first": i / fps, "frames": set()}
                    clusters.append(c)
                c["variants"][key] += 1
                c["parsed"].setdefault(key, song)
                c["frames"].add(i)
    out = []
    for c in clusters:
        if len(c["frames"]) < min_frames:
            continue
        best = c["variants"].most_common(1)[0][0]
        s = dict(c["parsed"][best])
        s["time"] = round(c["first"], 1)
        s["frames"] = len(c["frames"])
        out.append(s)
    out.sort(key=lambda s: s["time"])
    return out
