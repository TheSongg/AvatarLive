from __future__ import annotations

import asyncio
import json
import hashlib
import logging
import mimetypes
import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote as urlquote

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .obs_player import ObsMediaPlayer
from .media_probe import MediaProbeError, probe_media, validate_asset_type
from .adapters import AdapterNotFound, get_adapter
from .douyinlive_client import DouyinLiveConnector
from .ai_intent import ai_intent_enabled, ai_intent_status, classify_comment, normalize_decision

ROOT = Path(os.getenv("AVATARLIVE_DATA", "/data"))
MEDIA_ROOT = Path(os.getenv("AVATARLIVE_MEDIA", str(ROOT / "media"))).resolve()
DB_PATH = Path(os.getenv("AVATARLIVE_DB", str(ROOT / "avatarlive.db")))
OBS_ENABLED = os.getenv("OBS_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
OBS_P0_MODE = os.getenv("OBS_P0_MODE", "pause").strip().lower()
if OBS_P0_MODE not in {"pause", "overlay"}:
    raise RuntimeError("OBS_P0_MODE must be 'pause' or 'overlay'")
if OBS_P0_MODE == "overlay" and not OBS_ENABLED:
    raise RuntimeError("OBS_ENABLED=true is required when OBS_P0_MODE=overlay")
LOG = logging.getLogger("avatarlive")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

EVENT_PRIORITIES = {"gift": 0, "membership": 0, "super_chat": 0, "song_request": 1,
                    "fan_club_join": 1, "chat": 2, "follow": 2, "like": 2, "join": 2}
RULE_CONDITION_KEYS = {"gift_name", "membership_kind", "membership_level",
                       "min_amount", "max_amount", "text_contains", "min_gift_count"}
SONG_USER_COOLDOWN = max(0.0, float(os.getenv("SONG_USER_COOLDOWN_SECONDS", "60")))
SONG_GLOBAL_COOLDOWN = max(0.0, float(os.getenv("SONG_GLOBAL_COOLDOWN_SECONDS", "30")))
EVENT_AUDIT_RETENTION_DAYS = max(1, int(os.getenv("EVENT_AUDIT_RETENTION_DAYS", "30")))
ASSET_TYPES = {"song", "welcome", "thanks", "interaction", "standby", "other"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi"}


@contextmanager
def db():
    """Yield a SQLite connection and always commit/rollback and close it."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, asset_type TEXT NOT NULL,
            path TEXT NOT NULL UNIQUE, tags TEXT NOT NULL DEFAULT '[]',
            duration REAL, enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL, width INTEGER, height INTEGER,
            fps REAL, video_codec TEXT, audio_codec TEXT, size_bytes INTEGER)""")
        columns = {row["name"] for row in c.execute("PRAGMA table_info(assets)")}
        migrations = {"width": "INTEGER", "height": "INTEGER", "fps": "REAL",
                      "video_codec": "TEXT", "audio_codec": "TEXT", "size_bytes": "INTEGER"}
        for name, sql_type in migrations.items():
            if name not in columns:
                c.execute(f"ALTER TABLE assets ADD COLUMN {name} {sql_type}")
        c.execute("""CREATE TABLE IF NOT EXISTS seen_events (
            event_id TEXT PRIMARY KEY, created_at REAL NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS ai_conversation_history (
            platform TEXT NOT NULL, user_key TEXT NOT NULL, role TEXT NOT NULL,
            content TEXT NOT NULL, created_at REAL NOT NULL)""")
        c.execute("""CREATE INDEX IF NOT EXISTS idx_ai_conversation_user
            ON ai_conversation_history(platform,user_key,created_at DESC)""")
        c.execute("""CREATE TABLE IF NOT EXISTS event_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
            platform TEXT NOT NULL, event_type TEXT NOT NULL, user_id TEXT,
            user_name TEXT, event_key TEXT, decision TEXT NOT NULL,
            reason TEXT, asset_id TEXT, payload_json TEXT NOT NULL,
            created_at REAL NOT NULL)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_event_audit_created ON event_audit(created_at DESC)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_event_audit_event_id ON event_audit(event_id)")
        c.execute("""CREATE TABLE IF NOT EXISTS event_cooldowns (
            scope_key TEXT PRIMARY KEY, last_accepted REAL NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS playback_queue (
            id TEXT PRIMARY KEY, priority INTEGER NOT NULL, sequence INTEGER NOT NULL,
            item_json TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS playback_resume (
            id TEXT PRIMARY KEY, stack_order INTEGER NOT NULL, item_json TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS playback_runtime (
            id INTEGER PRIMARY KEY CHECK (id=1), current_item_json TEXT,
            current_cursor REAL NOT NULL DEFAULT 0, sequence INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS event_rules (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
            platform TEXT, event_type TEXT NOT NULL, conditions_json TEXT NOT NULL DEFAULT '{}',
            asset_type TEXT NOT NULL, asset_tags_json TEXT NOT NULL DEFAULT '[]',
            playback_priority INTEGER NOT NULL DEFAULT 2, rule_order INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        defaults = [
            ("builtin:gift", "Default gift thanks", "gift", "thanks", 0, {}),
            ("builtin:membership", "Paid membership thanks", "membership", "thanks", 0,
             {"membership_kind": "paid"}),
            ("builtin:fan-club-join", "Fan club join thanks", "fan_club_join", "thanks", 1,
             {"membership_kind": "fan_club"}),
            ("builtin:super-chat", "Super chat thanks", "super_chat", "thanks", 0, {}),
            ("builtin:song-request", "Song request", "song_request", "song", 1, {}),
            ("builtin:follow", "New follower welcome", "follow", "welcome", 2, {}),
            ("builtin:join", "Ordinary viewer arrival", "join", "welcome", 2, {}),
            ("builtin:chat", "Chat interaction", "chat", "interaction", 2, {}),
            ("builtin:like", "Like interaction", "like", "interaction", 2, {}),
        ]
        for rule_id, name, event_type, asset_type, priority, conditions in defaults:
            now = time.time()
            c.execute(
                """INSERT OR IGNORE INTO event_rules
                   (id,name,enabled,platform,event_type,conditions_json,asset_type,
                    asset_tags_json,playback_priority,rule_order,created_at,updated_at)
                   VALUES (?,?,1,NULL,?,?,?,'[]',?,0,?,?)""",
                (rule_id, name, event_type, json.dumps(conditions), asset_type,
                 priority, now, now),
            )


def media_path(value: str) -> Path:
    """Resolve a media path and reject paths outside the configured media root."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = MEDIA_ROOT / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(MEDIA_ROOT)
    except ValueError:
        raise HTTPException(400, "Media path must be inside AVATARLIVE_MEDIA")
    if not resolved.is_file():
        raise HTTPException(400, "Media file does not exist on the server")
    if resolved.suffix.lower() not in VIDEO_EXTENSIONS:
        raise HTTPException(400, "Unsupported video format")
    return resolved




def parse_byte_range(value: str | None, file_size: int) -> tuple[int, int] | None:
    """Parse one RFC 7233 byte range; return inclusive start/end or None."""
    if not value:
        return None
    if not value.startswith("bytes=") or "," in value or file_size <= 0:
        raise ValueError("Unsupported or invalid byte range")
    spec = value[6:].strip()
    if "-" not in spec:
        raise ValueError("Invalid byte range")
    first, last = spec.split("-", 1)
    try:
        if not first:
            suffix = int(last)
            if suffix <= 0:
                raise ValueError
            start, end = max(0, file_size - suffix), file_size - 1
        else:
            start = int(first)
            end = int(last) if last else file_size - 1
    except ValueError:
        raise ValueError("Invalid byte range") from None
    if start < 0 or start >= file_size or end < start:
        raise ValueError("Byte range is outside the media file")
    return start, min(end, file_size - 1)

class AssetIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    asset_type: Literal["song", "welcome", "thanks", "interaction", "standby", "other"]
    path: str
    tags: list[str] = Field(default_factory=list)


class AssetPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    asset_type: Literal["song", "welcome", "thanks", "interaction", "standby", "other"] | None = None
    tags: list[str] | None = None
    enabled: bool | None = None


class LiveEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    platform: str = "manual"
    event_type: Literal["gift", "membership", "fan_club_join", "super_chat", "song_request", "chat", "follow", "like", "join"]
    user_id: str | None = None
    user_name: str | None = None
    text: str = ""
    song_title: str | None = None
    gift_name: str | None = None
    amount: float | None = None
    gift_count: int | None = Field(default=None, ge=1)
    membership_kind: Literal["paid", "fan_club", "free"] | None = None
    membership_level: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class EventRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    event_type: Literal["gift", "membership", "fan_club_join", "super_chat",
                        "song_request", "chat", "follow", "like", "join"]
    platform: str | None = None
    conditions: dict[str, Any] = Field(default_factory=dict)
    asset_type: Literal["song", "welcome", "thanks", "interaction", "standby", "other"]
    asset_tags: list[str] = Field(default_factory=list)
    playback_priority: int = Field(default=2, ge=0, le=3)
    rule_order: int = 0
    enabled: bool = True


class AIIntentTestIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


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


def ai_conversation_identity(event: LiveEvent) -> tuple[str, str] | None:
    identity = event.user_id or (f"name:{event.user_name.strip().casefold()}" if event.user_name else None)
    if not identity:
        return None
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return event.platform[:80], digest


def load_ai_conversation(c: sqlite3.Connection, identity: tuple[str, str] | None) -> list[dict[str, str]]:
    if identity is None:
        return []
    try:
        ttl = int(os.getenv("AI_CONTEXT_TTL_SECONDS", "1800"))
    except ValueError:
        ttl = 1800
    ttl = max(60, min(86400, ttl))
    rows = c.execute(
        """SELECT role,content FROM ai_conversation_history
           WHERE platform=? AND user_key=? AND created_at>=?
           ORDER BY created_at DESC LIMIT 12""",
        (identity[0], identity[1], time.time() - ttl),
    ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def save_ai_conversation(c: sqlite3.Connection, identity: tuple[str, str] | None,
                         comment: str, decision: dict[str, Any]) -> None:
    if identity is None:
        return
    summary = {
        "intent": decision.get("intent", "ignore"),
        "response_text": decision.get("response_text", ""),
        "selected_asset_id": decision.get("asset_id"),
        "reason": decision.get("reason", ""),
    }
    now = time.time()
    c.executemany(
        """INSERT INTO ai_conversation_history(platform,user_key,role,content,created_at)
           VALUES (?,?,?,?,?)""",
        [
            (identity[0], identity[1], "user", comment[:2000], now),
            (identity[0], identity[1], "assistant",
             json.dumps(summary, ensure_ascii=False), now + 0.000001),
        ],
    )
    c.execute("DELETE FROM ai_conversation_history WHERE created_at < ?", (now - 30 * 86400,))
    c.execute(
        """DELETE FROM ai_conversation_history WHERE platform=? AND user_key=?
           AND rowid NOT IN (SELECT rowid FROM ai_conversation_history
             WHERE platform=? AND user_key=? ORDER BY created_at DESC LIMIT 12)""",
        (identity[0], identity[1], identity[0], identity[1]),
    )


def normalize_song_key(value: str) -> str:
    """Normalize a song title for exact deduplication without fuzzy matching."""
    return " ".join((value or "").split()).casefold()


def write_event_audit(c: sqlite3.Connection, event: LiveEvent, decision: str,
                      reason: str | None = None, asset_id: str | None = None,
                      event_key: str | None = None, now: float | None = None,
                      ai_decision: dict[str, Any] | None = None) -> None:
    audit_payload = event.model_dump()
    if ai_decision is not None:
        audit_payload["_ai_decision"] = ai_decision
    c.execute(
        """INSERT INTO event_audit
           (event_id,platform,event_type,user_id,user_name,event_key,decision,
            reason,asset_id,payload_json,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (event.event_id, event.platform, event.event_type, event.user_id,
         event.user_name, event_key, decision, reason, asset_id,
         json.dumps(audit_payload, ensure_ascii=False),
         time.time() if now is None else now),
    )
    cutoff = (time.time() if now is None else now) - EVENT_AUDIT_RETENTION_DAYS * 86400
    c.execute("DELETE FROM event_audit WHERE created_at < ?", (cutoff,))


def check_song_request_cooldown(c: sqlite3.Connection, event: LiveEvent,
                                song_key: str, now: float) -> str | None:
    """Return a rejection reason or atomically reserve user/song cooldowns."""
    scopes: list[tuple[str, float, str]] = []
    identity = event.user_id or (f"name:{event.user_name.strip().casefold()}" if event.user_name else None)
    if identity and SONG_USER_COOLDOWN > 0:
        scopes.append((f"user:{event.platform}:{identity}", SONG_USER_COOLDOWN,
                       "This user must wait before requesting another song"))
    if SONG_GLOBAL_COOLDOWN > 0:
        scopes.append((f"song:{event.platform}:{song_key}", SONG_GLOBAL_COOLDOWN,
                       "This song was requested too recently"))
    for scope_key, cooldown, reason in scopes:
        row = c.execute("SELECT last_accepted FROM event_cooldowns WHERE scope_key=?",
                        (scope_key,)).fetchone()
        if row and now - float(row["last_accepted"]) < cooldown:
            remaining = max(1, int(cooldown - (now - float(row["last_accepted"]))))
            return f"{reason} ({remaining}s remaining)"
    for scope_key, _, _ in scopes:
        c.execute(
            """INSERT INTO event_cooldowns(scope_key,last_accepted) VALUES(?,?)
               ON CONFLICT(scope_key) DO UPDATE SET last_accepted=excluded.last_accepted""",
            (scope_key, now),
        )
    return None


class Playback:
    def __init__(self) -> None:
        self.queues: dict[int, asyncio.PriorityQueue] = {i: asyncio.PriorityQueue() for i in range(4)}
        self.current: dict[str, Any] | None = None
        self.current_cursor = 0.0
        self.resume_stack: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.status = "idle"
        self.sequence = 0
        self.clients: set[WebSocket] = set()
        self.wakeup = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()
        self.player = ObsMediaPlayer() if OBS_ENABLED else None
        self.p0_player = (
            ObsMediaPlayer(input_name=os.getenv("OBS_P0_MEDIA_INPUT", "P0MemberPlayer"))
            if OBS_ENABLED and OBS_P0_MODE == "overlay" else None
        )
        self.p0_scene = os.getenv("OBS_P0_SCENE", "").strip()
        if self.p0_player and not self.p0_scene:
            raise RuntimeError("OBS_P0_SCENE is required when OBS_P0_MODE=overlay")
        self.p0_task: asyncio.Task | None = None
        self.p0_current: dict[str, Any] | None = None
        self.p0_skip_requested = asyncio.Event()
        self.last_error: str | None = None
        self.last_failed_item: dict[str, Any] | None = None
        self.last_obs_status: dict[str, Any] | None = None
        self.obs_connected: bool | None = None
        self.playback_started_at: float | None = None
        self.obs_start_timeout = max(3.0, float(os.getenv("OBS_START_TIMEOUT", "15")))
        self.obs_stall_timeout = max(5.0, float(os.getenv("OBS_STALL_TIMEOUT", "30")))
        self.paused = False
        self.skip_requested = asyncio.Event()

    async def broadcast(self, event: dict[str, Any]) -> None:
        stale = []
        for ws in self.clients:
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.clients.discard(ws)

    def persist_runtime(self) -> None:
        """Atomically persist pending work, interrupted clips, and the active cursor."""
        with db() as c:
            c.execute("DELETE FROM playback_queue")
            c.execute("DELETE FROM playback_resume")
            for priority, queue in self.queues.items():
                for sequence, item in list(queue._queue):
                    c.execute(
                        "INSERT INTO playback_queue (id,priority,sequence,item_json) VALUES (?,?,?,?)",
                        (item["id"], priority, sequence, json.dumps(item, ensure_ascii=False)),
                    )
            for index, item in enumerate(self.resume_stack):
                c.execute(
                    "INSERT INTO playback_resume (id,stack_order,item_json) VALUES (?,?,?)",
                    (item["id"], index, json.dumps(item, ensure_ascii=False)),
                )
            c.execute(
                """INSERT INTO playback_runtime
                   (id,current_item_json,current_cursor,sequence,updated_at)
                   VALUES (1,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     current_item_json=excluded.current_item_json,
                     current_cursor=excluded.current_cursor,
                     sequence=excluded.sequence, updated_at=excluded.updated_at""",
                (json.dumps(self.current, ensure_ascii=False) if self.current else None,
                 max(0.0, self.current_cursor), self.sequence, time.time()),
            )

    def restore_runtime(self) -> dict[str, int]:
        """Restore durable work after process restart; active clips resume from last checkpoint."""
        restored_queue = restored_resume = 0
        with db() as c:
            rows = c.execute(
                "SELECT priority,sequence,item_json FROM playback_queue ORDER BY priority,sequence"
            ).fetchall()
            resume_rows = c.execute(
                "SELECT item_json FROM playback_resume ORDER BY stack_order"
            ).fetchall()
            runtime = c.execute("SELECT * FROM playback_runtime WHERE id=1").fetchone()
        max_sequence = 0
        for row in rows:
            item = json.loads(row["item_json"])
            if not Path(item.get("path", "")).is_file():
                LOG.warning("Dropping queued media missing during recovery: %s", item.get("path"))
                continue
            sequence = int(row["sequence"])
            max_sequence = max(max_sequence, sequence)
            self.queues[int(row["priority"])].put_nowait((sequence, item))
            restored_queue += 1
        for row in resume_rows:
            item = json.loads(row["item_json"])
            if not Path(item.get("path", "")).is_file():
                LOG.warning("Dropping interrupted media missing during recovery: %s", item.get("path"))
                continue
            self.resume_stack.append(item)
            restored_resume += 1
        if runtime:
            self.sequence = max(max_sequence, int(runtime["sequence"] or 0))
            active_json = runtime["current_item_json"]
            if active_json:
                item = json.loads(active_json)
                if Path(item.get("path", "")).is_file():
                    item["_resume_cursor"] = max(0.0, float(runtime["current_cursor"] or 0))
                    self.resume_stack.append(item)
                    restored_resume += 1
                else:
                    LOG.warning("Dropping active media missing during recovery: %s", item.get("path"))
        else:
            self.sequence = max_sequence
        # The process may have died while OBS was playing or paused. Never restore
        # the paused flag: issue a fresh play request from the durable cursor.
        self.current = None
        self.current_cursor = 0.0
        self.paused = False
        self.persist_runtime()
        LOG.info("Playback recovery restored queue=%s resume=%s", restored_queue, restored_resume)
        return {"queued": restored_queue, "resume": restored_resume}

    def enqueue_committed(self, item: QueueItem, sequence: int) -> None:
        """Mirror an item already committed to playback_queue into the live scheduler."""
        self.sequence = max(self.sequence, sequence)
        self.queues[item.priority].put_nowait((sequence, item.model_dump()))
        self.wakeup.set()

    async def enqueue(self, item: QueueItem) -> None:
        self.sequence += 1
        await self.queues[item.priority].put((self.sequence, item.model_dump()))
        self.persist_runtime()
        self.wakeup.set()
        await self.broadcast({"type": "queue_updated", "item": item.model_dump()})

    async def next_item(self) -> dict[str, Any] | None:
        priorities = range(1, 4) if OBS_P0_MODE == "overlay" else range(4)
        for priority in priorities:
            q = self.queues[priority]
            if not q.empty():
                _, item = await q.get()
                q.task_done()
                return item
        return None

    def queue_snapshot(self) -> list[dict[str, Any]]:
        entries = []
        for priority, q in self.queues.items():
            entries.extend((seq, item) for seq, item in list(q._queue))
        ordered = [item for _, item in sorted(entries, key=lambda pair: (pair[1]["priority"], pair[0]))]
        if self.p0_current and ordered and ordered[0].get("id") == self.p0_current.get("id"):
            ordered = ordered[1:]
        return ordered

    def has_higher_priority(self, priority: int) -> bool:
        priorities = range(1, priority) if OBS_P0_MODE == "overlay" else range(priority)
        return any(not self.queues[p].empty() for p in priorities)

    async def pause(self) -> None:
        if self.current is None or self.status not in {"playing", "starting"}:
            raise HTTPException(409, "There is no active clip to pause")
        if not self.paused:
            if self.player:
                media = await self.player.status()
                self.current_cursor = max(0.0, float(media.get("cursor", 0.0)))
                await self.player.pause()
            self.paused = True
            self.status = "paused"
            self.persist_runtime()
            await self.broadcast({"type": "playback_paused", "item": self.current})

    async def resume(self) -> None:
        if not self.paused:
            raise HTTPException(409, "Playback is not paused")
        if self.player and self.current:
            await self.player.resume()
        self.paused = False
        self.status = "playing" if self.current else "idle"
        self.persist_runtime()
        await self.broadcast({"type": "playback_resumed", "item": self.current})

    async def skip(self) -> None:
        if self.p0_current is not None:
            self.p0_skip_requested.set()
            await self.broadcast({"type": "p0_overlay_skip_requested", "item": self.p0_current})
            return
        if self.current is None:
            raise HTTPException(409, "There is no active clip to skip")
        self.skip_requested.set()
        self.paused = False
        self.persist_runtime()
        await self.broadcast({"type": "playback_skip_requested", "item": self.current})

    async def clear_queue(self) -> int:
        removed = 0
        for q in self.queues.values():
            while not q.empty():
                try:
                    q.get_nowait()
                    q.task_done()
                    removed += 1
                except asyncio.QueueEmpty:
                    break
        self.persist_runtime()
        await self.broadcast({"type": "queue_cleared", "removed": removed})
        return removed

    async def run_p0_overlay(self) -> None:
        """Play P0 clips on a second OBS source without pausing the base decoder."""
        if self.p0_player is None:
            return
        overlay = self.p0_player
        base = self.player
        assert base is not None
        await overlay.set_muted(True)
        await overlay.set_visible(self.p0_scene, False)
        while True:
            queue = self.queues[0]
            if queue.empty():
                await asyncio.sleep(0.2)
                continue
            # Keep the item in the durable queue until playback completes.
            _, item = queue._queue[0]
            self.p0_current = item
            self.p0_skip_requested.clear()
            remove_item = True
            await self.broadcast({"type": "p0_overlay_starting", "item": item})
            base_muted = False
            base_original_muted: bool | None = None
            try:
                await overlay.play(item["path"], looping=False)
                deadline = time.monotonic() + self.obs_start_timeout
                first_frame_ready = False
                while time.monotonic() < deadline:
                    if self.p0_skip_requested.is_set():
                        break
                    media = await overlay.status()
                    state = media["state"].upper()
                    if state.endswith("ERROR"):
                        raise RuntimeError(f"OBS reported P0 media error for {item['path']}")
                    if state.endswith("PLAYING") and media["cursor"] > 0:
                        first_frame_ready = True
                        break
                    if state.endswith("ENDED"):
                        raise RuntimeError("P0 media ended before readiness was confirmed")
                    await asyncio.sleep(0.1)
                if not first_frame_ready and not self.p0_skip_requested.is_set():
                    raise RuntimeError("P0 overlay did not become ready before startup timeout")
                if not self.p0_skip_requested.is_set():
                    base_original_muted = await base.is_muted()
                    await base.set_muted(True)
                    base_muted = True
                    await overlay.set_visible(self.p0_scene, True)
                    await overlay.set_muted(False)
                    await self.broadcast({"type": "p0_overlay_started", "item": item})
                    last_cursor = float(media.get("cursor", 0.0))
                    last_progress_at = time.monotonic()
                    while not self.p0_skip_requested.is_set():
                        media = await overlay.status()
                        state = media["state"].upper()
                        if state.endswith("ERROR"):
                            raise RuntimeError(f"OBS reported P0 media error for {item['path']}")
                        if state.endswith("ENDED") or state.endswith("STOPPED"):
                            break
                        now = time.monotonic()
                        cursor = float(media.get("cursor", 0.0))
                        if cursor > last_cursor + 0.05:
                            last_cursor = cursor
                            last_progress_at = now
                        elif now - last_progress_at > self.obs_stall_timeout:
                            raise RuntimeError(
                                f"P0 overlay media cursor stalled for {self.obs_stall_timeout:.0f}s"
                            )
                        await asyncio.sleep(0.2)
                else:
                    await overlay.stop()
                await self.broadcast({"type": "p0_overlay_finished", "item": item})
            except asyncio.CancelledError:
                remove_item = False
                raise
            except Exception as exc:
                self.last_error = str(exc)
                self.last_failed_item = dict(item)
                LOG.exception("P0 overlay playback failed for %s", item.get("path"))
                await self.broadcast({"type": "p0_overlay_error", "item": item, "error": self.last_error})
            finally:
                try:
                    await overlay.set_visible(self.p0_scene, False)
                    await overlay.set_muted(True)
                    await overlay.stop()
                except Exception:
                    LOG.exception("Failed to reset P0 OBS overlay source")
                if base_muted:
                    try:
                        await base.set_muted(bool(base_original_muted))
                    except Exception:
                        LOG.exception("Failed to restore base OBS audio state after P0 overlay")
                if remove_item and not queue.empty():
                    try:
                        queue.get_nowait()
                        queue.task_done()
                    except asyncio.QueueEmpty:
                        pass
                self.p0_current = None
                self.p0_skip_requested.clear()
                self.persist_runtime()

    async def run(self) -> None:
        while True:
            item = None
            if self.resume_stack and not self.has_higher_priority(self.resume_stack[-1]["priority"]):
                item = self.resume_stack.pop()
            if item is None:
                item = await self.next_item()
            if item is None:
                standby = find_standby()
                if standby:
                    item = asset_to_item(standby, priority=3)
                else:
                    self.status = "idle"
                    self.wakeup.clear()
                    active_priorities = range(1, 4) if OBS_P0_MODE == "overlay" else range(4)
                    if any(not self.queues[p].empty() for p in active_priorities):
                        continue
                    await self.broadcast({"type": "playback_idle"})
                    await self.wakeup.wait()
                    continue

            self.current = item
            self.current_cursor = float(item.get("_resume_cursor", 0.0))
            self.persist_runtime()
            self.status = "starting"
            self.last_error = None
            self.last_obs_status = None
            self.playback_started_at = time.monotonic()
            self.skip_requested.clear()
            await self.broadcast({"type": "playback_started", "item": item,
                                  "engine": "obs" if self.player else "simulation"})

            interrupted = skipped = False
            cursor = 0.0
            last_progress_broadcast = time.monotonic()
            try:
                if self.player is None:
                    duration = float(item.get("duration") or 30.0)
                    elapsed = float(item.get("_resume_cursor", 0.0))
                    last_checkpoint = time.monotonic()
                    self.status = "playing"
                    while elapsed < duration:
                        if self.skip_requested.is_set():
                            skipped = True
                            break
                        if self.paused:
                            await asyncio.sleep(0.2)
                            continue
                        if item["priority"] > 0 and self.has_higher_priority(item["priority"]):
                            interrupted, cursor = True, elapsed
                            break
                        await asyncio.sleep(0.2)
                        elapsed += 0.2
                        self.current_cursor = elapsed
                        now = time.monotonic()
                        if now - last_progress_broadcast >= 1.0:
                            await self.broadcast({"type": "playback_progress", "item_id": item["id"],
                                                  "position": self.current_cursor, "status": self.status,
                                                  "paused": self.paused})
                            last_progress_broadcast = now
                        if now - last_checkpoint >= 2.0:
                            self.persist_runtime()
                            last_checkpoint = time.monotonic()
                    cursor = elapsed
                    self.current_cursor = cursor
                else:
                    await self.player.play(
                        item["path"],
                        looping=item["asset_type"] == "standby",
                        cursor=float(item.get("_resume_cursor", 0.0)),
                    )
                    self.status = "playing"
                    last_cursor = -1.0
                    last_progress_at = time.monotonic()
                    observed_playing = False
                    last_checkpoint = time.monotonic()
                    while True:
                        if self.skip_requested.is_set():
                            await self.player.stop()
                            skipped = True
                            break
                        if self.paused:
                            await asyncio.sleep(0.2)
                            continue
                        media = await self.player.status()
                        self.obs_connected = True
                        self.last_obs_status = media
                        self.current_cursor = max(0.0, float(media.get("cursor", 0.0)))
                        state = media["state"].upper()
                        now = time.monotonic()
                        if now - last_progress_broadcast >= 1.0:
                            await self.broadcast({"type": "playback_progress", "item_id": item["id"],
                                                  "position": self.current_cursor, "status": self.status,
                                                  "paused": self.paused})
                            last_progress_broadcast = now
                        if state.endswith("PLAYING"):
                            observed_playing = True
                        if media["cursor"] > last_cursor + 0.05:
                            last_cursor = media["cursor"]
                            last_progress_at = now
                        if item["priority"] > 0 and self.has_higher_priority(item["priority"]):
                            cursor = media["cursor"]
                            await self.player.pause()
                            interrupted = True
                            break
                        if state.endswith("ERROR"):
                            raise RuntimeError(f"OBS reported media error for {item['path']}")
                        if state.endswith("UNKNOWN"):
                            if self.playback_started_at and now - self.playback_started_at > self.obs_start_timeout:
                                raise RuntimeError(
                                    "OBS media state remained UNKNOWN after startup timeout; "
                                    "verify OBS connection and the configured Media Source"
                                )
                        elif state.endswith("OPENING") or state.endswith("BUFFERING"):
                            if self.playback_started_at and now - self.playback_started_at > self.obs_start_timeout:
                                raise RuntimeError(
                                    f"OBS media did not start within {self.obs_start_timeout:.0f}s "
                                    f"(state={media['state']})"
                                )
                        elif state.endswith("ENDED"):
                            if item["asset_type"] == "standby":
                                raise RuntimeError("OBS standby media ended although looping is enabled")
                            break
                        elif state.endswith("STOPPED"):
                            if not observed_playing and self.playback_started_at and now - self.playback_started_at < self.obs_start_timeout:
                                await asyncio.sleep(0.3)
                                continue
                            if item["asset_type"] == "standby":
                                raise RuntimeError("OBS standby media stopped unexpectedly")
                            if media.get("duration", 0) and media["cursor"] < media["duration"] - 1.0:
                                raise RuntimeError(
                                    f"OBS stopped before the clip finished "
                                    f"({media['cursor']:.1f}/{media['duration']:.1f}s)"
                                )
                            break
                        elif state.endswith("PAUSED"):
                            if not self.paused:
                                raise RuntimeError("OBS media became paused outside AvatarLive controls")
                        elif observed_playing and not self.paused and now - last_progress_at > self.obs_stall_timeout:
                            raise RuntimeError(
                                f"OBS media cursor stalled for {self.obs_stall_timeout:.0f}s"
                            )
                        if now - last_checkpoint >= 2.0:
                            self.persist_runtime()
                            last_checkpoint = now
                        await asyncio.sleep(0.3)
            except Exception as exc:
                if self.player:
                    self.obs_connected = False
                self.last_error = str(exc)
                self.last_failed_item = dict(item)
                LOG.exception("Playback failed for %s", item.get("path"))
                if self.player:
                    try:
                        await self.player.stop()
                    except Exception:
                        LOG.exception("Failed to stop OBS media source after playback error")
                await self.broadcast({"type": "playback_error", "item": item, "error": self.last_error})

            if interrupted:
                item["_resume_cursor"] = cursor
                self.resume_stack.append(item)
            elif self.last_error is None and not skipped:
                self.history.insert(0, item)
                self.history = self.history[:50]

            self.current = None
            self.current_cursor = 0.0
            self.playback_started_at = None
            self.paused = False
            self.status = "idle"
            self.skip_requested.clear()
            event_type = "playback_interrupted" if interrupted else (
                "playback_skipped" if skipped else ("playback_error" if self.last_error else "playback_finished"))
            self.persist_runtime()
            await self.broadcast({"type": event_type, "item": item,
                                  "resume_cursor": cursor if interrupted else None,
                                  "error": self.last_error})
            if interrupted or skipped:
                continue


def asset_to_item(row: sqlite3.Row, priority: int = 1, source_event: str | None = None) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "asset_id": row["id"], "title": row["title"],
            "asset_type": row["asset_type"], "path": row["path"], "duration": row["duration"],
            "priority": priority, "source_event": source_event, "created_at": time.time()}


def find_standby() -> sqlite3.Row | None:
    with db() as c:
        return c.execute("SELECT * FROM assets WHERE enabled=1 AND asset_type='standby' ORDER BY RANDOM() LIMIT 1").fetchone()


def list_assets(asset_type: str | None = None, include_disabled: bool = False) -> list[sqlite3.Row]:
    with db() as c:
        clauses = [] if include_disabled else ["enabled=1"]
        params: list[Any] = []
        if asset_type:
            clauses.append("asset_type=?")
            params.append(asset_type)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return c.execute(f"SELECT * FROM assets{where} ORDER BY asset_type,title", params).fetchall()


def validate_rule_conditions(conditions: dict[str, Any]) -> None:
    unknown = set(conditions) - RULE_CONDITION_KEYS
    if unknown:
        raise HTTPException(400, f"Unsupported rule condition(s): {', '.join(sorted(unknown))}")
    for key in ("min_amount", "max_amount"):
        if key in conditions:
            try:
                value = float(conditions[key])
            except (TypeError, ValueError):
                raise HTTPException(400, f"{key} must be numeric")
            if value < 0:
                raise HTTPException(400, f"{key} must be non-negative")
    if "min_gift_count" in conditions:
        value = conditions["min_gift_count"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise HTTPException(400, "min_gift_count must be a positive integer")
    if "min_amount" in conditions and "max_amount" in conditions:
        if float(conditions["min_amount"]) > float(conditions["max_amount"]):
            raise HTTPException(400, "min_amount cannot exceed max_amount")
    for key in ("gift_name", "membership_kind", "membership_level", "text_contains"):
        if key in conditions and not isinstance(conditions[key], str):
            raise HTTPException(400, f"{key} must be a string")


def rule_matches_event(rule: dict[str, Any], event: LiveEvent) -> bool:
    if rule["event_type"] != event.event_type:
        return False
    if rule["platform"] and rule["platform"].casefold() != event.platform.casefold():
        return False
    conditions = json.loads(rule["conditions_json"])
    for key in ("gift_name", "membership_kind", "membership_level"):
        expected = conditions.get(key)
        actual = getattr(event, key)
        if expected is not None and (actual or "").casefold() != expected.casefold():
            return False
    if "min_amount" in conditions and (event.amount is None or event.amount < float(conditions["min_amount"])):
        return False
    if "max_amount" in conditions and (event.amount is None or event.amount > float(conditions["max_amount"])):
        return False
    if "min_gift_count" in conditions and (event.gift_count is None or event.gift_count < int(conditions["min_gift_count"])):
        return False
    if "text_contains" in conditions and conditions["text_contains"].casefold() not in event.text.casefold():
        return False
    return True


def resolve_event_rule(event: LiveEvent) -> dict[str, Any] | None:
    with db() as c:
        rows = c.execute(
            "SELECT * FROM event_rules WHERE enabled=1 AND event_type=? ORDER BY rule_order DESC,created_at DESC",
            (event.event_type,),
        ).fetchall()
    rules = [dict(row) for row in rows if rule_matches_event(dict(row), event)]
    if not rules:
        return None
    rules.sort(
        key=lambda rule: (
            int(rule["rule_order"]),
            len(json.loads(rule["conditions_json"])),
            bool(rule["platform"]),
            len(json.loads(rule["asset_tags_json"])),
        ),
        reverse=True,
    )
    return rules[0]


def match_asset(event: LiveEvent, rule: dict[str, Any] | None = None) -> sqlite3.Row | None:
    rule = rule or resolve_event_rule(event)
    if rule is None:
        return None
    candidates = list_assets(rule["asset_type"])
    required_tags = {tag.casefold() for tag in json.loads(rule["asset_tags_json"])}
    if required_tags:
        candidates = [
            asset for asset in candidates
            if required_tags.issubset({tag.casefold() for tag in json.loads(asset["tags"])})
        ]
    if event.event_type == "song_request":
        needle = (event.song_title or event.text).strip().casefold()
        for asset in candidates:
            tags = [tag.casefold() for tag in json.loads(asset["tags"])]
            if asset["title"].casefold() == needle or needle in tags:
                return asset
        for asset in candidates:
            if needle and needle in asset["title"].casefold():
                return asset
        return None
    if event.event_type == "gift" and event.gift_name:
        gift_key = event.gift_name.strip().casefold()
        for asset in candidates:
            tags = [tag.casefold() for tag in json.loads(asset["tags"])]
            if gift_key in tags or gift_key == asset["title"].casefold():
                return asset
    return candidates[0] if candidates else None


def serialize_event_rule(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["conditions"] = json.loads(item.pop("conditions_json"))
    item["asset_tags"] = json.loads(item.pop("asset_tags_json"))
    item["enabled"] = bool(item["enabled"])
    return item


playback = Playback()
douyin_connector: DouyinLiveConnector | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    playback.restore_runtime()
    if playback.player:
        try:
            layout = await playback.player.configure_canvas_layout()
            LOG.info("Configured OBS playback source to canvas: %s", layout)
        except Exception:
            LOG.exception("Could not automatically fit OBS playback source to canvas")
    if playback.p0_player:
        try:
            layout = await playback.p0_player.configure_canvas_layout(scene_name=playback.p0_scene)
            LOG.info("Configured OBS P0 source to canvas: %s", layout)
        except Exception:
            LOG.exception("Could not automatically fit OBS P0 source to canvas")
    playback.task = asyncio.create_task(playback.run())
    global douyin_connector
    douyin_connector = DouyinLiveConnector(
        endpoint=os.getenv('DOUYINLIVE_WS_URL', '').strip(),
        live_id=os.getenv('DOUYINLIVE_ROOM_ID', '').strip(),
        api_key=os.getenv('DOUYINLIVE_API_KEY', '').strip(),
        on_message=handle_douyinlive_message,
        on_status=handle_douyinlive_status,
    )
    if douyin_connector.enabled:
        douyin_connector.task = asyncio.create_task(douyin_connector.run())
    if playback.p0_player:
        playback.p0_task = asyncio.create_task(playback.run_p0_overlay())
    yield
    tasks = [task for task in (playback.task, playback.p0_task, douyin_connector.task if douyin_connector else None) if task]
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
    playback.persist_runtime()
    if douyin_connector:
        await douyin_connector.close()
    if playback.p0_player:
        await playback.p0_player.close()
    if playback.player:
        await playback.player.close()


app = FastAPI(title="AvatarLive API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv(
    "CORS_ORIGINS", "http://localhost:8999,http://127.0.0.1:8999,http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"status": "ok", "video_generation": False, "media_root": str(MEDIA_ROOT),
            "playback_engine": "obs" if playback.player else "simulation",
            "obs_enabled": bool(playback.player), "ai_intent": ai_intent_status()}


def asset_is_in_playback(asset_id: str) -> bool:
    """Protect assets referenced by active, queued, or interrupted playback work."""
    candidates = [playback.current, playback.p0_current, *playback.queue_snapshot(), *playback.resume_stack]
    if any(item and item.get("asset_id") == asset_id for item in candidates):
        return True
    with db() as c:
        rows = c.execute("SELECT item_json FROM playback_queue UNION ALL SELECT item_json FROM playback_resume").fetchall()
        runtime = c.execute("SELECT current_item_json FROM playback_runtime WHERE id=1").fetchone()
    for row in rows:
        try:
            if json.loads(row["item_json"]).get("asset_id") == asset_id:
                return True
        except (TypeError, json.JSONDecodeError):
            continue
    if runtime and runtime["current_item_json"]:
        try:
            return json.loads(runtime["current_item_json"]).get("asset_id") == asset_id
        except (TypeError, json.JSONDecodeError):
            return False
    return False


@app.get("/api/assets")
def assets(asset_type: str | None = None, include_disabled: bool = False):
    return [dict(r) | {"tags": json.loads(r["tags"])}
            for r in list_assets(asset_type, include_disabled=include_disabled)]




@app.get("/api/assets/{asset_id}/stream")
def stream_asset(asset_id: str, request: Request):
    """Stream an indexed local video with single-range HTTP support for HTML5 video."""
    with db() as c:
        row = c.execute("SELECT path FROM assets WHERE id=?", (asset_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Asset not found")
    path = media_path(row["path"])
    file_size = path.stat().st_size
    if file_size <= 0:
        raise HTTPException(416, "Media file is empty", headers={"Content-Range": "bytes */0"})
    range_header = request.headers.get("range")
    try:
        byte_range = parse_byte_range(range_header, file_size)
    except ValueError as exc:
        raise HTTPException(416, str(exc), headers={"Content-Range": f"bytes */{file_size}"})
    start, end = byte_range if byte_range is not None else (0, file_size - 1)
    length = end - start + 1

    def chunks():
        with path.open("rb") as media:
            media.seek(start)
            remaining = length
            while remaining:
                chunk = media.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"inline; filename*=UTF-8''{urlquote(path.name)}",
    }
    status_code = 200
    if byte_range is not None:
        status_code = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return StreamingResponse(chunks(), status_code=status_code, media_type=media_type, headers=headers)


@app.post("/api/assets", status_code=201)
def add_asset(data: AssetIn):
    path = media_path(data.path)
    try:
        metadata = probe_media(path)
    except MediaProbeError as exc:
        raise HTTPException(422, f"Media validation failed: {exc}")
    try:
        validate_asset_type(data.asset_type, metadata)
    except MediaProbeError as exc:
        raise HTTPException(422, str(exc))
    asset_id = str(uuid.uuid4())
    try:
        with db() as c:
            c.execute("""INSERT INTO assets
                (id,title,asset_type,path,tags,duration,enabled,created_at,
                 width,height,fps,video_codec,audio_codec,size_bytes)
                VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?)""",
                (asset_id, data.title, data.asset_type, str(path),
                 json.dumps(data.tags, ensure_ascii=False), metadata["duration"], time.time(),
                 metadata["width"], metadata["height"], metadata["fps"],
                 metadata["video_codec"], metadata["audio_codec"], metadata["size_bytes"]))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This media path is already registered")
    return {"id": asset_id, **data.model_dump(), "path": str(path), "enabled": True, **metadata}


@app.patch("/api/assets/{asset_id}")
def update_asset(asset_id: str, patch: AssetPatch):
    changes = patch.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "At least one asset field must be provided")
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "Asset fields cannot be null")
    if "title" in changes:
        changes["title"] = changes["title"].strip()
        if not changes["title"]:
            raise HTTPException(422, "Asset title cannot be empty")
    if "tags" in changes:
        changes["tags"] = json.dumps(list(dict.fromkeys(
            tag.strip() for tag in changes["tags"] if tag.strip()
        )), ensure_ascii=False)
    with db() as c:
        row = c.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Asset not found")
    if asset_is_in_playback(asset_id):
        raise HTTPException(409, "Asset is currently playing, queued, or awaiting resume")
    metadata = None
    if "asset_type" in changes and changes["asset_type"] != row["asset_type"]:
        try:
            metadata = probe_media(row["path"])
            validate_asset_type(changes["asset_type"], metadata)
        except MediaProbeError as exc:
            raise HTTPException(422, f"Media validation failed: {exc}")
    assignments = [f"{key}=?" for key in changes]
    values = list(changes.values())
    if metadata:
        for key in ("duration", "width", "height", "fps", "video_codec", "audio_codec", "size_bytes"):
            assignments.append(f"{key}=?")
            values.append(metadata[key])
    values.append(asset_id)
    try:
        with db() as c:
            c.execute(f"UPDATE assets SET {', '.join(assignments)} WHERE id=?", values)
            updated = c.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Asset update conflicts with an existing record")
    return dict(updated) | {"tags": json.loads(updated["tags"])}


@app.delete("/api/assets/{asset_id}")
def delete_asset(asset_id: str):
    with db() as c:
        exists = c.execute("SELECT 1 FROM assets WHERE id=?", (asset_id,)).fetchone()
    if not exists:
        raise HTTPException(404, "Asset not found")
    if asset_is_in_playback(asset_id):
        raise HTTPException(409, "Asset is currently playing, queued, or awaiting resume")
    with db() as c:
        c.execute("DELETE FROM assets WHERE id=?", (asset_id,))
    return {"deleted": True, "id": asset_id, "file_deleted": False}


@app.post("/api/assets/scan")
def scan_assets():
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    added, scanned, skipped = 0, 0, []
    for path in MEDIA_ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        resolved = path.resolve()
        try:
            resolved.relative_to(MEDIA_ROOT)
        except ValueError:
            continue
        scanned += 1
        try:
            metadata = probe_media(resolved)
        except MediaProbeError as exc:
            skipped.append({"path": str(resolved.relative_to(MEDIA_ROOT)), "reason": str(exc)})
            continue
        parts = path.relative_to(MEDIA_ROOT).parts
        folder = parts[0].lower() if len(parts) > 1 else "other"
        asset_type = folder if folder in ASSET_TYPES else "other"
        try:
            validate_asset_type(asset_type, metadata)
        except MediaProbeError as exc:
            skipped.append({"path": str(resolved.relative_to(MEDIA_ROOT)), "reason": str(exc)})
            continue
        with db() as c:
            exists = c.execute("SELECT 1 FROM assets WHERE path=?", (str(resolved),)).fetchone()
            c.execute("""INSERT INTO assets
                (id,title,asset_type,path,tags,duration,enabled,created_at,
                 width,height,fps,video_codec,audio_codec,size_bytes)
                VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET
                    duration=excluded.duration, width=excluded.width, height=excluded.height,
                    fps=excluded.fps, video_codec=excluded.video_codec,
                    audio_codec=excluded.audio_codec, size_bytes=excluded.size_bytes""",
                (str(uuid.uuid5(uuid.NAMESPACE_URL, str(resolved))), resolved.stem, asset_type,
                 str(resolved), "[]", metadata["duration"], time.time(),
                 metadata["width"], metadata["height"], metadata["fps"],
                 metadata["video_codec"], metadata["audio_codec"], metadata["size_bytes"]))
            if not exists:
                added += 1
    return {"scanned": scanned, "indexed": added, "skipped": skipped,
            "media_root": str(MEDIA_ROOT)}


@app.post("/api/events")
async def ingest_event(event: LiveEvent):
    now = time.time()
    ai_decision: dict[str, Any] | None = None
    ai_error: str | None = None
    ai_identity = ai_conversation_identity(event)
    ai_history: list[dict[str, str]] = []
    if event.event_type == "chat" and ai_intent_enabled():
        with db() as c:
            already_seen = c.execute(
                "SELECT 1 FROM seen_events WHERE event_id=?", (event.event_id,)
            ).fetchone()
            if not already_seen:
                ai_history = load_ai_conversation(c, ai_identity)
        try:
            if already_seen:
                ai_decision = None
            else:
                candidates = [
                    {"id": row["id"], "title": row["title"], "asset_type": row["asset_type"],
                     "tags": json.loads(row["tags"])}
                    for row in list_assets() if row["asset_type"] != "standby"
                ]
                ai_decision = await classify_comment(event.text, candidates, ai_history)
        except Exception as exc:
            ai_error = str(exc)[:500]
            LOG.warning("AI intent classification failed: %s", ai_error)

    event_key = normalize_song_key(event.song_title or event.text) if event.event_type == "song_request" else None
    queued_item: QueueItem | None = None
    queued_sequence: int | None = None
    result: dict[str, Any]
    decision_done = False

    # Event identity, cooldown reservation, durable queue insertion, and audit
    # decision share one transaction.
    with db() as c:
        try:
            c.execute("INSERT INTO seen_events VALUES (?,?)", (event.event_id, now))
        except sqlite3.IntegrityError:
            write_event_audit(c, event, "duplicate", "event_id has already been processed", now=now)
            result = {"accepted": False, "duplicate": True}
            decision_done = True
        else:
            if event.event_type == "song_request" and not event_key:
                write_event_audit(c, event, "rejected", "Song title is empty", now=now)
                result = {"accepted": False, "matched": False, "reason": "Song title is empty"}
                decision_done = True
            elif event.event_type == "chat" and ai_intent_enabled() and ai_error:
                # Permit a platform retry after a transient provider failure.
                c.execute("DELETE FROM seen_events WHERE event_id=?", (event.event_id,))
                write_event_audit(c, event, "ai_error", ai_error, now=now)
                result = {"accepted": False, "matched": False, "ai_error": True,
                          "reason": "AI intent service failed"}
                decision_done = True
            else:
                if event.event_type == "chat" and ai_intent_enabled() and ai_decision is not None:
                    save_ai_conversation(c, ai_identity, event.text, ai_decision)
                rule = resolve_event_rule(event)
                if event.event_type == "chat" and ai_intent_enabled():
                    selected_id = (ai_decision or {}).get("asset_id")
                    asset = c.execute(
                        "SELECT * FROM assets WHERE id=? AND enabled=1 AND asset_type!='standby'",
                        (selected_id,),
                    ).fetchone() if selected_id else None
                else:
                    asset = match_asset(event, rule)

                if asset is None:
                    reason_text = (
                        "AI did not select a valid pre-produced asset"
                        if event.event_type == "chat" and ai_intent_enabled()
                        else "No matching pre-produced asset"
                    )
                    write_event_audit(
                        c, event, "unmatched", reason_text,
                        event_key=event_key, now=now, ai_decision=ai_decision,
                    )
                    result = {"accepted": True, "matched": False,
                              "message": reason_text, "ai_decision": ai_decision}
                    decision_done = True

                if not decision_done:
                    effective_event_key = event_key
                    reason = None
                    ai_song_request = (
                        event.event_type == "chat" and ai_decision is not None
                        and ai_decision.get("intent") == "song_request"
                        and asset["asset_type"] == "song"
                    )
                    if event.event_type == "song_request":
                        reason = check_song_request_cooldown(c, event, event_key, now)
                    elif ai_song_request:
                        effective_event_key = normalize_song_key(asset["title"])
                        reason = check_song_request_cooldown(c, event, effective_event_key, now)

                    if reason:
                        write_event_audit(
                            c, event, "rate_limited", reason, asset["id"],
                            effective_event_key, now, ai_decision=ai_decision,
                        )
                        result = {"accepted": False, "matched": True,
                                  "rate_limited": True, "reason": reason,
                                  "ai_decision": ai_decision}
                        decision_done = True
                    else:
                        priority = (
                            1 if ai_song_request
                            else int(rule["playback_priority"]) if rule
                            else EVENT_PRIORITIES[event.event_type]
                        )
                        queued_item = QueueItem(**asset_to_item(asset, priority, event.event_id))
                        runtime = c.execute(
                            "SELECT sequence FROM playback_runtime WHERE id=1"
                        ).fetchone()
                        persisted_sequence = int(runtime["sequence"] or 0) if runtime else 0
                        queued_sequence = max(playback.sequence, persisted_sequence) + 1
                        c.execute(
                            """INSERT INTO playback_queue (id,priority,sequence,item_json)
                               VALUES (?,?,?,?)""",
                            (queued_item.id, queued_item.priority, queued_sequence,
                             json.dumps(queued_item.model_dump(), ensure_ascii=False)),
                        )
                        c.execute(
                            """INSERT INTO playback_runtime
                               (id,current_item_json,current_cursor,sequence,updated_at)
                               VALUES (1,NULL,0,?,?)
                               ON CONFLICT(id) DO UPDATE SET
                                 sequence=excluded.sequence, updated_at=excluded.updated_at""",
                            (queued_sequence, now),
                        )
                        write_event_audit(
                            c, event, "queued", asset_id=asset["id"],
                            event_key=effective_event_key, now=now, ai_decision=ai_decision,
                        )
                        c.execute(
                            "DELETE FROM event_cooldowns WHERE last_accepted < ?",
                            (now - 86400,),
                        )
                        result = {"accepted": True, "matched": True,
                                  "queued": queued_item.model_dump(),
                                  "ai_decision": ai_decision}

    if queued_item is not None and queued_sequence is not None:
        playback.enqueue_committed(queued_item, queued_sequence)
        await playback.broadcast({"type": "queue_updated", "item": queued_item.model_dump(),
                                  "ai_decision": ai_decision})
    elif result.get("message") == "No matching pre-produced asset" or (
        result.get("matched") is False and result.get("ai_decision") is not None
    ):
        await playback.broadcast({"type": "event_unmatched", "event": event.model_dump(),
                                  "ai_decision": ai_decision})
    elif ai_decision is not None:
        await playback.broadcast({"type": "ai_intent_decision", "event": event.model_dump(),
                                  "ai_decision": ai_decision})
    return result


@app.get("/api/ai/status")
def ai_status():
    return ai_intent_status()


@app.post("/api/ai/test")
async def ai_test(data: AIIntentTestIn):
    if not ai_intent_enabled():
        raise HTTPException(409, "AI intent is disabled; set AI_INTENT_ENABLED=true")
    candidates = [
        {"id": row["id"], "title": row["title"], "asset_type": row["asset_type"],
         "tags": json.loads(row["tags"])}
        for row in list_assets() if row["asset_type"] != "standby"
    ]
    try:
        return await classify_comment(data.text, candidates)
    except Exception as exc:
        raise HTTPException(502, f"AI intent test failed: {str(exc)[:400]}")


async def handle_douyinlive_status(status: dict[str, Any]) -> None:
    await playback.broadcast({'type': 'platform_status', 'platform': 'douyin', **status})

async def handle_douyinlive_message(payload: dict[str, Any]) -> None:
    try:
        normalized = get_adapter('douyin').normalize(payload)
        if normalized is None:
            return
        event = LiveEvent.model_validate(normalized)
        await ingest_event(event)
        await playback.broadcast({'type': 'platform_event', 'platform': 'douyin',
                                  'event_type': event.event_type, 'user_name': event.user_name,
                                  'text': event.text, 'gift_name': event.gift_name})
    except Exception:
        LOG.exception('Could not normalize/process DouyinLive message')

@app.get('/api/platforms/douyin/status')
def douyin_platform_status():
    if douyin_connector is None:
        return {'platform': 'douyin', 'enabled': False, 'configured': False,
                'connected': False, 'status': 'not_configured'}
    return douyin_connector.status()

@app.post("/api/platform-events/{platform}")
async def ingest_platform_event(platform: str, payload: dict[str, Any]):
    """Normalize a platform payload through its adapter, then use the common event pipeline."""
    try:
        adapter = get_adapter(platform)
    except AdapterNotFound:
        raise HTTPException(404, f"No adapter registered for platform: {platform}")
    try:
        normalized = adapter.normalize(payload)
        event = LiveEvent.model_validate(normalized)
    except Exception as exc:
        raise HTTPException(422, f"Platform event normalization failed: {exc}")
    return await ingest_event(event)


@app.get("/api/event-rules")
def list_event_rules():
    with db() as c:
        rows = c.execute("SELECT * FROM event_rules ORDER BY rule_order DESC,name").fetchall()
    return [serialize_event_rule(row) for row in rows]


@app.post("/api/event-rules", status_code=201)
def create_event_rule(rule: EventRuleIn):
    validate_rule_conditions(rule.conditions)
    rule_id = str(uuid.uuid4())
    now = time.time()
    with db() as c:
        c.execute(
            """INSERT INTO event_rules
               (id,name,enabled,platform,event_type,conditions_json,asset_type,
                asset_tags_json,playback_priority,rule_order,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rule_id, rule.name, int(rule.enabled), rule.platform, rule.event_type,
             json.dumps(rule.conditions, ensure_ascii=False), rule.asset_type,
             json.dumps(rule.asset_tags, ensure_ascii=False), rule.playback_priority,
             rule.rule_order, now, now),
        )
        row = c.execute("SELECT * FROM event_rules WHERE id=?", (rule_id,)).fetchone()
    return serialize_event_rule(row)


@app.put("/api/event-rules/{rule_id}")
def update_event_rule(rule_id: str, rule: EventRuleIn):
    validate_rule_conditions(rule.conditions)
    with db() as c:
        exists = c.execute("SELECT 1 FROM event_rules WHERE id=?", (rule_id,)).fetchone()
        if not exists:
            raise HTTPException(404, "Event rule not found")
        c.execute(
            """UPDATE event_rules SET name=?,enabled=?,platform=?,event_type=?,
               conditions_json=?,asset_type=?,asset_tags_json=?,playback_priority=?,
               rule_order=?,updated_at=? WHERE id=?""",
            (rule.name, int(rule.enabled), rule.platform, rule.event_type,
             json.dumps(rule.conditions, ensure_ascii=False), rule.asset_type,
             json.dumps(rule.asset_tags, ensure_ascii=False), rule.playback_priority,
             rule.rule_order, time.time(), rule_id),
        )
        row = c.execute("SELECT * FROM event_rules WHERE id=?", (rule_id,)).fetchone()
    return serialize_event_rule(row)


@app.delete("/api/event-rules/{rule_id}")
def delete_event_rule(rule_id: str):
    if rule_id.startswith("builtin:"):
        raise HTTPException(409, "Built-in rules cannot be deleted; disable them instead")
    with db() as c:
        result = c.execute("DELETE FROM event_rules WHERE id=?", (rule_id,))
        if result.rowcount == 0:
            raise HTTPException(404, "Event rule not found")
    return {"deleted": True, "id": rule_id}


@app.get("/api/events")
def event_audit(limit: int = 100, decision: str | None = None):
    if not 1 <= limit <= 200:
        raise HTTPException(400, "limit must be between 1 and 200")
    with db() as c:
        if decision:
            rows = c.execute("SELECT * FROM event_audit WHERE decision=? ORDER BY id DESC LIMIT ?", (decision, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM event_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{
        "id": row["id"], "event_id": row["event_id"], "platform": row["platform"],
        "event_type": row["event_type"], "user_id": row["user_id"], "user_name": row["user_name"],
        "event_key": row["event_key"], "decision": row["decision"], "reason": row["reason"],
        "asset_id": row["asset_id"], "created_at": row["created_at"], "payload": json.loads(row["payload_json"]),
    } for row in rows]


@app.get("/api/playback")
def playback_status():
    return {"status": playback.status, "paused": playback.paused, "current": playback.current,
            "current_cursor": playback.current_cursor,
            "queue": playback.queue_snapshot(), "history": playback.history,
            "engine": "obs" if playback.player else "scheduler-simulation",
            "obs_connected": playback.obs_connected,
            "obs_status": playback.last_obs_status,
            "last_error": playback.last_error, "can_retry": playback.last_failed_item is not None,
            "p0_mode": OBS_P0_MODE, "p0_current": playback.p0_current}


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


@app.post("/api/playback/pause")
async def pause_playback():
    await playback.pause()
    return playback_status()


@app.post("/api/playback/resume")
async def resume_playback():
    await playback.resume()
    return playback_status()


@app.post("/api/playback/skip")
async def skip_playback():
    await playback.skip()
    return {"accepted": True, "message": "Skip requested"}


@app.delete("/api/playback/queue")
async def clear_queue():
    return {"removed": await playback.clear_queue()}


@app.post("/api/playback/retry")
async def retry_failed_playback():
    item = playback.last_failed_item
    if item is None:
        raise HTTPException(409, "There is no failed clip to retry")
    if not Path(item["path"]).is_file():
        raise HTTPException(410, "The failed media file no longer exists")
    retry_item = QueueItem(**{**item, "id": str(uuid.uuid4()), "created_at": time.time()})
    playback.last_failed_item = None
    await playback.enqueue(retry_item)
    return {"accepted": True, "queued": retry_item.model_dump()}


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
