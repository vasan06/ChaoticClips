"""Durable, local production workflows for scheduled topics and MP4 imports."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import struct
import subprocess
import time
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


automation_router = APIRouter(prefix="/api/workflows", tags=["workflows"])
LOGGER = logging.getLogger(__name__)
SCAN_SECONDS = 5
STABLE_SECONDS = 20
PRODUCTION_FIELDS = {"format", "duration", "language", "style", "instructions", "niche", "content_type"}


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["watch", "recurring"]
    enabled: bool = True
    folder: str | None = None
    titles: list[str] = Field(default_factory=list, max_length=100)
    timezone: str = "UTC"
    times: list[str] = Field(default_factory=lambda: ["09:00"], min_length=1, max_length=24)
    daily_target: int = Field(default=1, ge=1, le=50)
    brief: dict[str, Any] = Field(default_factory=dict)
    publish_mode: Literal["manual", "automatic"] = "manual"
    publish_time: str | None = None
    contains_synthetic_media: bool = True
    made_for_kids: bool = False

    @field_validator("timezone")
    @classmethod
    def validate_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use an IANA time zone, for example Asia/Kolkata") from exc
        return value

    @field_validator("times")
    @classmethod
    def validate_times(cls, values: list[str]) -> list[str]:
        return sorted({_validate_time(value) for value in values})

    @field_validator("publish_time")
    @classmethod
    def validate_publish_time(cls, value: str | None) -> str | None:
        return _validate_time(value) if value else None

    @field_validator("titles")
    @classmethod
    def validate_titles(cls, values: list[str]) -> list[str]:
        titles = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(title) > 200 for title in titles):
            raise ValueError("Titles must be at most 200 characters")
        return titles

    @model_validator(mode="after")
    def validate_kind(self) -> Workflow:
        if self.kind == "watch" and (not self.folder or not Path(self.folder).expanduser().is_absolute()):
            raise ValueError("A watched folder must be an absolute path")
        return self


def _validate_time(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError as exc:
        raise ValueError("Use 24-hour time in HH:MM format") from exc
    return parsed.strftime("%H:%M")


@contextmanager
def _database(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(root / "workflows.sqlite3", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS workflow (
                id TEXT PRIMARY KEY,
                config TEXT NOT NULL,
                created REAL NOT NULL,
                last_result TEXT,
                next_notice TEXT
            );
            CREATE TABLE IF NOT EXISTS item (
                workflow_id TEXT REFERENCES workflow(id) ON DELETE CASCADE,
                item_key TEXT,
                signature TEXT NOT NULL DEFAULT '',
                first_seen REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_try REAL NOT NULL DEFAULT 0,
                job_id TEXT,
                title TEXT,
                PRIMARY KEY (workflow_id, item_key)
            );
            """
        )
        with connection:
            yield connection
    finally:
        connection.close()


def _present(row: sqlite3.Row) -> dict:
    return {
        **json.loads(row["config"]),
        "id": row["id"],
        "last_result": row["last_result"],
        "next_notice": row["next_notice"],
    }


def _lookup(db: sqlite3.Connection, workflow_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM workflow WHERE id = ?", (workflow_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Workflow not found")
    return row


@automation_router.get("")
def list_workflows(request: Request) -> list[dict]:
    with _database(request.app.state.studio_root) as db:
        return [_present(row) for row in db.execute("SELECT * FROM workflow ORDER BY created, id")]


@automation_router.post("", status_code=201)
def create_workflow(config: Workflow, request: Request) -> dict:
    workflow_id = uuid4().hex
    with _database(request.app.state.studio_root) as db:
        db.execute(
            "INSERT INTO workflow (id, config, created) VALUES (?, ?, ?)",
            (workflow_id, config.model_dump_json(), time.time()),
        )
        return _present(_lookup(db, workflow_id))


@automation_router.patch("/{workflow_id}")
def update_workflow(workflow_id: str, changes: dict, request: Request) -> dict:
    with _database(request.app.state.studio_root) as db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(_lookup(db, workflow_id)["config"])
        try:
            config = Workflow.model_validate(current | changes)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
        db.execute(
            "UPDATE workflow SET config = ?, next_notice = NULL WHERE id = ?",
            (config.model_dump_json(), workflow_id),
        )
        return _present(_lookup(db, workflow_id))


