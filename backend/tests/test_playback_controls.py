import asyncio
import json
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
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_db = main.DB_PATH
        main.DB_PATH = Path(self.temp.name) / "playback-controls.db"
        main.init_db()

    def tearDown(self):
        main.DB_PATH = self.original_db
        self.temp.cleanup()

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





class ObsCanvasLayoutTests(unittest.TestCase):
    def test_fit_keeps_full_video_inside_canvas(self):
        from app.obs_player import calculate_canvas_transform

        result = calculate_canvas_transform(1920, 1080, 1280, 720, "fit")
        self.assertAlmostEqual(result["scaleX"], 2 / 3)
        self.assertAlmostEqual(result["scaleY"], 2 / 3)
        self.assertEqual(result["positionX"], 640)
        self.assertEqual(result["positionY"], 360)

    def test_fit_preserves_portrait_aspect_ratio(self):
        from app.obs_player import calculate_canvas_transform

        result = calculate_canvas_transform(1080, 1920, 1920, 1080, "fit")
        self.assertAlmostEqual(result["scaleX"], 0.5625)
        self.assertAlmostEqual(result["scaleY"], 0.5625)

    def test_fill_scales_to_cover_canvas(self):
        from app.obs_player import calculate_canvas_transform

        result = calculate_canvas_transform(1920, 1080, 1080, 1920, "fill")
        self.assertAlmostEqual(result["scaleX"], 1.7777777778)
        self.assertAlmostEqual(result["scaleY"], 1.7777777778)

    def test_rejects_invalid_dimensions_and_mode(self):
        from app.obs_player import calculate_canvas_transform

        with self.assertRaises(ValueError):
            calculate_canvas_transform(0, 1080, 1920, 1080)
        with self.assertRaises(ValueError):
            calculate_canvas_transform(1920, 1080, 1920, 1080, "stretch")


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



class PlaybackPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_db = main.DB_PATH
        main.DB_PATH = Path(self.temp.name) / "playback-test.db"
        main.init_db()

    def tearDown(self):
        main.DB_PATH = self.original_db
        self.temp.cleanup()

    def make_item(self, title, priority=1, cursor=None):
        item = {
            "id": title, "asset_id": title, "title": title, "asset_type": "song",
            "path": str(Path(self.temp.name) / f"{title}.mp4"),
            "priority": priority, "source_event": None, "created_at": 123.0,
            "duration": 120.0,
        }
        Path(item["path"]).write_bytes(b"test")
        if cursor is not None:
            item["_resume_cursor"] = cursor
        return item

    def test_restores_pending_queue_in_priority_fifo_order(self):
        async def scenario():
            first = main.Playback()
            await first.enqueue(main.QueueItem(**self.make_item("song-a")))
            await first.enqueue(main.QueueItem(**self.make_item("gift", priority=0)))
            second = main.Playback()
            restored = second.restore_runtime()
            self.assertEqual(restored["queued"], 2)
            self.assertEqual([x["title"] for x in second.queue_snapshot()], ["gift", "song-a"])
        asyncio.run(scenario())

    def test_restores_active_clip_as_resume_work_at_checkpoint(self):
        first = main.Playback()
        first.current = self.make_item("active")
        first.current_cursor = 37.5
        first.resume_stack = [self.make_item("interrupted", cursor=12.0)]
        first.persist_runtime()

        second = main.Playback()
        restored = second.restore_runtime()
        self.assertEqual(restored["resume"], 2)
        self.assertEqual(second.resume_stack[0]["_resume_cursor"], 12.0)
        self.assertEqual(second.resume_stack[1]["_resume_cursor"], 37.5)
        self.assertIsNone(second.current)
        self.assertFalse(second.paused)

    def test_drops_missing_media_during_recovery(self):
        first = main.Playback()
        missing = self.make_item("gone")
        Path(missing["path"]).unlink()
        first.current = missing
        first.persist_runtime()
        second = main.Playback()
        restored = second.restore_runtime()
        self.assertEqual(restored["resume"], 0)
        self.assertEqual(second.resume_stack, [])


    def test_clear_queue_preserves_interrupted_resume_stack_after_restart(self):
        first = main.Playback()
        interrupted = self.make_item("interrupted", priority=1, cursor=24.0)
        first.resume_stack.append(interrupted)
        first.queues[1].put_nowait((1, self.make_item("waiting")))
        first.sequence = 1

        async def clear():
            await first.clear_queue()
        asyncio.run(clear())

        second = main.Playback()
        restored = second.restore_runtime()
        self.assertEqual(restored["queued"], 0)
        self.assertEqual(restored["resume"], 1)
        self.assertEqual(second.resume_stack[0]["id"], "interrupted")
        self.assertEqual(second.resume_stack[0]["_resume_cursor"], 24.0)

    def test_same_priority_fifo_continues_after_restart(self):
        async def scenario():
            first = main.Playback()
            await first.enqueue(main.QueueItem(**self.make_item("song-a")))
            await first.enqueue(main.QueueItem(**self.make_item("song-b")))
            second = main.Playback()
            second.restore_runtime()
            await second.enqueue(main.QueueItem(**self.make_item("song-c")))
            self.assertEqual(
                [item["title"] for item in second.queue_snapshot()],
                ["song-a", "song-b", "song-c"],
            )
        asyncio.run(scenario())

    def test_completed_current_item_is_not_restored(self):
        first = main.Playback()
        first.current = None
        first.current_cursor = 0.0
        first.persist_runtime()

        second = main.Playback()
        restored = second.restore_runtime()
        self.assertEqual(restored, {"queued": 0, "resume": 0})
        self.assertIsNone(second.current)
        self.assertEqual(second.resume_stack, [])

    def test_priority_zero_queue_remains_ahead_of_interrupted_work_after_restart(self):
        first = main.Playback()
        first.resume_stack.append(self.make_item("interrupted", priority=1, cursor=18.0))
        first.queues[0].put_nowait((1, self.make_item("gift", priority=0)))
        first.sequence = 1
        first.persist_runtime()

        second = main.Playback()
        second.restore_runtime()
        self.assertTrue(second.has_higher_priority(second.resume_stack[-1]["priority"]))
        self.assertEqual(second.queue_snapshot()[0]["title"], "gift")


class EventProcessingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_db = main.DB_PATH
        self.original_playback = main.playback
        self.original_user_cooldown = main.SONG_USER_COOLDOWN
        self.original_global_cooldown = main.SONG_GLOBAL_COOLDOWN
        main.DB_PATH = Path(self.temp.name) / "events.db"
        main.SONG_USER_COOLDOWN = 60.0
        main.SONG_GLOBAL_COOLDOWN = 30.0
        main.init_db()
        main.playback = main.Playback()
        with main.db() as c:
            for asset_id, title in [("song-a", "晴天"), ("song-b", "稻香")]:
                c.execute(
                    """INSERT INTO assets
                       (id,title,asset_type,path,tags,duration,enabled,created_at)
                       VALUES (?,?, 'song', ?, '[]', 180, 1, ?)""",
                    (asset_id, title, f"/media/{asset_id}.mp4", 1.0),
                )

    def tearDown(self):
        main.DB_PATH = self.original_db
        main.playback = self.original_playback
        main.SONG_USER_COOLDOWN = self.original_user_cooldown
        main.SONG_GLOBAL_COOLDOWN = self.original_global_cooldown
        self.temp.cleanup()

    def event(self, event_id, user_id, song, platform="test"):
        return main.LiveEvent(event_id=event_id, platform=platform, event_type="song_request",
                              user_id=user_id, user_name=user_id, song_title=song)

    def test_event_idempotency_and_audit_log(self):
        event = self.event("event-1", "user-1", "晴天")
        first = asyncio.run(main.ingest_event(event))
        duplicate = asyncio.run(main.ingest_event(event))
        self.assertTrue(first["accepted"])
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(len(main.playback.queue_snapshot()), 1)
        with main.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM playback_queue").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM seen_events").fetchone()[0], 1)
        recovered = main.Playback()
        self.assertEqual(recovered.restore_runtime()["queued"], 1)
        self.assertEqual(recovered.queue_snapshot()[0]["source_event"], "event-1")
        decisions = [row["decision"] for row in main.event_audit(limit=10)]
        self.assertEqual(decisions, ["duplicate", "queued"])

    def test_event_queue_cooldown_and_audit_roll_back_together(self):
        from unittest.mock import patch

        event = self.event("event-rollback", "user-rollback", "晴天")
        with patch("app.main.write_event_audit", side_effect=RuntimeError("audit failure")):
            with self.assertRaisesRegex(RuntimeError, "audit failure"):
                asyncio.run(main.ingest_event(event))

        with main.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM seen_events").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM playback_queue").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM event_cooldowns").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM event_audit").fetchone()[0], 0)
        self.assertEqual(main.playback.queue_snapshot(), [])

    def test_song_request_user_and_global_cooldowns(self):
        first = asyncio.run(main.ingest_event(self.event("event-1", "user-1", "晴天")))
        same_user = asyncio.run(main.ingest_event(self.event("event-2", "user-1", "稻香")))
        same_song = asyncio.run(main.ingest_event(self.event("event-3", "user-2", "晴天")))
        self.assertTrue(first["accepted"])
        self.assertTrue(same_user["rate_limited"])
        self.assertTrue(same_song["rate_limited"])
        self.assertEqual(len(main.playback.queue_snapshot()), 1)
        decisions = [row["decision"] for row in main.event_audit(limit=10)]
        self.assertEqual(decisions.count("rate_limited"), 2)

    def test_song_key_normalizes_case_and_whitespace(self):
        self.assertEqual(main.normalize_song_key("  Hello   WORLD "), "hello world")

    def test_same_song_cooldown_is_scoped_to_platform(self):
        first = asyncio.run(main.ingest_event(self.event("event-1", "user-1", "晴天", "douyin")))
        second = asyncio.run(main.ingest_event(self.event("event-2", "user-2", "晴天", "youtube")))
        self.assertTrue(first["accepted"])
        self.assertTrue(second["accepted"])
        self.assertEqual(len(main.playback.queue_snapshot()), 2)

    def test_builtin_rules_keep_join_separate_from_membership(self):
        join_rule = main.resolve_event_rule(main.LiveEvent(
            event_id="join-1", platform="douyin", event_type="join"
        ))
        member_rule = main.resolve_event_rule(main.LiveEvent(
            event_id="member-1", platform="douyin", event_type="membership",
            membership_kind="paid", membership_level="年度会员"
        ))
        fan_rule = main.resolve_event_rule(main.LiveEvent(
            event_id="fan-1", platform="douyin", event_type="fan_club_join",
            membership_kind="fan_club"
        ))
        self.assertEqual(join_rule["asset_type"], "welcome")
        self.assertEqual(member_rule["asset_type"], "thanks")
        self.assertEqual(fan_rule["asset_type"], "thanks")
        self.assertNotEqual(join_rule["event_type"], member_rule["event_type"])
        self.assertIsNone(main.resolve_event_rule(main.LiveEvent(
            event_id="member-unknown", platform="douyin", event_type="membership"
        )))
        self.assertIsNone(main.resolve_event_rule(main.LiveEvent(
            event_id="member-fan", platform="douyin", event_type="membership",
            membership_kind="fan_club"
        )))

    def test_rule_conditions_match_gift_amount_and_name(self):
        rule = {
            "event_type": "gift", "platform": None,
            "conditions_json": json.dumps({"gift_name": "rocket", "min_amount": 10}),
            "asset_tags_json": "[]", "rule_order": 5,
        }
        matching = main.LiveEvent(event_id="g1", platform="douyin", event_type="gift",
                                   gift_name="Rocket", amount=20)
        low_value = main.LiveEvent(event_id="g2", platform="douyin", event_type="gift",
                                   gift_name="Rocket", amount=5)
        wrong_gift = main.LiveEvent(event_id="g3", platform="douyin", event_type="gift",
                                    gift_name="Rose", amount=20)
        self.assertTrue(main.rule_matches_event(rule, matching))
        self.assertFalse(main.rule_matches_event(rule, low_value))
        self.assertFalse(main.rule_matches_event(rule, wrong_gift))

    def test_specific_rule_overrides_builtin_fallback(self):
        custom = main.EventRuleIn(
            name="High value rocket", event_type="gift", platform="douyin",
            conditions={"gift_name": "rocket", "min_amount": 100},
            asset_type="thanks", asset_tags=["rocket"], playback_priority=0, rule_order=10,
        )
        main.create_event_rule(custom)
        event = main.LiveEvent(event_id="g4", platform="douyin", event_type="gift",
                               gift_name="Rocket", amount=200)
        rule = main.resolve_event_rule(event)
        self.assertEqual(rule["name"], "High value rocket")
        self.assertEqual(rule["playback_priority"], 0)

    def test_rule_condition_validation_rejects_unknown_fields(self):
        with self.assertRaises(HTTPException):
            main.validate_rule_conditions({"unexpected_field": "x"})
        with self.assertRaises(HTTPException):
            main.validate_rule_conditions({"min_gift_count": 1.5})

    def test_audit_retention_prunes_old_records(self):
        old_event = self.event("old-event", "user-old", "晴天")
        with main.db() as c:
            main.write_event_audit(c, old_event, "queued", now=1.0)
        new_event = self.event("new-event", "user-new", "稻香")
        with main.db() as c:
            main.write_event_audit(c, new_event, "queued")
            count = c.execute("SELECT COUNT(*) AS n FROM event_audit").fetchone()["n"]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
