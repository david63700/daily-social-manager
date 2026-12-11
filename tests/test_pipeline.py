import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]

# The build module imports llama_cpp at module load; generation is not required for these renderer tests.
sys.modules.setdefault("llama_cpp", types.SimpleNamespace(Llama=object))
spec = importlib.util.spec_from_file_location("build_module", ROOT / "src" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

class PipelineTests(unittest.TestCase):
    def test_slide_renderer_does_not_reference_body_before_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "slide.jpg"
            build.make_slide({"headline": "TEST", "body_hi": "यह एक परीक्षण है"}, 0, 4,
                {"video_width": 1080, "video_height": 1920, "slide_brand_line": "TEST"}, target)
            self.assertTrue(target.exists())
            from PIL import Image
            with Image.open(target) as im:
                self.assertEqual(im.size, (1080, 1920))

    def test_topic_bank_has_unique_nonempty_topics(self):
        topics = json.loads((ROOT / "topics/english_lessons.json").read_text())
        names = [x["topic"].strip() for x in topics]
        self.assertGreaterEqual(len(names), 30)
        self.assertEqual(len(names), len(set(names)))

    def test_two_daily_slots_select_distinct_topics(self):
        topics = json.loads((ROOT / "topics/english_lessons.json").read_text())
        first = build.pick_topic(topics, 1)
        second = build.pick_topic(topics, 2)
        self.assertNotEqual(first[0], second[0])
        self.assertNotEqual(first[1]["topic"], second[1]["topic"])
        self.assertEqual(first[2], second[2])

    def test_config_voice_exists_in_catalogue_evidence(self):
        config = json.loads((ROOT / "config.json").read_text())
        self.assertEqual(config["voice_model"], "hi_IN-rohan-medium")


    def test_ffmpeg_segment_is_valid_1080x1920_mp4(self):
        import subprocess
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            frame = tmp / "frame.jpg"
            audio = tmp / "tone.wav"
            video = tmp / "segment.mp4"
            Image.new("RGB", (1080, 1920), (20, 30, 40)).save(frame)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(audio)], check=True)
            build.make_segment(frame, audio, video, {"video_width": 1080, "video_height": 1920, "fps": 30, "video_preset": "ultrafast", "video_crf": 30})
            probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,codec_name", "-of", "json", str(video)], text=True)
            stream = json.loads(probe)["streams"][0]
            self.assertEqual((stream["width"], stream["height"]), (1080, 1920))
            self.assertEqual(stream["codec_name"], "h264")

    def test_workflow_contains_daily_schedule_and_verified_receipts(self):
        import yaml
        workflow = yaml.load((ROOT / ".github/workflows/daily.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual([x["cron"] for x in workflow["on"]["schedule"]], ["0 8 * * *", "0 14 * * *"])
        text = (ROOT / ".github/workflows/daily.yml").read_text()
        self.assertIn("youtube-receipt", text)
        self.assertIn("instagram-receipt", text)
        self.assertIn("post-${SLOT}.json", text)
        self.assertIn("git add -A data", text)


    def test_instagram_publish_waits_for_processing_and_permalink(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ig", ROOT / "src/publish_instagram.py")
        ig = importlib.util.module_from_spec(spec); spec.loader.exec_module(ig)
        class Resp:
            def __init__(self, payload=None, headers=None, status=200):
                self.payload = payload or {}; self.headers = headers or {}; self.status_code = status
            def raise_for_status(self):
                if self.status_code >= 400: raise RuntimeError("HTTP error")
            def json(self): return self.payload
        with patch.object(ig.requests, "head", return_value=Resp(headers={"Content-Type": "video/mp4"})), \
             patch.object(ig.requests, "post", side_effect=[Resp({"id": "container"}), Resp({"id": "media123"})]), \
             patch.object(ig.requests, "get", side_effect=[Resp({"status_code": "FINISHED"}), Resp({"id": "media123", "permalink": "https://www.instagram.com/reel/example/", "media_type": "VIDEO"})]), \
             patch.object(ig.time, "sleep"):
            result = ig.publish_reel("token", "user", "vXX.X", "https://example.test/video.mp4", "https://example.test/cover.jpg", "caption")
        self.assertEqual(result["id"], "media123")
        self.assertTrue(result["permalink"].endswith("/"))

    def test_youtube_verification_accepts_processed_video(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("yt", ROOT / "src/publish_youtube.py")
        yt = importlib.util.module_from_spec(spec); spec.loader.exec_module(yt)
        session = Mock()
        response = Mock(); response.json.return_value = {"items": [{"id": "abc", "status": {"uploadStatus": "processed"}, "processingDetails": {"processingStatus": "succeeded"}}]}
        response.raise_for_status.return_value = None
        session.get.return_value = response
        result = yt.verify_video(session, "abc", timeout_seconds=1)
        self.assertEqual(result["id"], "abc")

    def test_youtube_verification_rejects_missing_video(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("yt2", ROOT / "src/publish_youtube.py")
        yt = importlib.util.module_from_spec(spec); spec.loader.exec_module(yt)
        session = Mock(); response = Mock(); response.json.return_value = {"items": []}; response.raise_for_status.return_value = None
        session.get.return_value = response
        with self.assertRaises(RuntimeError): yt.verify_video(session, "missing", timeout_seconds=1)

if __name__ == "__main__":
    unittest.main()