@automation_router.delete("/{workflow_id}", status_code=204, response_class=Response, response_model=None)
def delete_workflow(workflow_id: str, request: Request) -> None:
    with _database(request.app.state.studio_root) as db:
        deleted = db.execute("DELETE FROM workflow WHERE id = ?", (workflow_id,)).rowcount
        if not deleted:
            raise HTTPException(404, "Workflow not found")


def _signature(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise OSError("Only regular MP4 files can be imported")
    entry = path.stat()
    return f"{entry.st_dev}:{entry.st_ino}:{entry.st_size}:{entry.st_mtime_ns}:{entry.st_ctime_ns}"


def _has_complete_mp4(path: Path) -> bool:
    """Check declared box boundaries as well as the actual video stream."""
    size = path.stat().st_size
    boxes = set()
    with path.open("rb") as source:
        read_bytes = 0
        while read_bytes < size:
            data = source.read(8)
            if len(data) != 8:
                return False
            length, kind = struct.unpack(">I4s", data)
            header = 8
            # A zero-length box extends to EOF without declaring its expected size.
            # Stability and ffprobe are the available checks for this MP4 variant.
            if length == 0:
                length = size - read_bytes
            elif length == 1:
                extended = source.read(8)
                if len(extended) != 8:
                    return False
                length = struct.unpack(">Q", extended)[0]
                header = 16
            if length < header or read_bytes + length > size:
                return False
            boxes.add(kind)
            read_bytes += length
            source.seek(read_bytes)
    if not {b"moov", b"mdat"} <= boxes:
        return False
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-count_packets", "-show_entries", "stream=nb_read_packets",
            "-of", "csv=p=0", str(path),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if result.returncode or result.stderr.strip():
        return False
    return any(line.isdigit() and int(line) > 0 for line in result.stdout.splitlines())


def _slot_items(config: Workflow, now: datetime):
    day = now.date().isoformat()
    each, remainder = divmod(config.daily_target, len(config.times))
    occurrence = 0
    for index, start in enumerate(config.times):
        if start > now.strftime("%H:%M"):
            return
        for _ in range(each + (index < remainder)):
            title = None
            if config.titles:
                offset = now.date().toordinal() * config.daily_target + occurrence
                title = config.titles[offset % len(config.titles)]
            yield f"schedule:{day}:{occurrence}", title
            occurrence += 1


def _active(db: sqlite3.Connection, workflow_id: str, original: str) -> bool:
    row = db.execute("SELECT config FROM workflow WHERE id = ?", (workflow_id,)).fetchone()
    return row is not None and row["config"] == original


def _observe(
    db: sqlite3.Connection, workflow_id: str, key: str, signature: str, now: float,
) -> sqlite3.Row:
    db.execute(
        """
        INSERT INTO item (workflow_id, item_key, signature, first_seen)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (workflow_id, item_key) DO UPDATE SET
            signature = excluded.signature, first_seen = excluded.first_seen,
            attempts = 0, next_try = 0, job_id = NULL, title = NULL
        WHERE item.signature != excluded.signature
        """,
        (workflow_id, key, signature, now),
    )
    return db.execute(
        "SELECT * FROM item WHERE workflow_id = ? AND item_key = ?", (workflow_id, key)
    ).fetchone()


def _record_failure(root: Path, item: sqlite3.Row, now: float, message: str) -> None:
    attempts = item["attempts"] + 1
    delay = min(3600, 15 * 2 ** min(attempts - 1, 8))
    with _database(root) as db:
        db.execute(
            """
            UPDATE item SET attempts = ?, next_try = ?
            WHERE workflow_id = ? AND item_key = ? AND signature = ? AND job_id IS NULL
            """,
            (
                attempts, now + delay, item["workflow_id"], item["item_key"], item["signature"],
            ),
        )
        db.execute(
            "UPDATE workflow SET last_result = ? WHERE id = ?",
            (f"{message} Retrying in {delay}s.", item["workflow_id"]),
        )


def _dispatch(app, row: sqlite3.Row, config: Workflow, key: str, now: float, *,
              title: str | None = None, source: Path | None = None) -> None:
    workflow_id = row["id"]
    root = app.state.studio_root
    if source is not None:
        try:
            signature = _signature(source)
        except OSError:
            return
    else:
        signature = ""
    with _database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if not _active(db, workflow_id, row["config"]):
            return
        item = _observe(db, workflow_id, key, signature, now)
    if item["job_id"] or item["next_try"] > now or app.state.emergency_stopped():
        return
    if source is not None and now - item["first_seen"] < STABLE_SECONDS:
        return

    try:
        if source is not None:
            if not _has_complete_mp4(source) or _signature(source) != signature:
                _record_failure(root, item, now, f"Waiting for {source.name[:120]} to become a valid MP4.")
                return
            title = source.stem.replace("_", " ").replace("-", " ").strip()[:200] or "Imported video"
        elif not title:
            title = item["title"] or _discover_title(config, key)
            with _database(root) as db:
                db.execute(
                    "UPDATE item SET title = ? WHERE workflow_id = ? AND item_key = ?",
                    (title, workflow_id, key),
                )

        brief = {name: value for name, value in config.brief.items() if name in PRODUCTION_FIELDS}
        brief["title"] = title
        if config.publish_mode == "automatic":
            brief["publishing"] = {
                "mode": "automatic",
                "time": config.publish_time,
                "timezone": config.timezone,
                "contains_synthetic_media": config.contains_synthetic_media,
                "made_for_kids": config.made_for_kids,
            }
        with _database(root) as db:
            if not _active(db, workflow_id, row["config"]) or app.state.emergency_stopped():
                return
        if source is not None and _signature(source) != signature:
            return
        job = app.state.enqueue(
            brief, imported=source, idempotency_key=f"workflow:{workflow_id}:{key}:{signature}"
        )
        with _database(root) as db:
            db.execute(
                "UPDATE item SET job_id = ? WHERE workflow_id = ? AND item_key = ? AND signature = ?",
                (job["id"], workflow_id, key, signature),
            )
            db.execute(
                "UPDATE workflow SET last_result = ? WHERE id = ?",
                (f"Queued {title[:120]}", workflow_id),
            )
    except FileNotFoundError:
        _record_failure(root, item, now, "MP4 or ffprobe is unavailable.")
    except (OSError, subprocess.TimeoutExpired):
        _record_failure(root, item, now, "Could not inspect the MP4.")
    except Exception:
        LOGGER.warning("Workflow could not enqueue an item (workflow %s)", workflow_id)
        _record_failure(root, item, now, "Could not queue this item.")


def _discover_title(config: Workflow, key: str) -> str:
    if __package__:
        from .research import discover_topics
    else:
        from research import discover_topics

    topics = discover_topics(niche=str(config.brief.get("niche", "")), limit=min(20, config.daily_target or 1))
    titles = [topic["title"] for topic in topics if isinstance(topic, dict) and topic.get("title")]
    if not titles:
        raise ValueError("Topic discovery returned no titles")
    slot = int(key.rsplit(":", 1)[1])
    return titles[slot % len(titles)][:200]


def tick(app, now: float | None = None) -> None:
    """Evaluate due occurrences and candidate MP4s in one pass."""
    if app.state.emergency_stopped():
        return
    now = time.time() if now is None else now
    root = app.state.studio_root
    with _database(root) as db:
        rows = db.execute("SELECT * FROM workflow ORDER BY created").fetchall()
    for row in rows:
        config = Workflow.model_validate_json(row["config"])
        if not config.enabled:
            continue
        if config.kind == "watch":
            folder = Path(config.folder).expanduser()
            try:
                files = sorted(folder.iterdir())
                notice = f"Watching {folder}"
            except OSError:
                files = []
                notice = "The watched folder is unavailable."
            for source in files:
                if source.suffix.lower() == ".mp4":
                    _dispatch(app, row, config, f"file:{source}", now, source=source)
        else:
            local_now = datetime.fromtimestamp(now, timezone.utc).astimezone(ZoneInfo(config.timezone))
            notice = f"Daily at {', '.join(config.times)} ({config.timezone})"
            for key, title in _slot_items(config, local_now):
                _dispatch(app, row, config, key, now, title=title)
        with _database(root) as db:
            db.execute(
                "UPDATE workflow SET next_notice = ? WHERE id = ? AND config = ? AND next_notice IS NOT ?",
                (notice, row["id"], row["config"], notice),
            )


def run(app, stop_event) -> None:
    """Background thread target. SQLite and enqueue idempotency handle restarts."""
    while not stop_event.is_set():
        try:
            tick(app)
        except Exception:
            LOGGER.exception("Workflow scan failed")
        stop_event.wait(SCAN_SECONDS)
