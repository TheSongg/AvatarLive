# Platform adapters and local event replay

## Adapter contract

Implement `PlatformAdapter` in `backend/app/adapters.py` for each supported
platform. Its `normalize(payload)` method returns the canonical event fields
accepted by `LiveEvent` in `backend/app/main.py`. Register the adapter with
`register_adapter()`. Platform-specific transport, authentication, reconnects,
rate limits, and platform-policy checks belong in the adapter, not in the
playback scheduler or rule engine.

Supported normalized event types include `gift`, `membership`,
`fan_club_join`, `super_chat`, `song_request`, `chat`, `follow`,
`like`, and `join`. Adapters must never infer paid membership from ordinary
viewer arrival. Use `membership_kind=paid` only when the source explicitly
identifies a paid membership.

## Local simulator

The built-in `simulator` adapter is for development only. It accepts a
canonical-shaped event and routes it through the same validation, idempotency,
rule matching, audit, cooldown, and playback queue pipeline.

- `POST /api/platform-events/simulator`
- `POST /api/events` remains available for already-normalized events.

Examples:

```bash
python scripts/send_demo_event.py --type song_request --song "晴天"
python scripts/send_demo_event.py --type gift --text "Rocket" --amount 100
python scripts/send_demo_event.py --type membership --membership-kind paid --membership-level Gold
python scripts/send_demo_event.py --type fan_club_join --membership-kind fan_club
```

No real Douyin or YouTube connection is made by this adapter.

## Local-only deployment

Docker Compose publishes the backend and dashboard to host loopback only:

- Dashboard: `http://127.0.0.1:5173`
- API: `http://127.0.0.1:8000`
- API docs: `http://127.0.0.1:8000/docs`

Containers communicate over their private Compose network. Do not change the
published host address to `0.0.0.0` unless remote access is intentionally
required. This binding is not a substitute for API authentication if a reverse
proxy or tunnel is later introduced.
