# Roadmap

## Milestone 0 — Repository foundation

- [x] Public repository and project constraints documented.
- [x] FastAPI service scaffold and SQLite asset catalog.
- [x] Normalized event ingestion endpoint and development event payload.
- [x] Basic title/tag matching and priority queue scheduler.
- [x] WebSocket status/event feed and Docker Compose deployment.
- [x] OBS WebSocket v5 Media Source player for pre-produced files.
- [x] Container-to-OBS media path mapping and OBS deployment configuration.
- [x] Priority interruption, cursor capture, resume, and standby looping.
- [x] Manual playback controls: pause, resume, skip, clear queue, and retry failed clip.
- [x] Restrict registered media paths to AVATARLIVE_MEDIA to prevent arbitrary file playback.
- [x] OBS WebSocket reconnect retry, playback startup timeout, and stalled-cursor watchdog.
- [x] Persist pending queue, interrupted clips, active item, and playback cursor in SQLite for restart recovery.
- [x] Dashboard controls for playback operations.
- [x] Dashboard asset management: edit title/category/tags, enable/disable, and remove catalog records safely.
- [ ] Validate playback and resume behavior against a real OBS instance.
- [ ] Add automated backend and OBS integration tests.
- [x] Bind Docker-published API and dashboard ports to host loopback (127.0.0.1) by default.

## Milestone 1 — Single-machine playable MVP

- [x] OBS WebSocket integration for Media Source playback.
- [x] Priority preemption and OBS cursor-based resume prototype.
- [x] Standby looping.
- [x] Pause/resume/skip/clear/retry API and dashboard controls.
- [ ] Verify actual OBS playback on the target host and add integration tests.
- [x] Add ffprobe-based media validation and metadata extraction (duration, resolution, FPS, codecs, size).
- [ ] Add optional full-frame decode validation for corrupt/truncated media.
- [ ] Expand dashboard with detailed player telemetry and per-item controls.

## Milestone 2 — Live platform integrations

- [x] Platform adapter interface, adapter registry, normalized event schema, and local simulator adapter.
- [ ] Platform-specific payload mapping and official live connectors.
- [ ] Douyin connector after protocol/authentication and platform policy review.
- [ ] YouTube Live connector using supported official APIs.
- [x] Event ID deduplication, persistent event audit log, and song-request rate limits.
- [x] Configurable event rules for gift value/name, membership kind/level, asset tags, and playback priority.
- [ ] Platform-specific gift valuation and membership-tier normalization in official adapters.
- [ ] Platform reconnect handling and adapter-level rate limits.
- [ ] Per-platform feature capability map (chat, gift, membership, follow, etc.).

## Milestone 3 — AI-assisted interaction

- [ ] Intent classification for natural-language song requests.
- [ ] Configurable moderation and blocked-term policies.
- [ ] Template-based or LLM-assisted chat response suggestions.
- [ ] Human approval mode and fallback behavior.
- [ ] Do not generate or render video in real time.

## Milestone 4 — Multi-room operations

- [ ] Multiple stream profiles and independent queues.
- [ ] Role-based access, secrets management, metrics, and audit logs.
- [ ] PostgreSQL and durable job/event processing where needed.
- [ ] Monitoring, backups, and deployment hardening.

## Current limitations

OBS playback remains disabled by default until a real OBS instance, Media Source, WebSocket password, and shared media path are configured. When disabled, the scheduler simulates clip timing. The new controls are implemented in the API and dashboard, but actual playback, pause, seek, and resume accuracy must be verified on the target OBS host before production use. This release still uses a single OBS Media Source and does not implement crossfades, multi-scene routing, or multiple concurrent rooms.
