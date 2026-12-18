# Playback controls API

All endpoints operate on the single active playback worker and one configured OBS Media Source. All video assets must already exist under `AVATARLIVE_MEDIA`.

## Read state

```http
GET /api/playback
```

The response includes `status`, `paused`, `current`, `queue`, `history`, `engine`, `last_error`, and `can_retry`.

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
