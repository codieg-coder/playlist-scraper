"""Check song guesses against a real music catalog (Apple's free iTunes Search API).

OCR and captions give us rough text like "Vis Jackson" or "inthe end". Looking each one
up fixes the spelling ("Ms. Jackson"), fills in the artist ("Outkast"), and lets us drop
text that isn't a song at all.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

ITUNES = "https://itunes.apple.com/search"
_CACHE_FILE = Path(os.environ.get("SCRAPER_CACHE_DIR", Path.home() / ".cache" / "songscraper")) / "catalog.json"
_cache: dict | None = None
_lock = threading.Lock()
_last_call = 0.0

_JUNK = re.compile(
    r"karaoke|tribute|cover|instrumental|made famous|in the style of|originally performed|"
    r"lullaby|piano version|8[- ]?bit|workout|remake|sped up|slowed|nightcore|parody",
    re.I,
)
_VARIANT_WORDS = ("remix", "lo fi", "live", "acoustic", "mashup", "sped up", "slowed",
                  "rework", "bootleg", "vip", "extended")
# "Turning 27 years old in 2027" / "songs from 2000" -> release-year hint
_YEAR_OLD = re.compile(r"(\d{1,2})\s*years?\s*old\s*in\s*((?:19|20)\d\d)", re.I)
_SONGS_FROM = re.compile(r"\b(?:songs?|hits)\s+(?:from|of)\s+((?:19|20)\d\d)\b", re.I)


class CatalogUnavailable(RuntimeError):
    pass


def year_hint(*texts: str) -> int | None:
    for t in texts:
        if not t:
            continue
        m = _YEAR_OLD.search(t)
        if m:
            return int(m.group(2)) - int(m.group(1))
        m = _SONGS_FROM.search(t)
        if m:
            return int(m.group(1))
    return None


def norm(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)                    # (Radio Mix), [Remastered]
    s = re.sub(r"\s+-\s+.*(remaster|version|edit|mix|live).*$", " ", s)
    s = re.sub(r"\b(feat|ft)\b\.?.*", " ", s)
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def sim(a: str, b: str) -> float:
    """Similarity that forgives OCR gluing words together ("inthe end")."""
    if not a or not b:
        return 0.0
    return max(SequenceMatcher(None, a, b).ratio(),
               SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio())


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_CACHE_FILE.read_text())
        except Exception:
            _cache = {}
    return _cache


def _save_cache() -> None:
    try:
        _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_FILE.write_text(json.dumps(_cache))
    except Exception:
        pass


def _search(term: str) -> list[dict]:
    """iTunes search with caching, spacing and back-off (Apple rate-limits bursts)."""
    global _last_call
    key = term.lower().strip()
    with _lock:
        cache = _load_cache()
        if key in cache:
            return cache[key]
        url = ITUNES + "?" + urllib.parse.urlencode(
            {"term": term, "entity": "song", "limit": 25, "media": "music"})
        delay = 2.0
        for attempt in range(5):
            wait = 0.35 - (time.monotonic() - _last_call)
            if wait > 0:
                time.sleep(wait)
            _last_call = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "songscraper/1.0"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    results = json.load(r).get("results", [])
                cache[key] = results
                _save_cache()
                return results
            except urllib.error.HTTPError as e:
                if e.code in (403, 429, 503) and attempt < 4:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise CatalogUnavailable(f"iTunes search failed: HTTP {e.code}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                raise CatalogUnavailable(f"iTunes search unreachable: {e}") from e
    raise CatalogUnavailable("iTunes search kept refusing requests")


def _score(r: dict, title: str, artist: str) -> float:
    t, a = norm(r.get("trackName", "")), norm(r.get("artistName", ""))
    nt, na = norm(title), norm(artist)
    if not nt:
        return 0.0
    if na:
        def artist_ok(x):  # partial names are fine ("Earth Wind Fire"), strangers are not
            return bool(a) and (x in a or a in x or sim(x, a) >= 0.6)
        straight = 0.6 * sim(nt, t) + 0.4 * (1.0 if na in a else sim(na, a))
        swapped = 0.6 * sim(na, t) + 0.4 * (1.0 if nt in a else sim(nt, a))  # "Artist - Song"
        return max(straight if artist_ok(na) else 0.0, swapped if artist_ok(nt) else 0.0)
    # No separator found: the text may still be "Song Artist" run together (OCR often
    # loses the dash), so also compare with the catalog's title + artist.
    return max(sim(nt, t), sim(nt, f"{t} {a}"), sim(nt, f"{a} {t}"))


def _tidy(title: str) -> str:
    """Drop edition tags: "One More Time (Short Radio Edit)" -> "One More Time"."""
    title = re.sub(r"\s*[(\[][^)\]]*\b(edit|version|remaster(ed)?|mono|stereo|single|"
                   r"album|explicit|clean|radio)\b[^)\]]*[)\]]", "", title, flags=re.I)
    title = re.sub(r"\s+-\s+.*\b(remaster(ed)?|version|edit)\b.*$", "", title, flags=re.I)
    return title.strip()


def lookup(title: str, artist: str = "", year: int | None = None) -> dict | None:
    """Best catalog match for a (possibly misspelled) song, or None if nothing fits."""
    title, artist = title.strip(), (artist or "").strip()
    if len(norm(title)) < 2:
        return None
    need = 0.72 if artist else 0.8

    def is_junk(r):
        return bool(_JUNK.search(" ".join([r.get("artistName", ""), r.get("trackName", ""),
                                           r.get("collectionName", "")])))

    def candidates(results):
        out = []
        for i, r in enumerate(results):
            s = _score(r, title, artist)
            if s >= need:
                out.append((s, i, r))
        return out

    scored = candidates(_search(f"{title} {artist}".strip()))
    # Nothing usable (or only covers/karaoke, whose titles often name the original artist):
    # search by title alone, which also survives a misread artist name.
    if artist and all(is_junk(r) for _, _, r in scored):
        seen = {r.get("trackId") for _, _, r in scored}
        scored += [x for x in candidates(_search(title)) if x[2].get("trackId") not in seen]
    if not scored:
        return None
    best = max(s for s, _, _ in scored)
    close = [(s, i, r) for s, i, r in scored if s >= best - 0.08]
    clean = [x for x in close if not is_junk(x[2])]
    close = clean or close
    # prefer the original over remixes / live / acoustic versions unless asked for one
    asked = norm(f"{title} {artist}")
    plain = [x for x in close
             if not any(w in norm(x[2].get("trackName", "") + " " + x[2].get("collectionName", ""))
                        and w not in asked for w in _VARIANT_WORDS)]
    close = plain or close

    def ryear(r):
        try:
            return int(r.get("releaseDate", "")[:4])
        except ValueError:
            return 9999

    if year:
        near = [x for x in close if abs(ryear(x[2]) - year) <= 1]
        close = near or close
    # The original artist usually shows up several times (album, single, deluxe...);
    # covers mostly show up once. Then prefer the earliest release.
    counts: dict[str, int] = {}
    for _, _, r in close:
        counts[norm(r.get("artistName", ""))] = counts.get(norm(r.get("artistName", "")), 0) + 1
    _, _, r = min(close, key=lambda x: (-counts[norm(x[2].get("artistName", ""))], ryear(x[2]), x[1]))
    return {
        "title": _tidy(r.get("trackName", "")),
        "artist": r.get("artistName", ""),
        "cover": (r.get("artworkUrl100") or "").replace("100x100", "300x300"),
        "year": ryear(r) if ryear(r) != 9999 else None,
        "album": r.get("collectionName", ""),
    }
