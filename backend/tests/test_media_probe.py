import unittest

from app.media_probe import (MediaProbeError, parse_frame_rate, parse_probe_output,
                             validate_asset_type)


class FrameRateTests(unittest.TestCase):
    def test_fractional_frame_rate(self):
        self.assertEqual(parse_frame_rate("30000/1001"), 29.97)

    def test_invalid_or_zero_frame_rate(self):
        self.assertIsNone(parse_frame_rate("0/0"))
        self.assertIsNone(parse_frame_rate("N/A"))
        self.assertIsNone(parse_frame_rate(None))


class ProbeOutputTests(unittest.TestCase):
    def test_extracts_video_and_audio_metadata(self):
        payload = {
            "format": {"duration": "125.432"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920,
                 "height": 1080, "avg_frame_rate": "25/1"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        }
        result = parse_probe_output(payload, 123456)
        self.assertEqual(result["duration"], 125.432)
        self.assertEqual(result["width"], 1920)
        self.assertEqual(result["height"], 1080)
        self.assertEqual(result["fps"], 25.0)
        self.assertEqual(result["video_codec"], "h264")
        self.assertEqual(result["audio_codec"], "aac")
        self.assertTrue(result["has_audio"])
        self.assertEqual(result["size_bytes"], 123456)

    def test_accepts_video_without_audio(self):
        payload = {"format": {"duration": "10"}, "streams": [
            {"codec_type": "video", "codec_name": "vp9", "width": 640,
             "height": 360, "r_frame_rate": "30/1"}
        ]}
        result = parse_probe_output(payload, 100)
        self.assertFalse(result["has_audio"])
        self.assertIsNone(result["audio_codec"])
        self.assertEqual(result["fps"], 30.0)

    def test_rejects_file_without_video_stream(self):
        with self.assertRaises(MediaProbeError):
            parse_probe_output({"streams": [{"codec_type": "audio"}]}, 10)

    def test_rejects_invalid_duration(self):
        payload = {"format": {"duration": "0"}, "streams": [
            {"codec_type": "video", "width": 10, "height": 10}
        ]}
        with self.assertRaises(MediaProbeError):
            parse_probe_output(payload, 10)

    def test_rejects_missing_dimensions(self):
        payload = {"format": {"duration": "10"}, "streams": [
            {"codec_type": "video"}
        ]}
        with self.assertRaises(MediaProbeError):
            parse_probe_output(payload, 10)

    def test_song_requires_embedded_audio(self):
        with self.assertRaises(MediaProbeError):
            validate_asset_type("song", {"has_audio": False})

    def test_silent_standby_is_allowed(self):
        validate_asset_type("standby", {"has_audio": False})


if __name__ == "__main__":
    unittest.main()
