"""
YouTube Video Splitter - Flask Backend
========================================
Downloads a YouTube video with yt-dlp and splits it into fixed-length
clips using FFmpeg (stream copy, no re-encode when possible).
Also supports splitting a locally uploaded video file directly.

Run:
    python app.py
Then open http://localhost:5000
"""

import os
import re
import json
import shutil
import zipfile
import subprocess
import threading
import uuid
from pathlib import Path

from flask import Flask, request, jsonify, send_from_directory, render_template

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / "downloads" / "temp"
CLIPS_DIR = BASE_DIR / "downloads" / "clips"
TEMP_DIR.mkdir(parents=True, exist_ok=True)
CLIPS_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_QUALITIES = {"best", "1080", "720", "480"}
MAX_DURATION_SECONDS = 4 * 60 * 60  # 4 hour safety cap

ALLOWED_UPLOAD_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
MAX_UPLOAD_SIZE_MB = 2048  # 2 GB cap, adjust as needed

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE_MB * 1024 * 1024

# In-memory job store: job_id -> dict(status, percent, message, clips, error)
JOBS = {}
JOBS_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def sanitize_filename(name: str) -> str:
    """Strip characters that are unsafe for filenames / paths."""
    name = re.sub(r"[^\w\-. ]", "_", name)
    name = name.strip().replace(" ", "_")
    return name[:80] if name else "video"


def is_valid_youtube_url(url: str) -> bool:
    """Basic validation that the URL points at YouTube."""
    pattern = r"^(https?://)?(www\.)?(youtube\.com/(watch\?v=|shorts/)|youtu\.be/)[\w\-]+"
    return bool(re.match(pattern, url.strip()))


