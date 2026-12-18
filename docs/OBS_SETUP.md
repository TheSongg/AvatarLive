# OBS media output setup

AvatarLive plays **existing local video files** through OBS Media Sources. It does not render or generate video. The default P0 behavior uses pause/resume; optional dual-source overlay mode keeps the base decoder running while a P0 clip is displayed above it.

## 1. Configure OBS

1. Install a current OBS Studio release.
2. Open **Tools → WebSocket Server Settings**.
3. Enable the WebSocket server (OBS WebSocket v5), set port `4455`, and set a strong password.
4. In the scene used for the livestream, add a **Media Source**.
5. Name the source exactly as configured by `OBS_MEDIA_INPUT` (default: `AvatarLivePlayer`).
6. Configure the source once with any valid local video. AvatarLive replaces its file path when a queue item starts.
7. Make sure the source is visible in the scene and is layered where the digital-human video should appear.
8. Give the source a valid sample video so OBS can report its native width and height; AvatarLive reads these dimensions when applying the layout.

At backend startup, AvatarLive reads the OBS base canvas size and the media source's native dimensions, then centers and scales the source automatically. The default `OBS_VIDEO_FIT_MODE=fit` shows the entire video without stretching; a portrait video may therefore leave side bars on a landscape canvas. Set `OBS_VIDEO_FIT_MODE=fill` to cover the whole canvas, which crops the overhanging edges. The current program scene is used unless `OBS_SCENE` is set. In P0 overlay mode, the P0 source is fitted to `OBS_P0_SCENE` as well.

### OBS scene preview in the dashboard

The Dashboard's **Live monitor / 直播监看** page displays the actual OBS program scene composition. AvatarLive requests a JPEG screenshot through OBS WebSocket v5 (`GetSourceScreenshot`) once per second while the monitor page is open. This captures the scene composition (base video, visible P0 overlay, and other visible scene layers), rather than replaying the media file in the browser.

Set `OBS_PREVIEW_SCENE` only when you want to capture a specific scene; leave it empty to capture OBS's current program scene. The preview endpoint is served by the local AvatarLive API at `/api/obs/preview.jpg`. This is a sampled still-image preview, not a zero-latency video stream; OBS continues to render and encode the actual live stream independently.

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
OBS_SCENE=
OBS_VIDEO_FIT_MODE=fit
OBS_MEDIA_ROOT=/absolute/host/path/to/AvatarLive/media
```

On Linux Docker Compose, `host.docker.internal` is mapped to the host gateway by the Compose file. If OBS is on another machine, use its private IP address and ensure firewall rules allow the connection.

Rebuild and restart:

```bash
docker compose up --build -d
docker compose logs -f avatarlive
```

The API reports `engine: "obs"` when OBS mode is enabled. If `OBS_ENABLED=false`, the scheduler remains in simulation mode and no video is sent to OBS.

If you change the OBS canvas resolution or replace the sample media with a different aspect ratio after startup, restart the backend to recalculate the transform. Ensure the source is present in the selected scene.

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

## 5. Optional dual-source P0 overlay

To keep the currently playing base clip decoding while a P0 gift/member clip is shown, configure a second Media Source in the same livestream scene:

1. Keep the base source named by `OBS_MEDIA_INPUT` (default `AvatarLivePlayer`).
2. Add a second Media Source named exactly `P0MemberPlayer` (or `OBS_P0_MEDIA_INPUT`).
3. Put the P0 source **above** the base source in the scene's source order.
4. Set the P0 source initially hidden. Disable **Close file when inactive** so OBS does not repeatedly tear down its decoder.
5. Ensure both sources can read the same media directory and OBS WebSocket can control scene items and input mute.
6. Set:

```dotenv
OBS_ENABLED=true
OBS_P0_MODE=overlay
OBS_P0_SCENE=YourLiveSceneName
OBS_P0_MEDIA_INPUT=P0MemberPlayer
```

Priority-0 items are handled by a separate worker and displayed on the second source. The base source is not paused or seeked. Base audio is muted while the overlay is visible; P0 audio is enabled. The overlay is hidden after playback and base audio is restored.

The worker waits for OBS to report P0 as PLAYING with a positive media cursor before revealing it. This is a readiness heuristic, **not a rendered-frame acknowledgement**. Verify the exact OBS version, codecs, scene and stream output before production use. This does not guarantee zero encoder or network drops.

## 6. Current behavior and limitations

- P0 gift/membership/super-chat clips can interrupt lower-priority content.
- P1/P2 clips are queued according to their priority and insertion order.
- Interrupted content is resumed from the last cursor reported by OBS, after higher-priority queued items finish.
- Standby media is configured to loop until a higher-priority event arrives.
- Resume position accuracy depends on the media format, OBS decoder, and keyframe/seek behavior.
- Default mode controls one OBS Media Source. Optional P0 overlay mode uses two sources and simple audio muting; it does not implement crossfades, multi-scene routing, independent audio buses, or multi-room playback.
- Actual playback must be verified on the target OBS host before using the system for a production livestream.
