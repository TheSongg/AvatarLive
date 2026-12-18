# AvatarLive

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

## Playback priority (initial proposal)

| Priority | Content | Behavior |
|---|---|---|
| P0 | Membership / gift acknowledgements and configured urgent events | Interrupt current item according to policy |
| P1 | Song requests and queued audience content | FIFO or configured ordering |
| P2 | Welcome, follow, chat-reaction, and other interaction clips | Run when policy permits |
| P3 | Standby videos | Loop only when no higher-priority item is ready |

Exact priority, deduplication, cooldown, and interruption rules will be configurable. A completed interrupt clip should resume the interrupted item when a valid resume point exists; otherwise it should restart according to the selected policy.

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
                 local media player
                            │
                            ▼
                       OBS output
                            │
                            ▼
                    live platforms

FastAPI control API ── WebSocket ── Vue dashboard
```

## Planned stack

- Backend: Python 3.12+, FastAPI, Pydantic, asyncio
- Frontend: Vue 3 + TypeScript
- Persistence: SQLite for the MVP; PostgreSQL can be added for multi-instance deployments
- Playback: FFmpeg/ffprobe with a player abstraction
- Streaming integration: OBS WebSocket (optional; OBS remains the recommended scene and stream controller)
- Deployment: Docker Compose

## Repository status

This repository is the initial project scaffold. The first implementation milestone is a locally runnable MVP with:

1. Media asset registration and metadata.
2. A normalized event API and a development event simulator.
3. Song/interaction matching against registered local assets.
4. Priority queues and standby scheduling.
5. Playback state/events and a player abstraction.
6. OBS integration boundary, configuration, and deployment documentation.

Platform adapters are added behind a common interface. Platform-specific access, authentication, and compliance requirements must be validated before enabling a live connector.

## Quick start

The runnable backend and deployment instructions will be added in the initial implementation commits. See [docs/ROADMAP.md](docs/ROADMAP.md) for milestones and [docs/MEDIA_LIBRARY.md](docs/MEDIA_LIBRARY.md) for the media contract.

## Safety and operational notes

- Only use media you own or are licensed to broadcast.
- Follow each platform's current API, automation, and livestream rules.
- Protect platform cookies, tokens, and OBS credentials; keep secrets out of Git.
- Do not assume that every platform exposes every event type or guarantees delivery.
- Use event IDs and idempotency keys where available to reduce duplicate playback.

## License

MIT. See [LICENSE](LICENSE).
