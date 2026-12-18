import base64
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.obs_player import ObsMediaPlayer


class ObsScenePreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_captures_scene_and_decodes_data_url(self):
        payload = bytes([255, 216, 115, 97, 109, 112, 108, 101, 255, 217])
        player = ObsMediaPlayer()
        player._invoke = AsyncMock(return_value=SimpleNamespace(
            image_data="data:image/jpeg;base64," + base64.b64encode(payload).decode("ascii")
        ))

        result = await player.capture_scene_preview("Program")

        self.assertEqual(result, payload)
        player._invoke.assert_awaited_once_with(
            "get_source_screenshot", "Program", "jpg", 1280, 720, 70
        )

    async def test_rejects_empty_screenshot(self):
        player = ObsMediaPlayer()
        player._invoke = AsyncMock(return_value=SimpleNamespace(image_data=""))

        with self.assertRaisesRegex(RuntimeError, "empty scene screenshot"):
            await player.capture_scene_preview("Program")


if __name__ == "__main__":
    unittest.main()
