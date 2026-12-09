"""Local AI Studio application and persistent production queue."""

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal
import hashlib
import json
import logging
import os
import re
import sqlite3
import uuid
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, model_validator
import keyring

from . import automation, production, publishing, research

BASE = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)
RETRY_DELAYS = (5, 20, 80)


class Brief(BaseModel):
    title: str = Field(default="", max_length=200)
    instructions: str = Field(default="", max_length=8000)
    format: Literal["short", "long"] = "short"
    duration: int | None = None
    language: Literal["en", "ta", "bilingual"] | None = None
    style: str = Field(default="auto", max_length=60)
    niche: str = Field(default="", max_length=100)
    content_type: str = Field(default="", max_length=100)
    gpu: bool = Field(default_factory=lambda: bool(os.environ.get("AI_STUDIO_GPU_ENCODER")))

    @model_validator(mode="after")
    def validate_brief(self):
        self.title = self.title.strip()
        if not self.title:
            instruction = self.instructions.strip()
            if not instruction:
                raise ValueError("Enter a title or custom instructions.")
            self.title = re.split(r"[\r\n]+|(?<=[.?!])\s", instruction, maxsplit=1)[0][:120].strip()
        if self.language is None:
            self.language = "ta" if re.search(r"[\u0b80-\u0bff]", self.title) else "en"
        if self.duration is None:
            self.duration = 24 if self.format == "short" else 480
        low, high = (15, 30) if self.format == "short" else (31, 1800)
        if not low <= self.duration <= high:
            raise ValueError(f"Choose a duration between {low} and {high} seconds.")
        return self


class Batch(BaseModel):
    briefs: list[Brief] = Field(min_length=1, max_length=50)


class Settings(BaseModel):
    emergency_stop: bool | None = None
    free_tier_confirmed: bool | None = None
    gemini_key: str | None = Field(default=None, max_length=512)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def next_publish_time(value, zone_name):
    zone = ZoneInfo(zone_name)
    local_now = datetime.now(zone)
    cutoff = local_now.astimezone(timezone.utc) + timedelta(minutes=3)
    for days in range(3):
        day = local_now.date() + timedelta(days=days)
        wall = datetime.combine(day, time.fromisoformat(value))
        for fold in (0, 1):
            instant = wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
            if instant > cutoff and instant.astimezone(zone).replace(tzinfo=None) == wall:
                return instant.isoformat()
    raise ValueError("Unable to find the next scheduled publishing time.")


