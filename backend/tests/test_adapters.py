import unittest

from app.adapters import AdapterNotFound, SimulatorAdapter, get_adapter


class SimulatorAdapterTests(unittest.TestCase):
    def test_normalizes_platform_and_supplies_event_id(self):
        normalized = SimulatorAdapter().normalize({
            "event_type": "gift", "gift_name": "Rocket", "amount": 100,
        })
        self.assertEqual(normalized["platform"], "simulator")
        self.assertTrue(normalized["event_id"])
        self.assertEqual(normalized["gift_name"], "Rocket")
        self.assertEqual(normalized["payload"], {})

    def test_preserves_event_id_and_payload(self):
        normalized = SimulatorAdapter().normalize({
            "event_id": "demo-123", "event_type": "membership",
            "membership_kind": "paid", "payload": {"source": "test"},
        })
        self.assertEqual(normalized["event_id"], "demo-123")
        self.assertEqual(normalized["payload"], {"source": "test"})

    def test_registry_resolves_simulator_case_insensitively(self):
        self.assertIsInstance(get_adapter("SIMULATOR"), SimulatorAdapter)

    def test_unknown_platform_has_no_implicit_fallback(self):
        with self.assertRaises(AdapterNotFound):
            get_adapter("douyin")


if __name__ == "__main__":
    unittest.main()
