from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


class MediaProbeError(ValueError):
    """Raised when a media file cannot be inspected or is not playable."""


def parse_frame_rate(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        numerator, denominator = value.split("/", 1)
        rate = float(numerator) / float(denominator)
        return round(rate, 3) if math.isfinite(rate) and rate > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def parse_probe_output(payload: dict[str, Any], size_bytes: int) -> dict[str, Any]:
    streams = payload.get("streams") or []
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if video is None:
        raise MediaProbeError("No video stream found")
    format_info = payload.get("format") or {}
    raw_duration = format_info.get("duration") or video.get("duration")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError):
        raise MediaProbeError("Video duration is missing or invalid")
    if not math.isfinite(duration) or duration <= 0:
        raise MediaProbeError("Video duration must be greater than zero")
    try:
        width, height = int(video["width"]), int(video["height"])
    except (KeyError, TypeError, ValueError):
        raise MediaProbeError("Video dimensions are missing or invalid")
    if width <= 0 or height <= 0:
        raise MediaProbeError("Video dimensions must be positive")
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    return {
        "duration": round(duration, 3),
        "width": width,
        "height": height,
        "fps": parse_frame_rate(video.get("avg_frame_rate")) or parse_frame_rate(video.get("r_frame_rate")),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name") if audio else None,
        "size_bytes": int(size_bytes),
        "has_audio": audio is not None,
    }


def probe_media(path: str | Path, *, timeout: float = 20.0) -> dict[str, Any]:
    media_path = Path(path)
    if not media_path.is_file():
        raise MediaProbeError("File does not exist")
    binary = os.getenv("FFPROBE_BIN") or shutil.which("ffprobe")
    if not binary:
        raise MediaProbeError("ffprobe is not installed; install FFmpeg to index media")
    command = [
        binary, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration",
        "-of", "json", str(media_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise MediaProbeError(f"ffprobe timed out after {timeout:g} seconds")
    except OSError as exc:
        raise MediaProbeError(f"Could not execute ffprobe: {exc}")
    if result.returncode != 0:
        detail = (result.stderr or "unknown ffprobe error").strip()
        raise MediaProbeError(detail[:500])
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise MediaProbeError("ffprobe returned invalid JSON")
    try:
        size_bytes = media_path.stat().st_size
    except OSError as exc:
        raise MediaProbeError(f"Could not read file metadata: {exc}")
    return parse_probe_output(payload, size_bytes)


def validate_asset_type(asset_type: str, metadata: dict[str, Any]) -> None:
    if asset_type == "song" and not metadata.get("has_audio"):
        raise MediaProbeError("Song assets must contain an embedded audio stream")
