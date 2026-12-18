# Event processing

## Normalized ingestion

`POST /api/events` accepts the shared `LiveEvent` schema regardless of source platform. Platform adapters should translate source-specific payloads into this schema; this endpoint does not connect to Douyin or YouTube by itself.

## Idempotency and audit

- `event_id` is unique in `seen_events`. A repeated ID is rejected without queueing another clip.
- Every processed request decision is written to SQLite `event_audit`: `queued`, `unmatched`, `rate_limited`, `rejected`, or `duplicate`.
- For matched events, event-ID deduplication, cooldown reservation, durable queue insertion, sequence advancement, and the `queued` audit record commit in one SQLite transaction. If any part fails, the whole transaction rolls back so a retry is not incorrectly discarded.
- The audit record includes normalized event fields, original payload, matched asset ID when available, decision reason, and timestamp.
- Audit history is retained for the configured number of days (default 30).

Inspect recent events:

```bash
curl "http://localhost:8000/api/events?limit=100"
curl "http://localhost:8000/api/events?decision=rate_limited&limit=50"
```

`GET /api/events` accepts `limit` from 1 to 200 and an optional exact `decision` filter.

## Song request throttling

Only matched song requests reserve cooldowns:

- Per-user cooldown: 60 seconds by default, across different song titles.
- Global same-song cooldown: 30 seconds by default, across users on the same platform; Douyin and YouTube cooldowns are independent.
- Song keys are normalized by trimming, collapsing whitespace, and case-folding. This is exact normalized matching for throttling; it does not replace asset matching.

Configure in `.env`:

```dotenv
SONG_USER_COOLDOWN_SECONDS=60
SONG_GLOBAL_COOLDOWN_SECONDS=30
EVENT_AUDIT_RETENTION_DAYS=30
```

Set either cooldown to `0` to disable that limit. A rate-limited request returns HTTP 200 with `accepted=false`, `rate_limited=true`, and a reason; it is audited and does not enter the playback queue.

## Current boundary

All matched events enqueue existing, pre-produced media. Event processing does not invoke text-to-video, image-to-video, avatar-generation, or other real-time video models. Platform authentication, reconnect logic, and official platform adapters remain separate roadmap work.