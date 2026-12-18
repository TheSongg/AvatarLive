from __future__ import annotations

import asyncio
import base64
import os
from typing import Any

import obsws_python as obs


def calculate_canvas_transform(
    source_width: float,
    source_height: float,
    canvas_width: float,
    canvas_height: float,
    mode: str = "fit",
) -> dict[str, float | int | str]:
    """Return a centered, aspect-ratio-preserving OBS transform."""
    values = (source_width, source_height, canvas_width, canvas_height)
    if any(float(value) <= 0 for value in values):
        raise ValueError("Source and canvas dimensions must be positive")
    if mode not in {"fit", "fill"}:
        raise ValueError("mode must be fit or fill")
    width_scale = canvas_width / source_width
    height_scale = canvas_height / source_height
    scale = min(width_scale, height_scale) if mode == "fit" else max(width_scale, height_scale)
    return {
        "alignment": 0,
        "boundsAlignment": 0,
        "boundsHeight": 0.0,
        "boundsType": "OBS_BOUNDS_NONE",
        "boundsWidth": 0.0,
        "cropBottom": 0,
        "cropLeft": 0,
        "cropRight": 0,
        "cropTop": 0,
        "positionX": float(canvas_width) / 2,
        "positionY": float(canvas_height) / 2,
        "rotation": 0.0,
        "scaleX": scale,
        "scaleY": scale,
    }


