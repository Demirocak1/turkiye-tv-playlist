import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from iptv import maintain, probe


URL = "https://tv.example/live.m3u8"
BACKUP = "https://backup.example/live.m3u8?app=web"
REFERENCE = "https://tv.example/watch"
CHANNEL = {
    "id": "test", "name": "Çocuk", "group": "Çocuk", "official": REFERENCE, "notes": "",
    "candidates": [{"url": URL, "evidence": REFERENCE}, {"url": BACKUP, "evidence": REFERENCE}],
}
MEDIA = b"#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nmedia.ts\n"


class ProbeTests(unittest.TestCase):
    def test_expiring_playlist_is_not_a_candidate(self):
        self.assertFalse(probe.stable_url(URL + "?token=123"))
        self.assertFalse(probe.stable_url(URL.replace("https:", "http:")))
        self.assertTrue(probe.stable_url(BACKUP))

    def test_http_success_without_manifest_does_not_pass(self):
        with patch.object(probe, "fetch", return_value=(b"<html>not HLS</html>", URL, 200)):
            self.assertEqual(probe.validate(URL)["status"], "invalid-manifest")

    def test_media_http_error_does_not_pass(self):
        denied = probe.ProbeError("authentication-required", "media segment returned HTTP 401")
        with patch.object(probe, "fetch", side_effect=[(MEDIA, URL, 200), denied]):
            self.assertEqual(probe.validate(URL)["status"], "authentication-required")

    def test_encrypted_and_ended_profiles_are_rejected(self):
        for raw, status in (
            (MEDIA + b"#EXT-X-KEY:METHOD=SAMPLE-AES,URI=\"secret\"\n", "encrypted-hls"),
            (MEDIA + b"#EXT-X-ENDLIST\n", "not-live"),
        ):
            with self.subTest(status=status), self.assertRaises(probe.ProbeError) as raised:
                probe.manifest(raw)
            self.assertEqual(raised.exception.status, status)

    def test_missing_audio_decode_does_not_pass(self):
        streams = [
            {"index": 0, "codec_name": "h264", "pix_fmt": "yuv420p", "height": 720, "width": 1280},
            {"index": 1, "codec_name": "aac", "channels": 2},
        ]
        inspected = subprocess.CompletedProcess("ffprobe", 0, json.dumps({"streams": streams}).encode(), b"")
        played = subprocess.CompletedProcess("ffmpeg", 0, b"frame=75\nout_time_us=3000000", b"")
        with patch.object(probe, "inspect_hls", return_value=(URL, {"segments_checked": 2})), patch.object(
            probe, "ff", side_effect=[inspected, played],
        ):
            self.assertEqual(probe.validate(URL)["status"], "ffmpeg-short-decode")


class PublicationTests(unittest.TestCase):
    def test_catalogue_and_utf8_m3u(self):
        channels = {entry["id"]: entry for entry in maintain.load_catalog(maintain.ROOT / "channels.json")}
        self.assertIn("beyaz-tv", channels)
        self.assertIn("trt-kurdi", channels)
        self.assertNotIn("atv-avrupa", channels)
        self.assertEqual(channels["bein-sports-haber"]["candidates"], [])
        m3u = maintain.playlist([CHANNEL], {"test": {"url": URL}})
        self.assertEqual(m3u.splitlines()[0], "#EXTM3U")
        self.assertIn('group-title="Çocuk"', m3u)
        self.assertEqual(m3u.splitlines().count(URL), 1)

    @patch.object(maintain, "validate")
    def test_nl_verified_fallback_replaces_broken_url(self, validate):
        validate.side_effect = [{"status": "access-denied"}, {"status": "validated"}]
        selected, _, report = maintain.assess(CHANNEL, {"url": URL}, {}, [URL, BACKUP], False)
        self.assertEqual((selected, report["status"]), (BACKUP, "validated"))

    @patch.object(maintain, "validate")
    def test_runner_only_fallback_retains_old_url(self, validate):
        validate.side_effect = [{"status": "access-denied"}, {"status": "validated"}]
        selected, _, report = maintain.assess(CHANNEL, {"url": URL}, {}, [URL], False)
        self.assertEqual((selected, report["status"]), (URL, "retained-last-known"))

    @patch.object(maintain, "validate", return_value={"status": "validated"})
    def test_preferred_quality_replaces_old_link_after_dutch_validation(self, validate):
        channel = {**CHANNEL, "preferred_url": BACKUP}
        prior = {"url": URL}
        baseline = {"url": URL}
        runner_choice, _, _ = maintain.assess(channel, prior, baseline, [URL], False)
        local_choice, verified, report = maintain.assess(channel, prior, baseline, [URL], True)
        self.assertEqual(runner_choice, URL)
        self.assertEqual(local_choice, BACKUP)
        self.assertIn(BACKUP, verified)
        self.assertEqual(report["baseline"], "eligible-url-not-selected")

    @patch.object(maintain, "validate")
    def test_short_live_sample_gets_a_second_full_check(self, validate):
        channel = {**CHANNEL, "candidates": CHANNEL["candidates"][:1]}
        validate.side_effect = [{"status": "ffmpeg-short-decode"}, {"status": "validated"}]
        selected, _, report = maintain.assess(channel, {}, {}, [], True)
        self.assertEqual(selected, URL)
        self.assertEqual(report["attempts"][0]["initial_status"], "ffmpeg-short-decode")
        self.assertEqual(validate.call_count, 2)

    @patch.object(maintain, "validate", return_value={"status": "validated"})
    def test_decodable_holding_screen_stays_off_playlist(self, validate):
        channel = {**CHANNEL, "programme_unverified": True}
        selected, verified, report = maintain.assess(channel, {}, {}, [], True)
        self.assertIsNone(selected)
        self.assertEqual(verified, [])
        self.assertEqual(report["status"], "awaiting-programme-check")

    @patch.object(maintain, "validate", return_value={"status": "access-denied"})
    def test_failed_checks_preserve_m3u_bytes(self, validate):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            maintain.write_json(root / "channels.json", [CHANNEL])
            selections = {"test": {"url": URL}}
            state = {"selections": selections, "netherlands_verified": {"test": [URL]}}
            maintain.write_json(root / "state.json", state)
            path = root / "public" / "turkiye-tv.m3u"
            maintain.atomic_write(path, maintain.playlist([CHANNEL], selections))
            before = path.read_bytes()
            self.assertEqual(maintain.run(root, False, None), 0)
            self.assertEqual(path.read_bytes(), before)

    def test_baseline_requires_exact_approved_source(self):
        unapproved = maintain.preferred_baseline([CHANNEL], {"cocuk": "https://random.example/test.m3u8"})
        self.assertEqual(unapproved, {"test": {"status": "unverified"}})
        approved = maintain.preferred_baseline([CHANNEL], {"cocuk": URL})
        self.assertEqual(approved["test"]["url"], URL)


if __name__ == "__main__":
    unittest.main()
