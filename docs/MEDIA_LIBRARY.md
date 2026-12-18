# Media library

AvatarLive's current release is a **pre-produced-video-only** system. It never invokes a text-to-video, image-to-video, avatar-rendering, lip-sync, or real-time video-generation model during a livestream.

## Directory convention

Place files under `./media` (mounted read-only into the backend):

```text
media/
├── song/          # complete performance videos; audio is embedded
├── welcome/       # pre-rendered welcome clips
├── thanks/        # pre-rendered gift / membership acknowledgements
├── interaction/   # pre-rendered chat, follow, like, and reaction clips
├── standby/       # pre-rendered idle loops
└── other/
```

The first-level folder determines the default asset type during scanning. Supported extensions: MP4, MKV, MOV, WebM, AVI.

## Index media

1. Copy media files into the matching folder.
2. Start the backend.
3. Call `POST /api/assets/scan`.
4. Review indexed records with `GET /api/assets`.

The scanner indexes file paths and names. For precise matching, register assets with `POST /api/assets` and provide explicit titles and tags.

Example:

```json
{
  "title": "晴天",
  "asset_type": "song",
  "path": "/media/song/周杰伦-晴天.mp4",
  "tags": ["周杰伦", "Jay Chou", "晴天"],
  "duration": 269
}
```

The video file should already contain the complete audio track. Do not provide a separate song audio file for this workflow.

## Asset types

- `song`: song request matching.
- `welcome`: follow and join acknowledgements.
- `thanks`: gifts, memberships, and paid chat acknowledgements.
- `interaction`: generic chat and engagement reactions.
- `standby`: loop candidates when no queued event is ready.
- `other`: stored but not automatically selected.

## Production recommendations

Use consistent frame rate, resolution, audio loudness, and encoding settings across clips to reduce visible transitions. Keep a few standby clips and multiple generic acknowledgement clips so a missing exact match does not leave the stream silent. Only broadcast content for which you have the necessary rights.