class Studio:
    def __init__(self, root):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "jobs").mkdir(exist_ok=True)
        self.db = self.root / "studio.sqlite3"
        self.import_lock = Lock()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, brief TEXT NOT NULL, status TEXT NOT NULL,
                    stage_index INTEGER NOT NULL DEFAULT 0, active_stage TEXT,
                    error TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                    retry_at REAL NOT NULL DEFAULT 0, request TEXT,
                    idempotency_key TEXT UNIQUE, content_hash TEXT UNIQUE,
                    publication_pending INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def setting(self, name):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return bool(row and json.loads(row[0]))

    def stages(self, brief):
        return production.IMPORT_STAGES if brief.get("imported") else production.STAGES

    def as_job(self, row):
        brief = json.loads(row["brief"])
        stages = self.stages(brief)
        directory = self.root / "jobs" / row["id"]
        files = sorted(file.name for file in directory.iterdir() if file.is_file() and not file.name.startswith(".")) if directory.is_dir() else []
        index = row["stage_index"]
        return {
            "id": row["id"], "title": brief["title"], "status": row["status"],
            "stage": row["active_stage"] or (stages[index] if index < len(stages) else None),
            "progress": round(100 * index / len(stages)), "error": row["error"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "brief": brief, "files": files, "has_video": "final.mp4" in files,
            "pending_action": row["request"], "publication_pending": bool(row["publication_pending"]),
        }

    def get(self, job_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Job not found.")
        return self.as_job(row)

    def list(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 500").fetchall()
        return [self.as_job(row) for row in rows]

    def enqueue(self, brief, imported=None, *, idempotency_key=None):
        normalized = Brief.model_validate(brief).model_dump()
        if brief.get("publishing"):
            normalized["publishing"] = brief["publishing"]
        job_id = uuid.uuid4().hex
        directory = self.root / "jobs" / job_id
        content_hash = None
        if imported is not None:
            normalized["imported"] = True
            path = Path(imported)
            if path.suffix.lower() != ".mp4":
                raise ValueError("Only MP4 files can be imported.")
            with self.import_lock:
                directory.mkdir()
                try:
                    digest = hashlib.sha256()
                    before = path.stat()
                    with path.open("rb") as source, (directory / "original.mp4").open("xb") as destination:
                        while block := source.read(1024 * 1024):
                            digest.update(block)
                            destination.write(block)
                    after = path.stat()
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise OSError("The MP4 changed during import.")
                    content_hash = digest.hexdigest()
                except BaseException:
                    (directory / "original.mp4").unlink(missing_ok=True)
                    directory.rmdir()
                    raise
        now = timestamp()
        try:
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    "SELECT id FROM jobs WHERE idempotency_key = ? OR content_hash = ?",
                    (idempotency_key, content_hash),
                ).fetchone()
                if not existing:
                    db.execute(
                        "INSERT INTO jobs (id,brief,status,idempotency_key,content_hash,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                        (job_id, json.dumps(normalized), "queued", idempotency_key, content_hash, now, now),
                    )
        except BaseException:
            if imported is not None:
                (directory / "original.mp4").unlink(missing_ok=True)
                directory.rmdir()
            raise
        if existing and imported is not None:
            (directory / "original.mp4").unlink(missing_ok=True)
            directory.rmdir()
        return self.get(existing["id"] if existing else job_id)

    def action(self, job_id, action):
        states = {
            "pause": {"queued", "running", "retrying"},
            "resume": {"paused"},
            "cancel": {"queued", "running", "paused", "retrying", "failed"},
            "retry": {"failed", "retrying"},
        }
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,request FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Job not found.")
            if action not in states:
                raise HTTPException(404, "Unknown job action.")
            if row["status"] not in states[action] or row["request"]:
                raise HTTPException(409, "That action is unavailable for this job state.")
            if row["status"] == "running":
                db.execute("UPDATE jobs SET request=?,updated_at=? WHERE id=?", (action, timestamp(), job_id))
            else:
                status = {"pause": "paused", "resume": "queued", "cancel": "cancelled", "retry": "queued"}[action]
                db.execute(
                    "UPDATE jobs SET status=?, error=NULL, attempts=0, retry_at=0, updated_at=? WHERE id=?",
                    (status, timestamp(), job_id),
                )
        return self.get(job_id)

    def recover(self):
        with self.connect() as db:
            db.execute("""
                UPDATE jobs SET status=CASE request WHEN 'cancel' THEN 'cancelled'
                    WHEN 'pause' THEN 'paused' ELSE 'queued' END, request=NULL, active_stage=NULL
                WHERE status='running'
            """)

    def step(self):
        now = datetime.now(timezone.utc).timestamp()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT * FROM jobs WHERE status IN ('queued','retrying') AND retry_at <= ?
                ORDER BY created_at LIMIT 1
            """, (now,)).fetchone()
            if row is None:
                return False
            brief = json.loads(row["brief"])
            stages = self.stages(brief)
            stage = stages[row["stage_index"]]
            db.execute(
                "UPDATE jobs SET status='running', active_stage=?, updated_at=? WHERE id=?",
                (stage, timestamp(), row["id"]),
            )
        directory = self.root / "jobs" / row["id"]
        directory.mkdir(exist_ok=True)
        brief["free_tier_confirmed"] = self.setting("free_tier_confirmed")
        error = None
        recoverable = False
        try:
            handler = production.run_import_stage if brief.get("imported") else production.run_stage
            handler(stage, directory, brief)
        except Exception as exc:
            try:
                secret = research.get_gemini_key()
            except keyring.errors.KeyringError:
                secret = None
            error = str(exc) or type(exc).__name__
            if secret:
                error = error.replace(secret, "[redacted]")
            error = error[:1500]
            recoverable = isinstance(exc, (TimeoutError, ConnectionError)) or getattr(exc, "retryable", False)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            request = db.execute("SELECT request FROM jobs WHERE id=?", (row["id"],)).fetchone()[0]
            next_index = row["stage_index"] + (error is None)
            attempts = row["attempts"] + 1 if error else 0
            retry_at = 0
            if request == "cancel":
                status = "cancelled"
            elif request == "pause" and next_index < len(stages):
                status = "paused"
            elif error:
                status = "failed"
                if recoverable and attempts <= len(RETRY_DELAYS):
                    status = "retrying"
                    retry_at = datetime.now(timezone.utc).timestamp() + RETRY_DELAYS[attempts - 1]
            elif next_index == len(stages):
                status = "completed"
            else:
                status = "queued"
            db.execute("""
                UPDATE jobs SET status=?, stage_index=?, active_stage=NULL, request=NULL, error=?,
                    retry_at=?, attempts=?, publication_pending=?, updated_at=? WHERE id=?
            """, (
                status, next_index, error, retry_at, attempts,
                int(status == "completed" and bool(brief.get("publishing"))), timestamp(), row["id"],
            ))
        return True

    def dispatch_publications(self, app):
        with self.connect() as db:
            jobs = db.execute("SELECT id,brief FROM jobs WHERE publication_pending=1").fetchall()
        for job in jobs:
            if self.setting("emergency_stop"):
                return
            try:
                config = json.loads(job["brief"])["publishing"]
                publish_at = None
                if config.get("time"):
                    publish_at = next_publish_time(config["time"], config["timezone"])
                publishing.enqueue_automatic(app, job["id"], {
                    "publish_at": publish_at,
                    "privacy": "private" if publish_at else "public",
                    "made_for_kids": config.get("made_for_kids"),
                    "synthetic_content": config.get("contains_synthetic_media"),
                })
            except Exception:
                LOG.debug("Automatic publishing handoff deferred for job %s", job["id"])
                continue
            with self.connect() as db:
                db.execute("UPDATE jobs SET publication_pending=0 WHERE id=?", (job["id"],))

    def run(self, app, stop):
        while not stop.is_set():
            try:
                if not self.setting("emergency_stop"):
                    self.dispatch_publications(app)
                    if self.step():
                        continue
            except Exception:
                LOG.error("Production worker encountered an internal error.")
                self.recover()
            stop.wait(1)


def create_app(runtime=None):
    @asynccontextmanager
    async def lifespan(app):
        studio = Studio(Path(runtime or os.environ.get("AI_STUDIO_RUNTIME", BASE / "runtime")).resolve())
        studio.recover()
        app.state.studio = studio
        app.state.studio_root = studio.root
        app.state.enqueue = studio.enqueue
        app.state.job_completed = lambda job_id: studio.get(job_id)["status"] == "completed"
        app.state.emergency_stopped = lambda: studio.setting("emergency_stop")
        stop = Event()
        workers = [
            Thread(target=studio.run, args=(app, stop), daemon=True, name="production"),
            Thread(target=automation.run, args=(app, stop), daemon=True, name="automation"),
        ]
        youtube_stop = publishing.start_youtube_worker(app)
        for worker in workers:
            worker.start()
        try:
            yield
        finally:
            stop.set()
            youtube_stop.set()
            for worker in workers:
                worker.join(timeout=3)

    app = FastAPI(title="ChaoticClips AI Studio", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.include_router(automation.automation_router)
    app.include_router(publishing.youtube_router)

    @app.middleware("http")
    async def prevent_cross_site_writes(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            allowed = {str(request.base_url).rstrip("/"), "http://localhost:3000", "http://127.0.0.1:3000"}
            if origin and origin not in allowed:
                return JSONResponse({"detail": "Open Studio from its local address."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path == "/api/settings":
            return JSONResponse({"detail": "Check the submitted settings values."}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    @app.get("/api/jobs")
    def jobs():
        return app.state.studio.list()

    @app.post("/api/jobs", status_code=201)
    def create_job(brief: Brief):
        return app.state.studio.enqueue(brief.model_dump())

    @app.post("/api/jobs/batch", status_code=201)
    def batch_jobs(batch: Batch):
        return [app.state.studio.enqueue(brief.model_dump()) for brief in batch.briefs]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        return app.state.studio.get(job_id)

    @app.put("/api/jobs/{job_id}/{action}")
    def job_action(job_id: str, action: str):
        return app.state.studio.action(job_id, action)

    @app.get("/api/jobs/{job_id}/files/{name}")
    def job_file(job_id: str, name: str):
        job = app.state.studio.get(job_id)
        directory = app.state.studio_root / "jobs" / job_id
        if name not in job["files"] or (directory / name).resolve().parent != directory.resolve():
            raise HTTPException(404, "File not found.")
        return FileResponse(directory / name)

    @app.get("/api/topics")
    def topics(niche: str = ""):
        try:
            return research.discover_topics(niche[:100])
        except Exception as exc:
            raise HTTPException(503, "Topic discovery is temporarily unavailable.") from exc

    @app.get("/api/settings")
    def settings():
        return {
            "emergency_stop": app.state.studio.setting("emergency_stop"),
            "free_tier_confirmed": app.state.studio.setting("free_tier_confirmed"),
            "gemini_configured": bool(research.get_gemini_key()),
        }

    @app.put("/api/settings")
    def update_settings(update: Settings):
        studio = app.state.studio
        if update.gemini_key:
            if update.free_tier_confirmed is False or not (
                update.free_tier_confirmed or studio.setting("free_tier_confirmed")
            ):
                raise HTTPException(422, "Confirm your Gemini API project has billing disabled.")
            try:
                keyring.set_password("chaoticclips-ai-studio", "gemini", update.gemini_key.strip())
            except keyring.errors.KeyringError as exc:
                raise HTTPException(503, "The OS credential store is unavailable.") from exc
        with studio.connect() as db:
            for name in ("emergency_stop", "free_tier_confirmed"):
                value = getattr(update, name)
                if value is not None:
                    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (name, json.dumps(value)))
        return settings()

    dist = BASE / "web" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/mark.svg", include_in_schema=False)
        def mark():
            if not (dist / "mark.svg").is_file():
                raise HTTPException(404, "Icon not found.")
            return FileResponse(dist / "mark.svg")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Endpoint not found.")
            return FileResponse(dist / "index.html")
    return app


app = create_app()