class ObsMediaPlayer:
    """Controls one pre-configured OBS Media Source over obs-websocket v5."""

    def __init__(self, input_name: str | None = None) -> None:
        self.host = os.getenv("OBS_HOST", "127.0.0.1")
        self.port = int(os.getenv("OBS_PORT", "4455"))
        self.password = os.getenv("OBS_PASSWORD", "")
        self.input_name = input_name or os.getenv("OBS_MEDIA_INPUT", "AvatarLivePlayer")
        self.media_root = os.path.realpath(os.getenv("AVATARLIVE_MEDIA", "/media"))
        self.obs_media_root = os.getenv("OBS_MEDIA_ROOT", self.media_root)
        self.timeout = float(os.getenv("OBS_TIMEOUT", "5"))
        self.scene_name = os.getenv("OBS_SCENE", "").strip()
        self.preview_scene_name = os.getenv("OBS_PREVIEW_SCENE", "").strip()
        self.fit_mode = os.getenv("OBS_VIDEO_FIT_MODE", "fit").strip().lower()
        if self.fit_mode not in {"fit", "fill"}:
            raise ValueError("OBS_VIDEO_FIT_MODE must be fit or fill")
        self._client: Any = None
        self._lock = asyncio.Lock()

    def _connect(self) -> Any:
        if self._client is None:
            self._client = obs.ReqClient(
                host=self.host,
                port=self.port,
                password=self.password,
                timeout=self.timeout,
            )
        return self._client

    def _discard_client(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            disconnect = getattr(client, "disconnect", None)
            if disconnect:
                try:
                    disconnect()
                except Exception:
                    pass

    def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        # A broken websocket can leave ReqClient cached. Reconnect and retry
        # once so transient OBS restarts/network blips do not fail a clip.
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                client = self._connect()
                return getattr(client, method)(*args, **kwargs)
            except Exception as exc:
                last_error = exc
                self._discard_client()
                if attempt == 1:
                    raise
        assert last_error is not None
        raise last_error

    async def _invoke(self, method: str, *args: Any, **kwargs: Any) -> Any:
        async with self._lock:
            return await asyncio.to_thread(self._call, method, *args, **kwargs)

    async def configure_canvas_layout(
        self, scene_name: str | None = None, mode: str | None = None
    ) -> dict[str, Any]:
        """Scale this source to the OBS base canvas without distorting its aspect ratio."""
        selected_scene = (scene_name or self.scene_name).strip()
        if not selected_scene:
            current_scene = await self._invoke("get_current_program_scene")
            selected_scene = str(
                getattr(current_scene, "current_program_scene_name", "") or ""
            ).strip()
        if not selected_scene:
            raise RuntimeError("OBS did not return a current program scene name")

        video = await self._invoke("get_video_settings")
        canvas_width = int(getattr(video, "base_width", 0) or 0)
        canvas_height = int(getattr(video, "base_height", 0) or 0)
        item = await self._invoke("get_scene_item_id", selected_scene, self.input_name)
        scene_item_id = getattr(item, "scene_item_id", None)
        if scene_item_id is None:
            raise RuntimeError(
                f"OBS source {self.input_name!r} was not found in scene {selected_scene!r}"
            )
        current = await self._invoke(
            "get_scene_item_transform", selected_scene, int(scene_item_id)
        )
        transform = getattr(current, "scene_item_transform", None)
        source_width = float(getattr(transform, "source_width", 0) or 0)
        source_height = float(getattr(transform, "source_height", 0) or 0)
        selected_mode = mode or self.fit_mode
        layout = calculate_canvas_transform(
            source_width, source_height, canvas_width, canvas_height, selected_mode
        )
        await self._invoke(
            "set_scene_item_transform", selected_scene, int(scene_item_id), layout
        )
        return {
            "scene": selected_scene,
            "source": self.input_name,
            "source_width": source_width,
            "source_height": source_height,
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
            "mode": selected_mode,
            "scale": layout["scaleX"],
        }

    async def capture_scene_preview(self, scene_name: str | None = None) -> bytes:
        """Capture the composed OBS program scene as a JPEG preview."""
        selected_scene = (scene_name or self.preview_scene_name).strip()
        if not selected_scene:
            current_scene = await self._invoke("get_current_program_scene")
            selected_scene = str(
                getattr(current_scene, "current_program_scene_name", "") or ""
            ).strip()
        if not selected_scene:
            raise RuntimeError("OBS did not return a current program scene name")
        result = await self._invoke(
            "get_source_screenshot", selected_scene, "jpg", 1280, 720, 70
        )
        image_data = str(getattr(result, "image_data", "") or "")
        if image_data.startswith("data:"):
            _, separator, image_data = image_data.partition(",")
            if not separator:
                raise RuntimeError("OBS returned an invalid screenshot data URL")
        if not image_data:
            raise RuntimeError("OBS returned an empty scene screenshot")
        try:
            return base64.b64decode(image_data, validate=True)
        except ValueError as exc:
            raise RuntimeError("OBS returned invalid base64 screenshot data") from exc

    async def play(self, path: str, *, looping: bool = False, cursor: float = 0.0) -> None:
        container_path = os.path.realpath(path)
        if not os.path.isfile(container_path):
            raise FileNotFoundError(f"Media file not found in backend container: {container_path}")
        relative = os.path.relpath(container_path, self.media_root)
        if relative == os.pardir or relative.startswith(os.pardir + os.sep):
            raise ValueError("Media file must be inside AVATARLIVE_MEDIA")
        obs_path = os.path.join(self.obs_media_root, relative)
        await self._invoke(
            "set_input_settings",
            self.input_name,
            {"local_file": obs_path, "looping": looping},
            True,
        )
        await self._invoke(
            "trigger_media_input_action",
            self.input_name,
            "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART",
        )
        if cursor > 0:
            await asyncio.sleep(0.35)
            await self._invoke("set_media_input_cursor", self.input_name, int(cursor * 1000))
            await self._invoke(
                "trigger_media_input_action",
                self.input_name,
                "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PLAY",
            )

    async def pause(self) -> None:
        await self._invoke(
            "trigger_media_input_action",
            self.input_name,
            "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PAUSE",
        )

    async def resume(self) -> None:
        await self._invoke(
            "trigger_media_input_action",
            self.input_name,
            "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PLAY",
        )

    async def stop(self) -> None:
        await self._invoke(
            "trigger_media_input_action",
            self.input_name,
            "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP",
        )

    async def status(self) -> dict[str, Any]:
        result = await self._invoke("get_media_input_status", self.input_name)
        state = getattr(result, "media_state", "UNKNOWN")
        cursor = getattr(result, "media_cursor", 0)
        duration = getattr(result, "media_duration", 0)
        return {
            "state": str(state),
            "cursor": max(0.0, float(cursor or 0) / 1000.0),
            "duration": max(0.0, float(duration or 0) / 1000.0),
        }

    async def is_muted(self) -> bool:
        result = await self._invoke("get_input_mute", self.input_name)
        return bool(getattr(result, "input_muted", False))

    async def set_muted(self, muted: bool) -> None:
        await self._invoke("set_input_mute", self.input_name, bool(muted))

    async def set_visible(self, scene_name: str, visible: bool) -> None:
        item = await self._invoke("get_scene_item_id", scene_name, self.input_name)
        scene_item_id = getattr(item, "scene_item_id", None)
        if scene_item_id is None:
            raise RuntimeError(
                f"OBS source {self.input_name!r} was not found in scene {scene_name!r}"
            )
        await self._invoke(
            "set_scene_item_enabled", scene_name, int(scene_item_id), bool(visible)
        )

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            close = getattr(client, "disconnect", None)
            if close:
                await asyncio.to_thread(close)
