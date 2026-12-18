#!/usr/bin/env python3
"""Send a development event to a running AvatarLive backend."""
import argparse
import json
import urllib.request
import uuid

parser = argparse.ArgumentParser()
parser.add_argument("--url", default="http://127.0.0.1:8000")
parser.add_argument("--type", choices=["song_request", "gift", "membership", "fan_club_join", "super_chat", "follow", "chat", "like", "join"], default="song_request")
parser.add_argument("--text", default="晴天")
parser.add_argument("--song", default="晴天")
parser.add_argument("--user", default="DemoUser")
parser.add_argument("--amount", type=float)
parser.add_argument("--gift-count", type=int)
parser.add_argument("--membership-kind", choices=["paid", "fan_club", "free"])
parser.add_argument("--membership-level")
args = parser.parse_args()
payload = {
    "event_id": str(uuid.uuid4()), "platform": "simulator",
    "event_type": args.type, "user_id": "demo-001", "user_name": args.user,
    "text": args.text, "song_title": args.song if args.type == "song_request" else None,
    "gift_name": args.text if args.type == "gift" else None,
    "amount": args.amount, "gift_count": args.gift_count,
    "membership_kind": args.membership_kind,
    "membership_level": args.membership_level,
    "payload": {"simulated": True}
}
request = urllib.request.Request(args.url.rstrip("/") + "/api/platform-events/simulator",
    data=json.dumps(payload, ensure_ascii=False).encode(),
    headers={"Content-Type": "application/json"}, method="POST")
with urllib.request.urlopen(request) as response:
    print(response.read().decode())
