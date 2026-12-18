import unittest

from app.ai_intent import normalize_decision


class AIIntentNormalizationTests(unittest.TestCase):
    def test_accepts_only_known_candidate(self):
        result = normalize_decision(
            {"intent": "greeting", "confidence": 0.91, "asset_id": "asset-1",
             "response_text": "欢迎", "keywords": ["你好"]},
            {"asset-1"}, 0.72,
        )
        self.assertEqual(result["asset_id"], "asset-1")
        self.assertEqual(result["intent"], "greeting")

    def test_rejects_unknown_asset_id(self):
        result = normalize_decision(
            {"intent": "greeting", "confidence": 0.99, "asset_id": "not-in-library"},
            {"asset-1"}, 0.72,
        )
        self.assertIsNone(result["asset_id"])

    def test_rejects_low_confidence(self):
        result = normalize_decision(
            {"intent": "question", "confidence": 0.3, "asset_id": "asset-1"},
            {"asset-1"}, 0.72,
        )
        self.assertIsNone(result["asset_id"])

    def test_rejects_unknown_intent(self):
        result = normalize_decision(
            {"intent": "run_shell", "confidence": 1, "asset_id": "asset-1"},
            {"asset-1"}, 0.1,
        )
        self.assertEqual(result["intent"], "ignore")
        self.assertIsNone(result["asset_id"])


if __name__ == "__main__":
    unittest.main()
