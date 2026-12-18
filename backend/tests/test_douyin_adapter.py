import unittest

from app.adapters import DouyinAdapter


class DouyinAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = DouyinAdapter()

    def test_chat_message(self):
        event = self.adapter.normalize({
            "method": "WebcastChatMessage",
            "user": {"id_str": "u-1", "nickname": "viewer"},
            "content": "来一首晴天",
            "msg_id": "m-1",
        })
        self.assertEqual(event["event_type"], "chat")
        self.assertEqual(event["text"], "来一首晴天")
        self.assertEqual(event["event_id"], "m-1")
        self.assertEqual(event["platform"], "douyin")

    def test_gift_message(self):
        event = self.adapter.normalize({
            "method": "WebcastGiftMessage",
            "user": {"nickname": "viewer"},
            "gift": {"name": "火箭"},
            "repeat_count": 2,
        })
        self.assertEqual(event["event_type"], "gift")
        self.assertEqual(event["gift_name"], "火箭")
        self.assertEqual(event["gift_count"], 2)

    def test_member_arrival_is_not_paid_membership(self):
        event = self.adapter.normalize({"method": "WebcastMemberMessage"})
        self.assertEqual(event["event_type"], "join")
        self.assertNotIn("membership_kind", event)

    def test_explicit_fan_club_event(self):
        event = self.adapter.normalize({"method": "WebcastFansclubMessage"})
        self.assertEqual(event["event_type"], "fan_club_join")
        self.assertEqual(event["membership_kind"], "fan_club")

    def test_ambiguous_social_message_is_ignored(self):
        self.assertIsNone(self.adapter.normalize({"method": "WebcastSocialMessage"}))

    def test_system_message_is_ignored(self):
        self.assertIsNone(self.adapter.normalize({"type": "system", "event": "live_status"}))


if __name__ == "__main__":
    unittest.main()
