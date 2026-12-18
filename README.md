# AvatarLive

[简体中文](README.zh-CN.md) | **English**

**AI-powered digital human live streaming automation**

AvatarLive is an event-driven live-stream automation platform built around **pre-produced digital-human videos**. It connects live-platform events to a searchable media library, applies configurable interaction rules, schedules video playback, and sends the output to OBS for streaming.

> **Current-version constraint:** Every on-air video is created before the stream. AvatarLive only indexes, selects, queues, interrupts, resumes, and plays existing media files. It does not generate video in real time and does not require a video-generation model or GPU.

## Product goals

- Receive live chat, song requests, gifts, memberships, follows, and other platform events through adapters.
- Normalize platform-specific payloads into a common event model.
- Match requests and interaction rules to pre-produced video assets.
- Schedule playback with priorities, queue policies, interruption, and resume behavior.
- Manage a standby playlist when no higher-priority content is available.
- Control OBS and expose playback/stream status to a web dashboard.
- Add platform adapters without coupling business logic to a specific platform.

## Playback priority

| Priority | Content | Behavior |
|---|---|---|
| P0 | Membership / gift acknowledgements and configured urgent events | Interrupt lower-priority playback |
| P1 | Song requests and queued audience content | FIFO within priority |
| P2 | Welcome, follow, chat-reaction, and other interaction clips | Run when higher-priority work is clear |
| P3 | Standby videos | Loop while no higher-priority item is ready |

P0 is the highest priority. Interrupted items retain their OBS cursor and are resumed after higher-priority items complete. A skipped item is not resumed. Queue clearing removes waiting items without stopping the current clip.

## Architecture

```text
Live platforms
   │
   ▼
Platform adapters ──► normalized event bus
                            │
                            ▼
                   intent / rule engine
                            │
                            ▼
Media library ─────► asset matcher
                            │
                            ▼
                   playback scheduler
                            │
                            ▼
                 OBS Media Source player
                            │
                            ▼
                       OBS output
                            │
                            ▼
                    live platforms

FastAPI control API ── WebSocket ── Vue dashboard
```

## Current implementation

- FastAPI backend, SQLite media catalog, normalized event ingestion, persistent event audit, idempotency, and WebSocket updates.
- Platform adapter protocol, local simulator, and a Douyin event connector consuming the separate `jwwsjlm/douyinLive` service over the internal Docker network.
- Song request protection: per-user cooldown and global same-song cooldown, configurable through environment variables.
- FFprobe-backed media validation and metadata indexing (duration, resolution, frame rate, codecs, file size), plus title/tag matching.
- Priority scheduler with P0 preemption, cursor-based resume, and standby looping.
- SQLite-backed playback queue and restart recovery for pending, interrupted, and active clips.
- OBS WebSocket v5 playback through configured Media Sources, with automatic canvas-aware scaling and centering for the base and optional P0 overlay sources while preserving aspect ratio.
- Dashboard controls: pause, resume, skip current clip, clear waiting queue, retry the last failed clip.
- Dashboard event audit history with decision filters for queued, unmatched, rate-limited, rejected, and duplicate events; records are loaded from SQLite and survive page reloads.
- Dashboard asset management: edit titles, categories, and tags; enable/disable assets; remove catalog records without deleting the underlying video file. Assets referenced by playback work are protected.
- Dashboard language switch for Simplified Chinese and English; the selection is stored in browser local storage.
- Media path validation: registered media must resolve inside `AVATARLIVE_MEDIA`.
- Docker Compose deployment and CI checks.

**Not yet production-ready:** Real OBS playback and seek/resume behavior still need validation on the target machine. The DouyinLive connector is wired into the event pipeline, but end-to-end operation with a real room still needs validation. A YouTube connector, multi-room orchestration, and full-frame decode validation are not yet implemented.

## Quick start

Requirements: Docker Engine and Docker Compose.

1. Clone the repository.
2. Put pre-produced video files into `media/song`, `media/welcome`, `media/thanks`, `media/interaction`, and `media/standby`.
3. Start the services:

   ```bash
   docker compose up --build -d
   ```

4. Open the dashboard at `http://127.0.0.1:8999`.
5. Index files:

   ```bash
   curl -X POST http://127.0.0.1:8000/api/assets/scan
   ```

6. Check the API at `http://127.0.0.1:8000/docs`.

**Local-only binding:** Docker publishes both services on host loopback (`127.0.0.1`) only. Other computers on the LAN cannot connect to these published ports. Do not change the host IP to `0.0.0.0` unless remote access is intentionally required.

Send development events through the local simulator adapter:

```bash
python scripts/send_demo_event.py --type song_request --song "晴天"
python scripts/send_demo_event.py --type gift --text "Rocket" --amount 100 --gift-count 1
python scripts/send_demo_event.py --type membership --membership-kind paid --membership-level "Gold"
python scripts/send_demo_event.py --type fan_club_join --membership-kind fan_club
```

The simulator uses `/api/platform-events/simulator` and exercises normalization and
the common rule/queue pipeline without connecting to a live platform.

### Enable OBS playback

