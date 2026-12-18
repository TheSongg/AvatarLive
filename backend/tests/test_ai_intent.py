import pytest

from app.ai_intent import normalize_decision


def test_normalize_decision_accepts_only_known_candidate():
    result = normalize_decision(
        {"intent": "greeting", "confidence": 0.91, "asset_id": "asset-1",
         "response_text": "欢迎", "keywords": ["你好"]},
        {"asset-1"}, 0.72,
    )
    assert result["asset_id"] == "asset-1"
    assert result["intent"] == "greeting"


def test_normalize_decision_rejects_unknown_asset_id():
    result = normalize_decision(
        {"intent": "greeting", "confidence": 0.99, "asset_id": "not-in-library"},
        {"asset-1"}, 0.72,
    )
    assert result["asset_id"] is None


def test_normalize_decision_rejects_low_confidence():
    result = normalize_decision(
        {"intent": "question", "confidence": 0.3, "asset_id": "asset-1"},
        {"asset-1"}, 0.72,
    )
    assert result["asset_id"] is None


def test_normalize_decision_rejects_song_intent_enum_injection():
    result = normalize_decision(
        {"intent": "run_shell", "confidence": 1, "asset_id": "asset-1"},
        {"asset-1"}, 0.1,
    )
    assert result["intent"] == "ignore"
    assert result["asset_id"] is None
