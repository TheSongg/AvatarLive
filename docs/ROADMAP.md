# Roadmap

## Milestone 0 — Repository foundation

- [x] Public repository and project constraints documented.
- [x] FastAPI service scaffold and SQLite asset catalog.
- [x] Normalized event ingestion endpoint and development event payload.
- [x] Basic title/tag matching and priority queue scheduler.
- [x] WebSocket status/event feed and Docker Compose deployment.
- [x] Add an OBS WebSocket v5 Media Source player for pre-produced files.
- [x] Add container-to-OBS media path mapping and OBS deployment configuration.
- [x] Add initial priority interruption, cursor capture, resume, and standby looping logic.
- [ ] Validate playback and resume behavior against a real OBS instance.
- [ ] Add automated tests and expand the web control panel.

## Milestone 1 — Single-machine playable MVP

- [x] OBS WebSocket integration for Media Source playback.
- [x] Priority preemption and OBS cursor-based resume prototype.
- [x] Standby looping.
- [ ] Verify actual OBS playback on the target host and add integration tests.
- [ ] Add robust queue controls: pause, skip, clear, retry, and manual enqueue.
- [ ] Add ffprobe-based media validation and duration extraction.
- [ ] Expand dashboard with live controls and detailed player telemetry.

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

OBS media playback is implemented behind `OBS_ENABLED`, but remains disabled by default until a real OBS instance, Media Source, WebSocket password, and shared media path are configured. When disabled, the scheduler simulates clip timing. When enabled, verify the actual output and seek/resume behavior on the target OBS host before production use.