OBS playback is disabled by default. Configure an OBS WebSocket v5 server and a Media Source named `AvatarLivePlayer` (or set `OBS_MEDIA_INPUT`). Set `OBS_ENABLED=true`, configure the password, and set `OBS_MEDIA_ROOT` to the absolute path where OBS can access the same media files. On startup, AvatarLive reads the OBS base canvas dimensions and automatically scales and centers the source. `OBS_VIDEO_FIT_MODE=fit` (default) shows the full frame without distortion; `fill` covers the canvas but may crop edges. Set `OBS_SCENE` to target a specific scene, or leave it empty to use the current program scene. Follow [docs/OBS_SETUP.md](docs/OBS_SETUP.md) before enabling it.

### AI chat intent recognition

An optional OpenAI Chat Completions-compatible LLM can classify `chat` comments into song requests, greetings, thanks, questions, compliments, emotions, and general interactions, then select one candidate pre-produced asset using its title, type, and tags. A selection is queued only when its asset ID belongs to the enabled candidate catalog and confidence meets the threshold. Low-confidence/no-match decisions and provider failures fail closed; no random clip is played. Song-request intent uses P1 and the existing song cooldown. Generated `response_text` is audit metadata only; it is not converted to speech or video.

Configure in `.env`:

```dotenv
AI_INTENT_ENABLED=true
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=your_api_key
OPENAI_MODEL=your-model-name
AI_CONFIDENCE_THRESHOLD=0.72
AI_REQUEST_TIMEOUT=12
AI_MAX_CANDIDATES=80
AI_CONTEXT_TTL_SECONDS=1800
```

`OPENAI_BASE_URL` is the provider API root (usually ending in `/v1`); AvatarLive appends `/chat/completions`. The API key stays in the backend container and is never returned to the browser. Check configuration with `GET /api/ai/status`; test a comment with `POST /api/ai/test` and `{"text":"Hello, play a song"}`. AI is disabled by default; existing deterministic event rules continue to work when disabled.

### Event processing

Event decisions are recorded in SQLite and can be inspected through `GET /api/events?limit=100` (optionally filter with `decision=queued`, `rate_limited`, `unmatched`, or `duplicate`). Configurable event rules are managed through `/api/event-rules`; rules map event types, gift/member conditions, asset tags, and playback priority. Ordinary `join`, paid `membership`, and `fan_club_join` are separate event types. Song requests use a 60-second per-user cooldown and a 30-second global same-song cooldown by default. Configure `SONG_USER_COOLDOWN_SECONDS`, `SONG_GLOBAL_COOLDOWN_SECONDS`, and `EVENT_AUDIT_RETENTION_DAYS` in `.env`; set a cooldown to `0` to disable it. See [docs/EVENT_PROCESSING.md](docs/EVENT_PROCESSING.md) for behavior and response semantics.

### Playback controls

The dashboard exposes the current playback controls. The HTTP API is documented in [docs/PLAYBACK_CONTROLS.md](docs/PLAYBACK_CONTROLS.md). See [docs/MEDIA_LIBRARY.md](docs/MEDIA_LIBRARY.md) for media organization and [docs/ROADMAP.md](docs/ROADMAP.md) for the development plan.

## Safety and operational notes

- Only use media you own or are licensed to broadcast.
- Follow each platform's current API, automation, and livestream rules.
- Protect platform cookies, tokens, and OBS credentials; keep secrets out of Git.
- Do not assume that every platform exposes every event type or guarantees delivery.
- Use event IDs and idempotency keys where available to reduce duplicate playback.
- Do not expose the OBS WebSocket port to the public internet.

## License

MIT. See [LICENSE](LICENSE).


## Browser video preview

The dashboard includes a muted HTML5 video preview of the currently scheduled pre-produced asset. The browser reads the indexed file through `GET /api/assets/{asset_id}/stream`, which supports single byte ranges (`206 Partial Content`) for efficient loading and seeking. WebSocket is used for playback commands, lifecycle events, and one-second progress updates; video bytes are not relayed through WebSocket. OBS independently reads the same host-accessible media file and remains the official broadcast output.


## DouyinLive event source

Docker Compose starts [jwwsjlm/douyinLive](https://github.com/jwwsjlm/douyinLive) automatically as the `douyinlive` service using the pinned `ghcr.io/jwwsjlm/douyinlive:v2.3.1` image. AvatarLive connects to `ws://douyinlive:1088/ws/{live_id}` over the private Compose network; the DouyinLive port is not published on the host. Set `DOUYINLIVE_ROOM_ID` in `.env`. `DOUYINLIVE_API_KEY` is optional; when set, Compose passes the same key to both services. `docker compose up -d` starts all three services, and the DouyinLive health check gates backend startup. The backend reconnects automatically and normalizes supported chat, gift, like, ordinary room-arrival, and explicit fan-club messages into the existing event pipeline. Ordinary member-arrival messages are never inferred to be paid membership; ambiguous social messages are ignored rather than guessed. The dashboard displays connection status and received events. To upgrade the upstream service, deliberately change `DOUYINLIVE_IMAGE` in `.env` and recreate the stack.
