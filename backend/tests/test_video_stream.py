import unittest

from app.main import parse_byte_range


class ByteRangeTests(unittest.TestCase):
    def test_full_request_has_no_range(self):
        self.assertIsNone(parse_byte_range(None, 100))

    def test_closed_range(self):
        self.assertEqual(parse_byte_range("bytes=10-19", 100), (10, 19))

    def test_open_ended_range(self):
        self.assertEqual(parse_byte_range("bytes=90-", 100), (90, 99))

    def test_suffix_range(self):
        self.assertEqual(parse_byte_range("bytes=-10", 100), (90, 99))

    def test_clamps_end_to_file_size(self):
        self.assertEqual(parse_byte_range("bytes=90-120", 100), (90, 99))

    def test_rejects_multiple_or_unsatisfiable_ranges(self):
        for value in ("bytes=1-2,4-5", "bytes=100-", "bytes=-0", "items=1-2"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_byte_range(value, 100)


if __name__ == "__main__":
    unittest.main()
