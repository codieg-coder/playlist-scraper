"""Command line: python cli.py <url-or-video-file> [...] [--no-audio] [--no-ocr] [--csv out.csv]"""
import argparse
import json
import sys
from pathlib import Path

from songscraper import scrape, to_csv


def main() -> int:
    p = argparse.ArgumentParser(description="Get the songs out of TikTok / Instagram Reels videos.")
    p.add_argument("inputs", nargs="+", help="video URLs or local video files")
    p.add_argument("--no-audio", action="store_true", help="skip Shazam audio recognition")
    p.add_argument("--no-ocr", action="store_true", help="skip reading on-screen text")
    p.add_argument("--no-caption", action="store_true", help="skip parsing the caption")
    p.add_argument("--cookies", help="cookies.txt for Instagram / private posts")
    p.add_argument("--csv", help="write the playlist to this CSV file")
    p.add_argument("--json", action="store_true", help="print full JSON instead of a list")
    a = p.parse_args()

    songs, results = [], []
    for item in a.inputs:
        is_file = Path(item).exists()
        print(f"→ {item}", file=sys.stderr)
        try:
            r = scrape(url=None if is_file else item, video_path=item if is_file else None,
                       use_caption=not a.no_caption, use_ocr=not a.no_ocr,
                       use_audio=not a.no_audio, cookies_file=a.cookies,
                       progress=lambda m: print(f"   {m}", file=sys.stderr))
        except Exception as e:
            print(f"   ✗ {e}", file=sys.stderr)
            continue
        for err in r["errors"]:
            print(f"   ! {err}", file=sys.stderr)
        results.append(r)
        songs.extend(r["songs"])

    if a.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for s in songs:
            print(f"{s['title']}  —  {s.get('artist') or '?'}   [{'+'.join(s['sources'])}]")
        if not songs:
            print("No songs found.", file=sys.stderr)
    if a.csv:
        Path(a.csv).write_text(to_csv(songs))
        print(f"Saved {a.csv}", file=sys.stderr)
    return 0 if songs else 1


if __name__ == "__main__":
    sys.exit(main())
