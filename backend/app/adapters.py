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


_ADAPTERS: dict[str, PlatformAdapter] = {"simulator": SimulatorAdapter()}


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
