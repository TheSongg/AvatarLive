# Media library

AvatarLive is a **pre-produced-video-only** system. It never invokes text-to-video, image-to-video, avatar-rendering, lip-sync, or real-time video-generation models during a livestream.

## Directory convention

Place files under `./media`:

```text
media/
├── song/          # complete performance videos; audio is embedded
├── welcome/       # pre-rendered welcome clips
├── thanks/        # pre-rendered gift / membership acknowledgements
├── interaction/   # pre-rendered chat and reaction clips
├── standby/       # pre-rendered idle loops
└── other/
```

The first-level folder determines the default asset type during scanning. Supported extensions: MP4, MKV, MOV, WebM, AVI. File extensions are only a discovery filter; ffprobe validates the actual media streams.

## Scan and validate

1. Copy video files into the matching folder.
2. Start AvatarLive.
3. Call `POST /api/assets/scan`.
4. Review the scan report and inspect indexed records with `GET /api/assets`.

The scanner uses FFprobe (installed in the backend Docker image) to inspect every discovered file. It records:

- Duration in seconds.
- Width and height in pixels.
- Average frame rate (with a stream-rate fallback).
- Video and audio codec names.
- File size in bytes.

A file is rejected if ffprobe cannot read it, it has no video stream, its duration is missing or invalid, or its dimensions are missing or invalid. Rejected files appear in the scan response under `skipped` with a relative path and reason. A missing FFprobe installation is reported as a scan validation error rather than silently indexing unverified files.

Repeated scans refresh technical metadata for existing records while preserving their IDs, titles, tags, and enabled state. Disabled assets remain disabled after rescanning. The `indexed` count represents newly registered files, not existing files whose metadata was refreshed.

## Register a single asset

`POST /api/assets` probes the file before registering it. The caller supplies a title, type, path, and optional tags; duration and technical metadata are taken from the actual file, not trusted from the request.

Example:

```json
{
  "title": "晴天",
  "asset_type": "song",
  "path": "/media/song/周杰伦-晴天.mp4",
  "tags": ["周杰伦", "Jay Chou", "晴天"]
}
```

A file with no audio stream is still a valid welcome, thanks, interaction, or standby asset because these clips may intentionally be silent. A file placed in the `song/` folder or registered as type `song` must contain an embedded audio stream; otherwise it is rejected with a clear validation reason.

## Asset types

- `song`: song request matching.
- `welcome`: follow and join acknowledgements.
- `thanks`: gifts, memberships, and paid chat acknowledgements.
- `interaction`: generic chat and engagement reactions.
- `standby`: loop candidates when no queued event is ready.
- `other`: stored but not automatically selected.

## Operational notes

- FFprobe timeout defaults to 20 seconds per file.
- Override the executable path with `FFPROBE_BIN` if it is not on PATH.
- A successful probe confirms readable stream metadata, not that every frame decodes without error. Full decode validation can be added as an optional deeper scan.
- Use consistent frame rate, resolution, audio loudness, and encoding settings across clips to reduce visible transitions.
- Only broadcast content for which you have the necessary rights.

## Manage indexed assets

The dashboard can edit an asset's title, category, tags, and enabled state, or remove its catalog record. Changing the category re-probes the file and applies the category validation rules (for example, songs require embedded audio). Disabling an asset excludes it from automatic matching, standby selection, and the enabled-only asset list, but keeps its catalog record. Removing an asset only deletes its SQLite catalog row; the video file is never deleted. Assets referenced by the active clip, waiting queue, or interrupted/resume work cannot be edited, disabled, or removed until playback work has completed or been cleared.

API:

- `GET /api/assets?include_disabled=true` includes disabled records for administration.
- `PATCH /api/assets/{asset_id}` accepts any subset of `title`, `asset_type`, `tags`, and `enabled`.
- `DELETE /api/assets/{asset_id}` removes only the catalog record and returns `file_deleted: false`.
