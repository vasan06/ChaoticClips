"""Local-only ChaoticClips studio API. No YouTube downloading."""
import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

ROOT = Path(__file__).resolve().parent
TMP = Path(tempfile.gettempdir()) / "chaoticclips-studio"
TMP.mkdir(exist_ok=True)
MAX_BYTES = 2 * 1024**3
MAX_DURATION = 180
TTL = 6 * 3600
SOURCES = {}
GUARD = threading.Lock()

app = FastAPI(title="ChaoticClips Studio")
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "ffmpeg": shutil.which("ffmpeg") is not None, "ffprobe": shutil.which("ffprobe") is not None}


def cleanup_expired():
    now = time.time()
    with GUARD:
        expired = [key for key, src in SOURCES.items() if now - src["created"] > TTL]
        for key in expired:
            SOURCES.pop(key)["path"].unlink(missing_ok=True)


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30,
    )
    try:
        value = float(result.stdout.strip())
        if result.returncode or not (0 < value < 864000):
            raise ValueError("invalid duration")
        return value
    except ValueError:
        raise HTTPException(422, "Not a readable video file")


@app.post("/api/source")
async def source(file: UploadFile = File(...)):
    cleanup_expired()
    if not shutil.which("ffprobe"):
        raise HTTPException(503, "ffprobe is missing from PATH")
    filename = (file.filename or "").lower()
    if Path(filename).suffix not in {".mp4", ".mov", ".webm", ".mkv"}:
        raise HTTPException(415, "Upload an MP4, MOV, WebM or MKV video")
    key = uuid.uuid4().hex
    path = TMP / (key + Path(filename).suffix)
    total = 0
    try:
        with path.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise HTTPException(413, "Source exceeds 2 GiB")
                out.write(chunk)
        duration = await asyncio.to_thread(probe, path)
        with GUARD:
            SOURCES[key] = {"path": path, "created": time.time(), "duration": duration}
        return {"source_id": key, "duration": duration}
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@app.get("/api/source/{source_id}")
def stream_source(source_id: str):
    cleanup_expired()
    with GUARD:
        info = SOURCES.get(source_id)
    if not info:
        raise HTTPException(404, "Source expired or not found")
    return FileResponse(info["path"], media_type="video/mp4")


@app.delete("/api/source/{source_id}")
def delete_source(source_id: str):
    with GUARD:
        src = SOURCES.pop(source_id, None)
    if src:
        src["path"].unlink(missing_ok=True)
    return {"deleted": bool(src)}


class ExportOptions(BaseModel):
    source_id: str
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    max_seconds: float = Field(gt=0, le=MAX_DURATION)
    quality: int = 1080
    crop: str = "crop"
    caption: str = Field(default="", max_length=250)
    burn_caption: bool = False
    name: str = Field(default="clip", max_length=100)


def checked_range(start, end, max_seconds, duration):
    if start >= duration:
        raise ValueError("Start must be inside the video")
    if end <= start or end > duration + 0.05:
        raise ValueError("Invalid end point")
    if end - start > max_seconds + 0.05:
        raise ValueError("Clip exceeds maximum duration")
    return min(end, duration)


def render(options: ExportOptions, source_path: Path, destination: Path, duration: float):
    if not shutil.which("ffmpeg"):
        raise HTTPException(503, "ffmpeg is missing from PATH")
    try:
        end = checked_range(options.start, options.end, options.max_seconds, duration)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if options.quality not in {720, 1080} or options.crop not in {"crop", "pad"}:
        raise HTTPException(422, "Invalid export settings")
    width, height = (1080, 1920) if options.quality == 1080 else (720, 1280)
    if options.crop == "crop":
        filters = [f"scale={width}:{height}:force_original_aspect_ratio=increase",
                   f"crop={width}:{height}", "setsar=1"]
    else:
        filters = [f"scale={width}:{height}:force_original_aspect_ratio=decrease",
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black", "setsar=1"]
    caption_file = None
    if options.burn_caption and options.caption.strip():
        caption_file = TMP / f"{uuid.uuid4().hex}.txt"
        caption_file.write_text(options.caption.strip(), encoding="utf-8")
        # Resolve drawtext escaping independently of user-provided caption content.
        path_escaped = str(caption_file).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        filters.append(
            "drawtext=textfile='" + path_escaped + "':fontcolor=white:fontsize=" +
            str(40 if width == 1080 else 28) +
            ":borderw=3:bordercolor=black:x=(w-text_w)/2:y=h*0.78"
        )
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-ss", str(options.start), "-i", str(source_path),
           "-t", str(end - options.start), "-vf", ",".join(filters),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", str(destination)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode or not destination.is_file():
            raise HTTPException(500, "Export failed: " + result.stderr[-500:])
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Video encoding timed out")
    finally:
        if caption_file:
            caption_file.unlink(missing_ok=True)


@app.post("/api/export")
async def export(options: ExportOptions):
    cleanup_expired()
    with GUARD:
        src = SOURCES.get(options.source_id)
    if not src:
        raise HTTPException(404, "Upload a source video first")
    name = re.sub(r"[^a-zA-Z0-9_-]+", "-", options.name).strip("-") or "clip"
    destination = TMP / f"{uuid.uuid4().hex}.mp4"
    try:
        await asyncio.to_thread(render, options, src["path"], destination, src["duration"])
        return FileResponse(
            destination, filename=name + ".mp4", media_type="video/mp4",
            background=BackgroundTask(lambda: destination.unlink(missing_ok=True))
        )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
