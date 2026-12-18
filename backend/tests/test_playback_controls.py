import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from app import main


class MediaPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.original_root = main.MEDIA_ROOT
        main.MEDIA_ROOT = self.root

    def tearDown(self):
        main.MEDIA_ROOT = self.original_root
        self.temp.cleanup()

    def test_accepts_video_inside_media_root(self):
        clip = self.root / "song.mp4"
        clip.write_bytes(b"test")
        self.assertEqual(main.media_path("song.mp4"), clip)

    def test_rejects_path_outside_media_root(self):
        outside = self.root.parent / "outside.mp4"
        outside.write_bytes(b"test")
        try:
            with self.assertRaises(HTTPException) as raised:
                main.media_path(str(outside))
            self.assertEqual(raised.exception.status_code, 400)
        finally:
            outside.unlink(missing_ok=True)

    def test_rejects_non_video_file(self):
        clip = self.root / "notes.txt"
        clip.write_text("not a video")
        with self.assertRaises(HTTPException):
            main.media_path("notes.txt")

    def test_rejects_symlink_escape(self):
        outside = self.root.parent / "outside.mp4"
        outside.write_bytes(b"test")
        link = self.root / "escape.mp4"
        try:
            link.symlink_to(outside)
            with self.assertRaises(HTTPException):
                main.media_path("escape.mp4")
        finally:
            link.unlink(missing_ok=True)
            outside.unlink(missing_ok=True)


class PlaybackControlTests(unittest.TestCase):
    def make_item(self, priority, title):
        return main.QueueItem(
            id=title, asset_id=title, title=title, asset_type="song",
            path=f"/media/{title}.mp4", priority=priority,
            created_at=1.0, duration=10.0,
        )

    def test_priority_order_and_fifo(self):
        async def scenario():
            player = main.Playback()
            await player.enqueue(self.make_item(1, "song-a"))
            await player.enqueue(self.make_item(0, "gift"))
            await player.enqueue(self.make_item(1, "song-b"))
            snapshot = player.queue_snapshot()
            self.assertEqual([x["title"] for x in snapshot], ["gift", "song-a", "song-b"])
            first = await player.next_item()
            self.assertEqual(first["title"], "gift")
        asyncio.run(scenario())

    def test_pause_resume_and_skip_state(self):
        async def scenario():
            player = main.Playback()
            player.current = {"id": "active", "title": "active"}
            player.status = "playing"
            await player.pause()
            self.assertTrue(player.paused)
            self.assertEqual(player.status, "paused")
            await player.resume()
            self.assertFalse(player.paused)
            self.assertEqual(player.status, "playing")
            await player.skip()
            self.assertTrue(player.skip_requested.is_set())
        asyncio.run(scenario())

    def test_clear_queue_only_removes_waiting_items(self):
        async def scenario():
            player = main.Playback()
            player.current = {"id": "active"}
            await player.enqueue(self.make_item(1, "song-a"))
            await player.enqueue(self.make_item(0, "gift"))
            removed = await player.clear_queue()
            self.assertEqual(removed, 2)
            self.assertEqual(player.queue_snapshot(), [])
            self.assertEqual(player.current["id"], "active")
        asyncio.run(scenario())





class ObsReconnectTests(unittest.TestCase):
    def test_reconnects_once_after_request_failure(self):
        from unittest.mock import patch
        from app.obs_player import ObsMediaPlayer

        class FakeClient:
            def __init__(self, should_fail=False):
                self.should_fail = should_fail
                self.disconnected = False

            def get_version(self):
                if self.should_fail:
                    raise ConnectionError("websocket closed")
                return "ok"

            def disconnect(self):
                self.disconnected = True

        player = ObsMediaPlayer()
        clients = [FakeClient(True), FakeClient(False)]
        created = []

        def connect(**kwargs):
            client = clients.pop(0)
            created.append(client)
            return client

        with patch("app.obs_player.obs.ReqClient", side_effect=connect):
            result = player._call("get_version")
        self.assertEqual(result, "ok")
        self.assertIsNotNone(player._client)
        self.assertTrue(created[0].disconnected)
        self.assertIs(created[1], player._client)


if __name__ == "__main__":
    unittest.main()
