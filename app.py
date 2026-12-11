"""Web UI: paste TikTok / Reels links (or upload videos), get a playlist back."""
from __future__ import annotations

import os
import tempfile
import threading
import uuid
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request

from songscraper import scrape, to_csv, to_text

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
JOBS: dict[str, dict] = {}


def _run(job_id: str, items: list[dict], opts: dict) -> None:
    job = JOBS[job_id]
    all_songs: list[dict] = []
    for n, item in enumerate(items, 1):
        prefix = f"[{n}/{len(items)}] " if len(items) > 1 else ""
        def progress(msg, prefix=prefix):
            job["status"] = prefix + msg
        try:
            res = scrape(url=item.get("url"), video_path=item.get("path"), progress=progress, **opts)
            job["videos"].append(res)
            for s in res["songs"]:
                s = {**s, "video": res.get("url") or res.get("title")}
                all_songs.append(s)
        except Exception as e:
            job["videos"].append({"url": item.get("url") or item.get("name"), "songs": [],
                                  "errors": [str(e)]})
        finally:
            if item.get("path"):
                Path(item["path"]).unlink(missing_ok=True)
    # dedupe across videos too
    from songscraper.pipeline import _same_song
    unique: list[dict] = []
    for s in all_songs:
        if not any(_same_song(u, s) for u in unique):
            unique.append(s)
    job["songs"] = unique
    job["status"] = "done"
    job["done"] = True


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/scrape")
def api_scrape():
    urls = [u.strip() for u in request.form.get("urls", "").split() if u.strip()]
    items: list[dict] = [{"url": u} for u in urls]
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        fd, name = tempfile.mkstemp(suffix=Path(f.filename).suffix or ".mp4")
        os.close(fd)  # Windows can't delete a file that's still open
        tmp = Path(name)
        f.save(tmp)
        items.append({"path": str(tmp), "name": f.filename})
    if not items:
        return jsonify(error="Paste at least one link or upload a video."), 400
    opts = {
        "use_caption": request.form.get("caption") == "on",
        "use_ocr": request.form.get("ocr") == "on",
        "use_audio": request.form.get("audio") == "on",
    }
    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"status": "queued", "done": False, "videos": [], "songs": []}
    threading.Thread(target=_run, args=(job_id, items, opts), daemon=True).start()
    return jsonify(job=job_id)


@app.get("/api/job/<job_id>")
def api_job(job_id):
    job = JOBS.get(job_id)
    return (jsonify(job), 200) if job else (jsonify(error="unknown job"), 404)


@app.get("/api/job/<job_id>/export.<fmt>")
def api_export(job_id, fmt):
    job = JOBS.get(job_id)
    if not job:
        return "unknown job", 404
    if fmt == "csv":
        return Response(to_csv(job["songs"]), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=playlist.csv"})
    if fmt == "txt":
        return Response(to_text(job["songs"]), mimetype="text/plain",
                        headers={"Content-Disposition": "attachment; filename=playlist.txt"})
    return "unknown format", 400


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
