# Playback controls API

All endpoints operate on the single active playback worker and one configured OBS Media Source. All video assets must already exist under `AVATARLIVE_MEDIA`.

## Read state

```http
GET /api/playback
```

The response includes `status`, `paused`, `current`, `current_cursor`, `queue`, `history`, `engine`, `obs_connected`, `obs_status`, `last_error`, and `can_retry`.

## Controls

| Method | Endpoint | Behavior |
|---|---|---|
| POST | `/api/playback/pause` | Pause the active clip |
| POST | `/api/playback/resume` | Resume a paused clip |
| POST | `/api/playback/skip` | Stop the active clip and move to the next queued item |
| DELETE | `/api/playback/queue` | Remove all queued items; does not stop the active clip |
| POST | `/api/playback/retry` | Requeue the most recently failed clip |
| POST | `/api/playback/queue/{asset_id}?priority=1` | Enqueue an enabled asset (priority 0 is highest, 3 is lowest) |

Invalid state transitions return HTTP 409. A missing asset returns 404. A retry whose media file has been removed returns 410.

## Priority interruption and resume

P0 items (gifts, memberships, Super Chats) preempt lower-priority playback. The player captures the current OBS media cursor, pauses the interrupted clip, plays the higher-priority item, and then resumes the interrupted clip from the captured cursor. P1 and P2 items do not interrupt another item of equal or higher priority. FIFO ordering is preserved within each priority.

A skip is different from an interruption: skipped clips are not added to history and are not automatically resumed. Clearing the queue only removes waiting items; it does not stop the current clip or discard an interrupted clip waiting on the resume stack.

## Media path security

The asset registration endpoint accepts absolute paths or paths relative to `AVATARLIVE_MEDIA`, but the resolved file must remain inside that directory. Paths that escape the media root (including through symlinks) are rejected. This prevents the playback API from being used to make OBS open arbitrary server files.

## Example

```bash
# Inspect the current state
curl http://localhost:8000/api/playback

# Pause and resume the active clip
curl -X POST http://localhost:8000/api/playback/pause
curl -X POST http://localhost:8000/api/playback/resume

# Skip the active clip, then clear queued items
curl -X POST http://localhost:8000/api/playback/skip
curl -X DELETE http://localhost:8000/api/playback/queue

# Retry the last failed clip
curl -X POST http://localhost:8000/api/playback/retry
```

## Operational caveats

- The API controls one OBS Media Source; it is not a multi-room or multi-source mixer.
- Resume accuracy depends on OBS decoder seek behavior and the media container/keyframes.
- In simulation mode, controls affect scheduler timing only and do not output video.
- Validate all controls with a real OBS instance before production streaming.


## OBS connection recovery and watchdogs

- OBS requests are retried once after discarding a failed WebSocket client and reconnecting.
- `OBS_START_TIMEOUT` controls how long OBS may remain in UNKNOWN/OPENING/BUFFERING before a clip is marked failed (default 15 seconds).
- `OBS_STALL_TIMEOUT` controls the maximum time without media-cursor progress after playback has begun (default 30 seconds).
- The playback status response exposes `obs_connected` and the most recently observed `obs_status` for diagnosis.
- A standby asset is expected to loop continuously. An OBS ENDED/STOPPED state for standby is treated as a playback failure rather than silently leaving the stream without standby video.
- Reconnection is best-effort: an OBS server outage longer than the request retry window still fails the current clip, records it as the most recent failure, and allows the scheduler to continue.


## Durable queue and restart recovery

The scheduler persists pending queue entries, interrupted clips, the active item, and its latest playback cursor in SQLite. The active cursor is checkpointed approximately every two seconds while a clip is playing. On startup, pending entries retain priority/FIFO order; interrupted and previously active clips are restored as resumable work.

A process restart intentionally clears the paused flag and starts the recovered clip again from the last durable cursor. This avoids assuming OBS retained its previous decoder state. Missing media files are dropped during recovery and written to the backend log. Cursor recovery is best-effort and remains subject to OBS seek/keyframe behavior.

The persistence tables are created automatically and do not require manual database migration:
- `playback_queue`: pending queue entries and their sequence numbers.
- `playback_resume`: interrupted clips in stack order.
- `playback_runtime`: active item, latest cursor checkpoint, and sequence counter.