def job_update(job_id, **kwargs):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kwargs)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def ffprobe_duration(path: Path) -> float:
    """Return duration in seconds using ffprobe."""
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def seconds_to_hhmmss(sec: float) -> str:
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# --------------------------------------------------------------------------
# Core processing (runs in a background thread)
# --------------------------------------------------------------------------
def process_job(job_id, url, quality, clip_length, naming_mode, uploaded_file_path=None):
    job_dir_temp = TEMP_DIR / job_id
    job_dir_clips = CLIPS_DIR / job_id
    job_dir_temp.mkdir(parents=True, exist_ok=True)
    job_dir_clips.mkdir(parents=True, exist_ok=True)

    try:
        if not ffmpeg_available():
            raise RuntimeError(
                "FFmpeg is not installed or not on PATH. Install FFmpeg and retry."
            )

        if uploaded_file_path:
            # ---- 1. Use uploaded file directly (no download needed) --------
            job_update(job_id, status="preparing", percent=20, message="Using uploaded video...")
            source_path = Path(uploaded_file_path)
            if not source_path.exists():
                raise RuntimeError("Uploaded file not found on disk.")
            title = sanitize_filename(source_path.stem)
            info_title = source_path.stem
        else:
            # ---- 1. Download -------------------------------------------------
            job_update(job_id, status="downloading", percent=5, message="Downloading video...")

            quality_map = {
                "best": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
                "1080": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]",
                "720": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]",
                "480": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]",
            }
            fmt = quality_map.get(quality, quality_map["best"])

            output_template = str(job_dir_temp / "source.%(ext)s")
            cmd = [
                "python",
                "-m", "yt_dlp",
                "-f", fmt,
                "--merge-output-format", "mp4",
                "--no-playlist",
                "-o", output_template,
                "--print-json",
                "--no-warnings",
                url,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                err = result.stderr.lower()
                if "private video" in err:
                    raise RuntimeError("This video is private and cannot be downloaded.")
                if "sign in to confirm your age" in err or "age" in err and "restrict" in err:
                    raise RuntimeError("This video is age-restricted and cannot be downloaded.")
                if "video unavailable" in err:
                    raise RuntimeError("This video is unavailable.")
                raise RuntimeError(
                    "Download failed. If this video requires login or age verification, "
                    "make sure you are logged into YouTube in Chrome.\n\n"
                    + result.stderr.strip()[-500:]
                )

            # yt-dlp prints one JSON object per line (last one is the final merged file)
            info = None
            for line in result.stdout.strip().splitlines():
                try:
                    info = json.loads(line)
                except json.JSONDecodeError:
                    continue
            if info is None:
                raise RuntimeError("Could not read video metadata after download.")

            title = sanitize_filename(info.get("title", "video"))
            info_title = info.get("title", "video")
            source_files = list(job_dir_temp.glob("source.*"))
            if not source_files:
                raise RuntimeError("Downloaded file not found on disk.")
            source_path = source_files[0]

        job_update(job_id, percent=40, message="Analyzing video...")

        duration = ffprobe_duration(source_path)
        if duration > MAX_DURATION_SECONDS:
            raise RuntimeError("Video exceeds the 4 hour processing limit.")

        # ---- 2. Split ------------------------------------------------------
        job_update(job_id, status="splitting", percent=50, message="Splitting into clips...")

        num_clips = max(1, int((duration + clip_length - 1) // clip_length))
        clips_info = []

        for i in range(num_clips):
            start = i * clip_length
            length = min(clip_length, duration - start)
            idx = i + 1
            if naming_mode == "title":
                clip_name = f"{title}_{idx:03d}.mp4"
            else:
                clip_name = f"clip_{idx:03d}.mp4"
            clip_path = job_dir_clips / clip_name

            # Stream-copy split (fast, no re-encode). Falls back to re-encode
            # automatically if copy fails (e.g. keyframe alignment issues).
            cmd = [
                "ffmpeg", "-y", "-ss", str(start), "-i", str(source_path),
                "-t", str(length), "-c", "copy", "-avoid_negative_ts", "make_zero",
                str(clip_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0 or not clip_path.exists() or clip_path.stat().st_size == 0:
                # Fallback: re-encode this clip
                cmd_fallback = [
                    "ffmpeg", "-y", "-ss", str(start), "-i", str(source_path),
                    "-t", str(length), "-c:v", "libx264", "-c:a", "aac",
                    str(clip_path),
                ]
                subprocess.run(cmd_fallback, capture_output=True, text=True, check=True)

            size = clip_path.stat().st_size
            clips_info.append({
                "name": clip_name,
                "duration": seconds_to_hhmmss(length),
                "size": human_size(size),
                "url": f"/download/clip/{job_id}/{clip_name}",
            })

            pct = 50 + int(35 * (idx / num_clips))
            job_update(job_id, percent=pct, message=f"Splitting clip {idx}/{num_clips}...")

        # ---- 3. Cleanup source video ---------------------------------------
        job_update(job_id, status="finalizing", percent=90, message="Cleaning up...")
        shutil.rmtree(job_dir_temp, ignore_errors=True)

        job_update(
            job_id,
            status="done",
            percent=100,
            message="Completed",
            clips=clips_info,
            video_title=info_title,
        )

    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(job_dir_temp, ignore_errors=True)
        job_update(job_id, status="error", percent=0, message=str(exc), error=str(exc))


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/preview", methods=["POST"])
def api_preview():
    """Fetch title/thumbnail/duration/uploader without downloading the video."""
    data = request.get_json(force=True)
    url = (data or {}).get("url", "").strip()
    if not is_valid_youtube_url(url):
        return jsonify({"error": "Please enter a valid YouTube URL."}), 400

    cmd = [
        "python",
        "-m", "yt_dlp",
        "--dump-json",
        "--no-playlist",
        "--no-warnings",
        url,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return jsonify({"error": "Could not fetch video info. It may be private or unavailable."}), 400

    try:
        info = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return jsonify({"error": "Could not parse video info."}), 400

    duration = info.get("duration") or 0
    return jsonify({
        "title": info.get("title"),
        "thumbnail": info.get("thumbnail"),
        "duration": seconds_to_hhmmss(duration),
        "duration_seconds": duration,
        "uploader": info.get("uploader"),
        "views": info.get("view_count"),
    })


@app.route("/api/process", methods=["POST"])
def api_process():
    data = request.get_json(force=True)
    url = (data or {}).get("url", "").strip()
    quality = (data or {}).get("quality", "best")
    clip_length = int((data or {}).get("clip_length", 60))
    naming_mode = (data or {}).get("naming_mode", "clip")

    if not is_valid_youtube_url(url):
        return jsonify({"error": "Please enter a valid YouTube URL."}), 400
    if quality not in ALLOWED_QUALITIES:
        quality = "best"
    if clip_length < 5 or clip_length > 3600:
        return jsonify({"error": "Clip length must be between 5 and 3600 seconds."}), 400

    job_id = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "queued", "percent": 0, "message": "Queued...",
            "clips": [], "error": None,
        }

    thread = threading.Thread(
        target=process_job, args=(job_id, url, quality, clip_length, naming_mode), daemon=True
    )
    thread.start()
    return jsonify({"job_id": job_id})


@app.route("/api/process_upload", methods=["POST"])
def api_process_upload():
    """Accept a locally uploaded video file and split it directly (no download)."""
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded."}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected."}), 400

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return jsonify({"error": f"Unsupported file type: {ext}"}), 400

    quality = request.form.get("quality", "best")  # unused for uploads, kept for consistency
    clip_length = int(request.form.get("clip_length", 60))
    naming_mode = request.form.get("naming_mode", "clip")

    if clip_length < 5 or clip_length > 3600:
        return jsonify({"error": "Clip length must be between 5 and 3600 seconds."}), 400

    job_id = uuid.uuid4().hex[:12]
    job_dir_temp = TEMP_DIR / job_id
    job_dir_temp.mkdir(parents=True, exist_ok=True)

    safe_name = sanitize_filename(Path(file.filename).stem) + ext
    saved_path = job_dir_temp / safe_name
    file.save(saved_path)

    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "queued", "percent": 0, "message": "Queued...",
            "clips": [], "error": None,
        }

    thread = threading.Thread(
        target=process_job,
        args=(job_id, None, quality, clip_length, naming_mode),
        kwargs={"uploaded_file_path": str(saved_path)},
        daemon=True,
    )
    thread.start()
    return jsonify({"job_id": job_id})


@app.route("/api/status/<job_id>")
def api_status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Unknown job id"}), 404
    return jsonify(job)


@app.route("/download/clip/<job_id>/<path:filename>")
def download_clip(job_id, filename):
    # Guard against path traversal
    safe_job = re.sub(r"[^\w]", "", job_id)
    safe_name = os.path.basename(filename)
    directory = CLIPS_DIR / safe_job
    if not (directory / safe_name).exists():
        return jsonify({"error": "File not found"}), 404
    return send_from_directory(directory, safe_name, as_attachment=True)


@app.route("/download/zip/<job_id>")
def download_zip(job_id):
    safe_job = re.sub(r"[^\w]", "", job_id)
    clip_dir = CLIPS_DIR / safe_job
    if not clip_dir.exists():
        return jsonify({"error": "No clips found for this job"}), 404

    zip_path = TEMP_DIR / f"{safe_job}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for clip_file in sorted(clip_dir.glob("*.mp4")):
            zf.write(clip_file, arcname=clip_file.name)

    return send_from_directory(TEMP_DIR, zip_path.name, as_attachment=True,
                                download_name="clips.zip")


@app.route("/api/cleanup/<job_id>", methods=["POST"])
def api_cleanup(job_id):
    """Optionally delete clips after the user has downloaded the ZIP."""
    safe_job = re.sub(r"[^\w]", "", job_id)
    shutil.rmtree(CLIPS_DIR / safe_job, ignore_errors=True)
    zip_path = TEMP_DIR / f"{safe_job}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with JOBS_LOCK:
        JOBS.pop(job_id, None)
    return jsonify({"status": "cleaned"})


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)