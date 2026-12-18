# OBS media output setup

AvatarLive plays **existing local video files** through one OBS Media Source. It does not render or generate video.

## 1. Configure OBS

1. Install a current OBS Studio release.
2. Open **Tools → WebSocket Server Settings**.
3. Enable the WebSocket server (OBS WebSocket v5), set port `4455`, and set a strong password.
4. In the scene used for the livestream, add a **Media Source**.
5. Name the source exactly as configured by `OBS_MEDIA_INPUT` (default: `AvatarLivePlayer`).
6. Configure the source once with any valid local video. AvatarLive replaces its file path when a queue item starts.
7. Make sure the source is visible in the scene and is layered where the digital-human video should appear.

Do not expose the OBS WebSocket port publicly. Restrict it to localhost or a private network and use a password.

## 2. Configure the media path

The backend container mounts the project media directory at `/media`. OBS must also be able to read the same files.

- If OBS runs in the **same container/network namespace** and sees the same mount, keep `OBS_MEDIA_ROOT=/media`.
- If OBS runs directly on the **Linux host**, set `OBS_MEDIA_ROOT` to the absolute host path of the repository's `media` directory. For example, `/opt/AvatarLive/media`.
- If OBS runs in another container, mount the same host media directory into that container at the same path and use that path.

The backend verifies that the selected file exists inside its own media mount, then maps its relative path to `OBS_MEDIA_ROOT` for OBS.

## 3. Set environment variables

Copy `.env.example` to `.env` and set:

```dotenv
OBS_ENABLED=true
OBS_HOST=host.docker.internal
OBS_PORT=4455
OBS_PASSWORD=replace-with-your-password
OBS_MEDIA_INPUT=AvatarLivePlayer
OBS_MEDIA_ROOT=/absolute/host/path/to/AvatarLive/media
```

On Linux Docker Compose, `host.docker.internal` is mapped to the host gateway by the Compose file. If OBS is on another machine, use its private IP address and ensure firewall rules allow the connection.

Rebuild and restart:

```bash
docker compose up --build -d
docker compose logs -f avatarlive
```

The API reports `engine: "obs"` when OBS mode is enabled. If `OBS_ENABLED=false`, the scheduler remains in simulation mode and no video is sent to OBS.

## 4. Test playback

Put a short test clip in `media/song/`, scan the library, and enqueue it:

```bash
curl -X POST http://localhost:8000/api/assets/scan
curl http://localhost:8000/api/assets
```

Use the returned asset ID:

```bash
curl -X POST http://localhost:8000/api/playback/queue/ASSET_ID
curl http://localhost:8000/api/playback
```

A successful playback should be visible in OBS and the API should report the current item. Check backend logs and `last_error` in `GET /api/playback` if the source does not play.

## 5. Current behavior and limitations

- P0 gift/membership/super-chat clips can interrupt lower-priority content.
- P1/P2 clips are queued according to their priority and insertion order.
- Interrupted content is resumed from the last cursor reported by OBS, after higher-priority queued items finish.
- Standby media is configured to loop until a higher-priority event arrives.
- Resume position accuracy depends on the media format, OBS decoder, and keyframe/seek behavior.
- This version controls one OBS Media Source. It does not yet implement seamless crossfades, multi-scene routing, independent audio buses, or multi-room playback.
- Actual playback must be verified on the target OBS host before using the system for a production livestream.
