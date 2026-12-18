from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .obs_player import ObsMediaPlayer

ROOT = Path(os.getenv("AVATARLIVE_DATA", "/data"))
MEDIA_ROOT = Path(os.getenv("AVATARLIVE_MEDIA", str(ROOT / "media"))).resolve()
DB_PATH = Path(os.getenv("AVATARLIVE_DB", str(ROOT / "avatarlive.db")))
STANDBY_INTERVAL = float(os.getenv("STANDBY_INTERVAL", "2"))
OBS_ENABLED = os.getenv("OBS_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
LOG = logging.getLogger("avatarlive")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

EVENT_PRIORITIES = {"gift": 0, "membership": 0, "super_chat": 0, "song_request": 1,
                    "chat": 2, "follow": 2, "like": 2, "join": 2}
ASSET_TYPES = {"song", "welcome", "thanks", "interaction", "standby", "other"}


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, asset_type TEXT NOT NULL,
            path TEXT NOT NULL UNIQUE, tags TEXT NOT NULL DEFAULT '[]',
            duration REAL, enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS seen_events (
            event_id TEXT PRIMARY KEY, created_at REAL NOT NULL)""")


class AssetIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    asset_type: Literal["song", "welcome", "thanks", "interaction", "standby", "other"]
    path: str
    tags: list[str] = []
    duration: float | None = None


class LiveEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    platform: str = "manual"
    event_type: Literal["gift", "membership", "super_chat", "song_request", "chat", "follow", "like", "join"]
    user_id: str | None = None
    user_name: str | None = None
    text: str = ""
    song_title: str | None = None
    gift_name: str | None = None
    amount: float | None = None
    payload: dict[str, Any] = {}


class QueueItem(BaseModel):
    id: str
    asset_id: str
    title: str
    asset_type: str
    path: str
    priority: int
    source_event: str | None = None
    created_at: float
    duration: float | None = None


class Playback:
    def __init__(self) -> None:
        self.queues: dict[int, asyncio.PriorityQueue] = {i: asyncio.PriorityQueue() for i in range(4)}
        self.current: dict[str, Any] | None = None
        self.history: list[dict[str, Any]] = []
        self.status = "idle"
        self.sequence = 0
        self.clients: set[WebSocket] = set()
        self.wakeup = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()
        self.player = ObsMediaPlayer() if OBS_ENABLED else None
        self.last_error: str | None = None

    async def broadcast(self, event: dict[str, Any]) -> None:
        stale = []
        for ws in self.clients:
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.clients.discard(ws)

    async def enqueue(self, item: QueueItem) -> None:
        self.sequence += 1
        await self.queues[item.priority].put((self.sequence, item.model_dump()))
        self.wakeup.set()
        await self.broadcast({"type": "queue_updated", "item": item.model_dump()})

    async def next_item(self) -> dict[str, Any] | None:
        for priority in range(4):
            q = self.queues[priority]
            if not q.empty():
                _, item = await q.get()
                q.task_done()
                return item
        return None

    def queue_snapshot(self) -> list[dict[str, Any]]:
        items = []
        for priority, q in self.queues.items():
            items.extend(x[1] for x in list(q._queue))
        return sorted(items, key=lambda x: (x["priority"], x["created_at"]))

    def has_higher_priority(self, priority: int) -> bool:
        return any(not self.queues[p].empty() for p in range(priority))

    async def run(self) -> None:
        resume_stack: list[dict[str, Any]] = []
        while True:
            item = None
            if resume_stack:
                candidate = resume_stack[-1]
                if not self.has_higher_priority(candidate["priority"]):
                    item = resume_stack.pop()
            if item is None:
                item = await self.next_item()
            if item is None:
                standby = find_standby()
                if standby:
                    item = asset_to_item(standby, priority=3)
                else:
                    self.status = "idle"
                    self.wakeup.clear()
                    if any(not q.empty() for q in self.queues.values()):
                        continue
                    await self.broadcast({"type": "playback_idle"})
                    await self.wakeup.wait()
                    continue

            async with self.lock:
                self.current = item
                self.status = "starting"
                self.last_error = None
            await self.broadcast({"type": "playback_started", "item": item, "engine": "obs" if self.player else "simulation"})

            if self.player is None:
                duration = item.get("duration") or 30.0
                started = time.monotonic()
                while time.monotonic() - started < duration:
                    await asyncio.sleep(0.25)
                    if item["priority"] > 0 and self.has_higher_priority(item["priority"]):
                        break
                interrupted = time.monotonic() - started < duration
                cursor = time.monotonic() - started
            else:
                interrupted = False
                cursor = 0.0
                try:
                    self.status = "playing"
                    await self.player.play(
                        item["path"],
                        looping=item["asset_type"] == "standby",
                        cursor=float(item.get("_resume_cursor", 0.0)),
                    )
                    await self.broadcast({"type": "player_connected", "engine": "obs"})
                    while True:
                        await asyncio.sleep(0.3)
                        media = await self.player.status()
                        if item["priority"] > 0 and self.has_higher_priority(item["priority"]):
                            cursor = media["cursor"]
                            await self.player.pause()
                            interrupted = True
                            break
                        state = media["state"].upper()
                        if state.endswith("ERROR"):
                            raise RuntimeError(f"OBS reported media error for {item['path']}")
                        if state.endswith("ENDED") or state.endswith("STOPPED"):
                            break
                        if state.endswith("UNKNOWN") and time.monotonic() - item["created_at"] > 15:
                            raise RuntimeError("OBS media state is UNKNOWN; verify the configured Media Source")
                except Exception as exc:
                    self.last_error = str(exc)
                    LOG.exception("OBS playback failed for %s", item.get("path"))
                    try:
                        await self.player.stop()
                    except Exception:
                        LOG.exception("Failed to stop OBS media source after playback error")
                    await self.broadcast({"type": "playback_error", "item": item, "error": self.last_error})
                    interrupted = False

            async with self.lock:
                if interrupted:
                    item["_resume_cursor"] = cursor
                    resume_stack.append(item)
                elif self.last_error is None:
                    self.history.insert(0, item)
                    self.history = self.history[:50]
                self.current = None
                self.status = "idle"
            await self.broadcast({
                "type": "playback_interrupted" if interrupted else ("playback_error" if self.last_error else "playback_finished"),
                "item": item,
                "resume_cursor": cursor if interrupted else None,
                "error": self.last_error,
            })
            if interrupted:
                continue
            if item["asset_type"] == "standby" and self.player is None:
                continue


def asset_to_item(row: sqlite3.Row, priority: int = 1, source_event: str | None = None) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "asset_id": row["id"], "title": row["title"],
            "asset_type": row["asset_type"], "path": row["path"], "duration": row["duration"],
            "priority": priority, "source_event": source_event, "created_at": time.time()}


def find_standby() -> sqlite3.Row | None:
    with db() as c:
        return c.execute("SELECT * FROM assets WHERE enabled=1 AND asset_type='standby' ORDER BY RANDOM() LIMIT 1").fetchone()


def list_assets(asset_type: str | None = None) -> list[sqlite3.Row]:
    with db() as c:
        if asset_type:
            return c.execute("SELECT * FROM assets WHERE enabled=1 AND asset_type=? ORDER BY title", (asset_type,)).fetchall()
        return c.execute("SELECT * FROM assets WHERE enabled=1 ORDER BY asset_type,title").fetchall()


def match_asset(event: LiveEvent) -> sqlite3.Row | None:
    assets = list_assets()
    if event.event_type == "song_request":
        needle = (event.song_title or event.text).strip().casefold()
        candidates = [a for a in assets if a["asset_type"] == "song"]
        for a in candidates:
            if a["title"].casefold() == needle or needle in [t.casefold() for t in json.loads(a["tags"])]:
                return a
        for a in candidates:
            if needle and needle in a["title"].casefold():
                return a
    elif event.event_type in {"gift", "membership", "super_chat"}:
        candidates = [a for a in assets if a["asset_type"] == "thanks"]
        terms = [x.casefold() for x in (event.gift_name, event.text) if x]
        for a in candidates:
            tags = [t.casefold() for t in json.loads(a["tags"])]
            if any(term in tags or term in a["title"].casefold() for term in terms):
                return a
        return candidates[0] if candidates else None
    elif event.event_type in {"follow", "join"}:
        candidates = [a for a in assets if a["asset_type"] == "welcome"]
        return candidates[0] if candidates else None
    elif event.event_type in {"chat", "like"}:
        candidates = [a for a in assets if a["asset_type"] == "interaction"]
        return candidates[0] if candidates else None
    return None


playback = Playback()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    playback.task = asyncio.create_task(playback.run())
    yield
    if playback.task:
        playback.task.cancel()
    if playback.player:
        await playback.player.close()


app = FastAPI(title="AvatarLive API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","), allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {
        "status": "ok",
        "video_generation": False,
        "media_root": str(MEDIA_ROOT),
        "playback_engine": "obs" if playback.player else "simulation",
        "obs_enabled": bool(playback.player),
    }


@app.get("/api/assets")
def assets(asset_type: str | None = None):
    return [dict(r) | {"tags": json.loads(r["tags"])} for r in list_assets(asset_type)]


@app.post("/api/assets", status_code=201)
def add_asset(data: AssetIn):
    path = Path(data.path).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(400, "Media file does not exist on the server")
    if path.suffix.lower() not in {".mp4", ".mkv", ".mov", ".webm", ".avi"}:
        raise HTTPException(400, "Unsupported video format")
    asset_id = str(uuid.uuid4())
    try:
        with db() as c:
            c.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,1,?)",
                      (asset_id, data.title, data.asset_type, str(path),
                       json.dumps(data.tags, ensure_ascii=False), data.duration, time.time()))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This media path is already registered")
    return {"id": asset_id, **data.model_dump(), "enabled": True}


@app.post("/api/assets/scan")
def scan_assets():
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    added = 0
    extensions = {".mp4", ".mkv", ".mov", ".webm", ".avi"}
    for path in MEDIA_ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in extensions:
            continue
        relative = path.relative_to(MEDIA_ROOT)
        parts = relative.parts
        folder = parts[0].lower() if len(parts) > 1 else "other"
        asset_type = folder if folder in ASSET_TYPES else "other"
        try:
            with db() as c:
                c.execute("INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?,1,?)",
                          (str(uuid.uuid5(uuid.NAMESPACE_URL, str(path))), path.stem, asset_type,
                           str(path.resolve()), "[]", None, time.time()))
                added += c.total_changes
        except sqlite3.Error:
            LOG.exception("Failed to index %s", path)
    return {"indexed": added, "media_root": str(MEDIA_ROOT)}


@app.post("/api/events")
async def ingest_event(event: LiveEvent):
    with db() as c:
        try:
            c.execute("INSERT INTO seen_events VALUES (?,?)", (event.event_id, time.time()))
        except sqlite3.IntegrityError:
            return {"accepted": False, "duplicate": True}
    asset = match_asset(event)
    if asset is None:
        await playback.broadcast({"type": "event_unmatched", "event": event.model_dump()})
        return {"accepted": True, "matched": False, "message": "No matching pre-produced asset"}
    priority = EVENT_PRIORITIES[event.event_type]
    item = QueueItem(**asset_to_item(asset, priority, event.event_id))
    await playback.enqueue(item)
    return {"accepted": True, "matched": True, "queued": item.model_dump()}


@app.get("/api/playback")
def playback_status():
    return {"status": playback.status, "current": playback.current,
            "queue": playback.queue_snapshot(), "history": playback.history,
            "engine": "obs" if playback.player else "scheduler-simulation", "last_error": playback.last_error}


@app.post("/api/playback/queue/{asset_id}")
async def queue_asset(asset_id: str, priority: int = 1):
    if priority not in range(4):
        raise HTTPException(400, "priority must be 0..3")
    with db() as c:
        row = c.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (asset_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Asset not found")
    item = QueueItem(**asset_to_item(row, priority))
    await playback.enqueue(item)
    return item


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    playback.clients.add(ws)
    await ws.send_json({"type": "snapshot", **playback_status()})
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        playback.clients.discard(ws)
