import asyncio
import unittest

from app import main


class FakeBasePlayer:
    def __init__(self, initially_muted=False):
        self.mute_calls = []
        self.muted = initially_muted

    async def is_muted(self):
        return self.muted

    async def set_muted(self, muted):
        self.mute_calls.append(muted)
        self.muted = muted


class FakeOverlayPlayer:
    def __init__(self, states):
        self.states = list(states)
        self.calls = []

    async def set_muted(self, muted):
        self.calls.append(("muted", muted))

    async def set_visible(self, scene, visible):
        self.calls.append(("visible", scene, visible))

    async def play(self, path, looping=False, cursor=0.0):
        self.calls.append(("play", path, looping, cursor))

    async def status(self):
        if self.states:
            return self.states.pop(0)
        return {"state": "ENDED", "cursor": 1.0, "duration": 1.0}

    async def stop(self):
        self.calls.append(("stop",))


class P0OverlayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.old_mode = main.OBS_P0_MODE
        main.OBS_P0_MODE = "overlay"
        self.playback = main.Playback()
        self.playback.p0_scene = "Live"
        self.playback.persist_runtime = lambda: None

    def tearDown(self):
        main.OBS_P0_MODE = self.old_mode

    async def test_base_scheduler_does_not_consume_or_pause_for_p0(self):
        p0 = {"id": "p0", "priority": 0}
        p1 = {"id": "p1", "priority": 1}
        self.playback.queues[0].put_nowait((1, p0))
        self.playback.queues[1].put_nowait((2, p1))

        selected = await self.playback.next_item()

        self.assertEqual(selected["id"], "p1")
        self.assertFalse(self.playback.has_higher_priority(1))
        self.assertEqual(self.playback.queues[0].qsize(), 1)

    async def test_overlay_switches_visibility_and_audio_without_pausing_base(self):
        self.playback.player = FakeBasePlayer()
        overlay = FakeOverlayPlayer([
            {"state": "PLAYING", "cursor": 0.1, "duration": 2.0},
            {"state": "ENDED", "cursor": 2.0, "duration": 2.0},
        ])
        self.playback.p0_player = overlay
        item = {
            "id": "p0-item", "asset_id": "asset-p0", "path": "/media/member.mp4",
            "title": "Member thanks", "asset_type": "thanks", "priority": 0,
        }
        self.playback.queues[0].put_nowait((1, item))

        task = asyncio.create_task(self.playback.run_p0_overlay())
        for _ in range(50):
            if self.playback.queues[0].empty():
                break
            await asyncio.sleep(0.02)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

        calls = overlay.calls
        visible_on = calls.index(("visible", "Live", True))
        visible_off = calls.index(("visible", "Live", False), visible_on + 1)
        overlay_audio_on = calls.index(("muted", False))
        self.assertLess(calls.index(("muted", True)), visible_on)
        self.assertLess(visible_on, overlay_audio_on)
        self.assertLess(visible_on, visible_off)
        self.assertEqual(self.playback.player.mute_calls, [True, False])
        self.assertTrue(self.playback.queues[0].empty())

    async def test_shutdown_keeps_active_p0_item_queued_for_recovery(self):
        self.playback.player = FakeBasePlayer()
        overlay = FakeOverlayPlayer([
            {"state": "PLAYING", "cursor": 0.1, "duration": 20.0},
        ])
        # Keep reporting PLAYING until the worker is cancelled.
        overlay.status = lambda: asyncio.sleep(0, result={
            "state": "PLAYING", "cursor": 0.1, "duration": 20.0
        })
        self.playback.p0_player = overlay
        item = {
            "id": "p0-recover", "asset_id": "asset-p0", "path": "/media/member.mp4",
            "title": "Member thanks", "asset_type": "thanks", "priority": 0,
        }
        self.playback.queues[0].put_nowait((1, item))

        task = asyncio.create_task(self.playback.run_p0_overlay())
        for _ in range(50):
            if self.playback.p0_current is not None:
                break
            await asyncio.sleep(0.02)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

        self.assertEqual(self.playback.queues[0].qsize(), 1)
        self.assertIsNone(self.playback.p0_current)


if __name__ == "__main__":
    unittest.main()
