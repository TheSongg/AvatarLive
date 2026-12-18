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

`GET /api/events` accepts `limit` from 1 to 200 and an optional exact `decision` filter. The dashboard's Event audit history panel reads this endpoint and can filter `queued`, `unmatched`, `rate_limited`, `rejected`, and `duplicate` decisions. The audit panel is separate from the transient WebSocket event feed.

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

## Configurable event rules

Rules are stored in SQLite and can be managed without changing the playback scheduler:

- `GET /api/event-rules` lists built-in and custom rules.
- `POST /api/event-rules` creates a rule.
- `PUT /api/event-rules/{rule_id}` replaces a rule.
- `DELETE /api/event-rules/{rule_id}` deletes custom rules. Built-in rules can be disabled but not deleted.

A rule can constrain platform, event type, gift name, membership kind/level, amount range,
gift count, and text; it selects an asset type and required asset tags and assigns playback
priority (0 is highest, 3 is lowest). Higher `rule_order` wins; ties prefer the more
specific rule. Conditions support `gift_name`, `membership_kind`, `membership_level`,
`min_amount`, `max_amount`, `min_gift_count`, and `text_contains`.

Example high-value gift rule:

```json
{
  "name": "High value rocket",
  "event_type": "gift",
  "platform": "douyin",
  "conditions": {"gift_name": "rocket", "min_amount": 100},
  "asset_type": "thanks",
  "asset_tags": ["rocket"],
  "playback_priority": 0,
  "rule_order": 10,
  "enabled": true
}
```

Built-in rules keep ordinary `join`, paid `membership`, and `fan_club_join` as
separate event types. A normal viewer arrival only selects a welcome asset; it never
implicitly becomes a paid membership event. The built-in paid-membership rule requires
`membership_kind=paid`; the fan-club rule requires `membership_kind=fan_club`.
Platform adapters must explicitly normalize these event types and supply membership
metadata. The engine does not infer paid membership from a generic join event.

## AI intent classification

When `AI_INTENT_ENABLED=true`, normalized `chat` events are sent to the configured OpenAI-compatible Chat Completions endpoint. The prompt treats audience comments as untrusted input and supplies only a bounded list of enabled, non-standby media candidates. The model must return a JSON decision with an intent, confidence, and candidate `asset_id`. AvatarLive validates the intent enum, candidate ID, media type, and confidence threshold before queueing. The model cannot create assets or issue arbitrary playback commands.

If the model returns no valid asset or confidence is below `AI_CONFIDENCE_THRESHOLD`, the event is audited as unmatched. If the provider times out or errors, the event is audited as `ai_error` and is not played. `response_text` and keywords are stored in the event audit payload for operator review; they are not spoken. The AI test endpoint does not enqueue media. Configuration is environment-based; restart the backend after changing `.env`. Keep `OPENAI_API_KEY` private.

### Per-viewer conversation context

AI chat classification can use short-term conversation context for the same viewer, so follow-ups such as “the previous song” can be interpreted against recent comments. Context is isolated by platform and a SHA-256 hash of the viewer ID (or normalized display name when no ID is supplied); raw viewer identifiers are not stored in this context table. The last 12 message records (up to six user/assistant turns) are retained per viewer. Events without a stable viewer identity are classified without history. Duplicate events and provider failures do not extend the conversation. Context is local SQLite data and is retained until the database is deleted; there is currently no dashboard control to clear an individual viewer's context. Context expires after 30 minutes of inactivity by default (`AI_CONTEXT_TTL_SECONDS`, minimum 60 seconds, maximum 24 hours); stored history is purged after 30 days.

## Current boundary

All matched events enqueue existing, pre-produced media. Event processing does not invoke text-to-video, image-to-video, avatar-generation, or other real-time video models. Platform authentication, reconnect logic, and official platform adapters remain separate roadmap work.