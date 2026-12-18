# Roadmap

## Milestone 0 — Repository foundation

- [x] Public repository and project constraints documented.
- [x] FastAPI service scaffold and SQLite asset catalog.
- [x] Normalized event ingestion endpoint and development event payload.
- [x] Basic title/tag matching and priority queue scheduler.
- [x] WebSocket status/event feed and Docker Compose deployment.
- [ ] Replace scheduler simulation with an actual media output driver.
- [ ] Add automated tests and a web control panel.

## Milestone 1 — Single-machine playable MVP

- FFmpeg/ffprobe media validation and playback.
- OBS WebSocket integration for media-source control and stream status.
- Queue controls: pause, skip, clear, retry, and manual enqueue.
- Correct interrupt/resume semantics with seek-position persistence.
- Standby playlist looping and transition handling.
- Vue dashboard for assets, queue, event feed, and playback controls.

## Milestone 2 — Live platform integrations

- Platform adapter interface and normalized event schema.
- Douyin connector after protocol/authentication and platform policy review.
- YouTube Live connector using supported official APIs.
- Reconnect handling, event deduplication, rate limits, and event audit log.
- Per-platform feature capability map (chat, gift, membership, follow, etc.).

## Milestone 3 — AI-assisted interaction

- Intent classification for natural-language song requests.
- Configurable moderation and blocked-term policies.
- Template-based or LLM-assisted chat response suggestions.
- Human approval mode and fallback behavior.
- Do not generate or render video in real time.

## Milestone 4 — Multi-room operations

- Multiple stream profiles and independent queues.
- Role-based access, secrets management, metrics, and audit logs.
- PostgreSQL and durable job/event processing where needed.
- Monitoring, backups, and deployment hardening.

## Current limitations

The initial scheduler is a **control-flow prototype**, not yet a production media player. It simulates clip duration so event ingestion and queue policy can be exercised without OBS or FFmpeg. Do not treat its playback status as proof that video is being sent to OBS. Actual media output is the next implementation milestone.
