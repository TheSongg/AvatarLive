"""Platform adapter contracts and a local-only development simulator."""
from __future__ import annotations

import uuid
from typing import Any, Mapping, Protocol


class AdapterNotFound(LookupError):
    pass


class PlatformAdapter(Protocol):
    platform: str

    def normalize(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Convert a platform payload to the canonical LiveEvent field shape."""
        ...


class SimulatorAdapter:
    """Accept canonical-shaped demo events; never opens a platform connection."""

    platform = "simulator"

    def normalize(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        event = dict(payload)
        event["platform"] = self.platform
        event.setdefault("event_id", str(uuid.uuid4()))
        event.setdefault("text", "")
        event.setdefault("payload", {})
        return event


class DouyinAdapter:
    """Normalize JSON messages exposed by jwwsjlm/douyinLive's WebSocket API."""
    platform = 'douyin'

    @staticmethod
    def _value(data: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
        for key in keys:
            value = data.get(key)
            if value not in (None, ''):
                return value
        return default

    def normalize(self, payload: Mapping[str, Any]) -> dict[str, Any] | None:
        method = str(payload.get('method', '')).strip()
        if payload.get('type') == 'system' or not method:
            return None
        user = payload.get('user') if isinstance(payload.get('user'), Mapping) else {}
        user_id = self._value(user, 'id_str', 'id', 'sec_uid', 'uid')
        user_name = self._value(user, 'nickname', 'name', 'display_id')
        msg_id = self._value(payload, 'message_id', 'msg_id', 'msgId', 'id')
        common = payload.get('common')
        if not msg_id and isinstance(common, Mapping):
            msg_id = self._value(common, 'msg_id', 'message_id', 'msgId')
        base = {'platform': self.platform, 'event_id': str(msg_id) if msg_id else str(uuid.uuid4()),
                'user_id': str(user_id) if user_id is not None else None,
                'user_name': str(user_name) if user_name is not None else None, 'payload': dict(payload)}
        if method in {'WebcastChatMessage', 'WebcastEmojiChatMessage'}:
            content = str(self._value(payload, 'content', 'text', default='')).strip()
            return {**base, 'event_type': 'chat', 'text': content} if content else None
        if method == 'WebcastGiftMessage':
            gift = payload.get('gift') if isinstance(payload.get('gift'), Mapping) else {}
            name = self._value(gift, 'name', 'gift_name', default='礼物')
            count = self._value(payload, 'repeat_count', 'combo_count', 'count', default=1)
            try: count = max(1, int(count))
            except (TypeError, ValueError): count = 1
            return {**base, 'event_type': 'gift', 'gift_name': str(name), 'gift_count': count, 'text': str(name)}
        if method == 'WebcastLikeMessage':
            return {**base, 'event_type': 'like', 'text': '点赞'}
        if method == 'WebcastMemberMessage':
            # Member-arrival messages are ordinary joins, never paid memberships.
            return {**base, 'event_type': 'join', 'text': '进入直播间'}
        if method == 'WebcastFansclubMessage':
            return {**base, 'event_type': 'fan_club_join', 'membership_kind': 'fan_club', 'text': '加入粉丝团'}
        # Social messages can represent follow or share; do not guess the action.
        return None


_ADAPTERS: dict[str, PlatformAdapter] = {'simulator': SimulatorAdapter(), 'douyin': DouyinAdapter()}



def get_adapter(platform: str) -> PlatformAdapter:
    try:
        return _ADAPTERS[platform.strip().casefold()]
    except KeyError as exc:
        raise AdapterNotFound(platform) from exc


def register_adapter(adapter: PlatformAdapter) -> None:
    """Register a platform adapter during application setup or in tests."""
    key = adapter.platform.strip().casefold()
    if not key:
        raise ValueError("Adapter platform name cannot be empty")
    if key in _ADAPTERS:
        raise ValueError(f"Adapter already registered: {key}")
    _ADAPTERS[key] = adapter
