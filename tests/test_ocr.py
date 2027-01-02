"""the words in the picture are the evidence, so the transcription route and its refusals are pinned."""

from __future__ import annotations

import unittest
from unittest import mock

from recon import ocr
from recon.sources import instagram
from recon.signals import Docket

POSTS = [
    {"timestamp": "2027-01-01T22:10:00Z", "caption": "", "displayUrl": "https://cdn.example/a.jpg",
     "type": "Image", "likesCount": 12},
    {"timestamp": "2027-01-01T21:00:00Z", "caption": "lol", "displayUrl": "https://cdn.example/b.jpg",
     "type": "Image", "likesCount": 3},
]


class TestTranscribe(unittest.TestCase):
    def test_no_text_is_empty_not_the_word_no_text(self):
        self.assertEqual(ocr._clean("NO_TEXT"), "")
        self.assertEqual(ocr._clean("NO_TEXT because nothing"), "")
        self.assertEqual(ocr._clean("  THE  WALL \n is real "), "THE WALL is real")

    def test_a_real_read_keeps_the_provider_that_answered(self):
        with mock.patch.object(ocr, "tesseract", return_value=None), \
             mock.patch.object(ocr.vision, "complete",
                              return_value={"read": True, "provider": "mistral", "text": "THE WALL"}):
            out = ocr.transcribe(b"jpg", "image/jpeg")
        self.assertEqual((out["text"], out["route"], out["refusal"]), ("THE WALL", "mistral", None))

    def test_the_prompt_asks_for_transcription_only(self):
        self.assertIn("verbatim", ocr.PROMPT)
        self.assertIn("NO_TEXT", ocr.PROMPT)
        self.assertNotIn("describe", ocr.PROMPT.lower())

    def test_the_vision_chain_is_the_fallback_and_its_refusal_is_kept(self):
        with mock.patch.object(ocr, "tesseract", return_value=None), \
             mock.patch.object(ocr.vision, "complete",
                              return_value={"read": False, "why": "gemini 403 | mistral 401"}):
            out = ocr.transcribe(b"jpg", "image/jpeg")
        self.assertEqual(out["text"], "")
        self.assertEqual(out["refusal"], "gemini 403 | mistral 401")

    def test_no_route_at_all_says_so_instead_of_returning_nothing(self):
        with mock.patch.object(ocr, "available",
                               return_value={"route": None, "why": "no vision key: set GEMINI_API_KEY"}):
            out = ocr.from_url("https://cdn.example/a.jpg")
        self.assertEqual(out["text"], "")
        self.assertIn("no vision key", out["refusal"])


class TestScan(unittest.TestCase):
    def test_it_reads_up_to_the_limit_and_records_what_each_one_said(self):
        with mock.patch.object(ocr, "available", return_value={"route": "gemini", "why": "chain"}), \
             mock.patch.object(ocr, "from_url",
                               side_effect=[{"text": "THE WALL IS REAL", "route": "gemini"},
                                            {"text": "", "route": None, "refusal": "no text"}]):
            out = ocr.scan(POSTS, limit=2)
        self.assertEqual(out["checked"], 2)
        self.assertEqual(out["found"], 1)
        self.assertEqual(out["texts"][0]["text"], "THE WALL IS REAL")

    def test_no_route_means_no_calls_and_a_named_reason(self):
        with mock.patch.object(ocr, "available", return_value={"route": None, "why": "no vision key"}), \
             mock.patch.object(ocr, "from_url") as call:
            out = ocr.scan(POSTS)
        call.assert_not_called()
        self.assertEqual(out["refusals"], ["no vision key"])


class TestInstagramCarriesIt(unittest.TestCase):
    def _collect(self, scan_result, posts=POSTS):
        with mock.patch.object(instagram._apify, "run", return_value=(posts, 0.01)), \
             mock.patch.object(instagram._apify, "spend", return_value="apify: 2 items"), \
             mock.patch.object(instagram.ocr, "scan", return_value=scan_result):
            d = Docket("somebody")
            instagram.collect(d, "somebody")
        return d

    def test_on_image_text_lands_on_the_post_and_on_the_signal(self):
        d = self._collect({"route": "gemini", "checked": 2, "found": 1,
                           "texts": [{"at": "2027-01-01T22:10:00Z", "url": "https://cdn.example/a.jpg",
                                      "text": "HYPERGAMY 101", "route": "gemini"}], "refusals": []})
        signal = d.of("activity")[0]
        self.assertEqual(signal.observed["media_text"], ["HYPERGAMY 101"])
        self.assertEqual(signal.observed["recent"][0]["media_text"], "HYPERGAMY 101")
        self.assertEqual(signal.observed["ocr"]["found"], 1)
        self.assertIn("on-image text: 1/2", signal.note)

    def test_no_route_is_reported_rather_than_silently_absent(self):
        d = self._collect({"route": None, "checked": 0, "found": 0, "texts": [],
                           "refusals": ["no vision key: set GEMINI_API_KEY"]})
        signal = d.of("activity")[0]
        self.assertNotIn("media_text", signal.observed)
        self.assertIn("not read", signal.note)
        self.assertIn("GEMINI_API_KEY", signal.note)


class TestTheAlarmReadsThePicture(unittest.TestCase):
    def test_a_meme_with_no_caption_still_sparks_the_indicator(self):
        from engine.analysis import threat_score

        class Fake:
            signals = [type("S", (), {"worker": "instagram", "kind": "activity", "observed": {
                "recent": [{"at": "2027-01-01T22:10:00Z", "caption": "",
                            "media_text": "andrew tate was right about hypergamy"}]}})]

        _, evidence = threat_score._consumption(Fake())
        self.assertTrue(any("hypergamy" in line for line in evidence))


class TestTesseractIsTheFreeRoute(unittest.TestCase):
    """the local binary costs nothing per image, so it is tried before any provider."""

    def test_it_is_preferred_when_the_binary_exists(self):
        with mock.patch.object(ocr, "tesseract", return_value="/usr/bin/tesseract"):
            self.assertEqual(ocr.available()["route"], "tesseract")

    def test_small_text_is_enlarged_and_greyscaled_before_reading(self):
        from PIL import Image

        with mock.patch.object(ocr, "tesseract", return_value="/usr/bin/tesseract"):
            prepared = ocr._prepare(Image.new("RGB", (400, 200), "white"))
        self.assertEqual(prepared.mode, "L")
        self.assertEqual(prepared.width, 1200)

    @unittest.skipUnless(__import__("shutil").which("tesseract"), "no tesseract binary here")
    def test_a_meme_is_read_verbatim_with_its_word_gaps(self):
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (640, 200), "white")
        ImageDraw.Draw(image).text((30, 80), "THE WALL IS REAL", fill="black")
        buffer = __import__("io").BytesIO()
        image.save(buffer, "PNG")
        out = ocr.transcribe(buffer.getvalue(), "image/png")
        self.assertEqual(out["route"], "tesseract")
        self.assertIn("THE WALL IS REAL", out["text"])


def _reel(path: str, lines: list[str], seconds: int = 3) -> bytes:
    """a real little video, so the frame cutting is tested rather than mocked."""
    import subprocess

    from PIL import Image, ImageDraw

    parts = []
    for index, line in enumerate(lines):
        frame = Image.new("RGB", (640, 360), "white")
        ImageDraw.Draw(frame).text((40, 160), line, fill="black")
        still = f"{path}_{index}.png"
        frame.save(still)
        parts.append(still)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for still in parts:
        cmd += ["-loop", "1", "-t", str(seconds), "-i", still]
    cmd += ["-filter_complex", f"concat=n={len(parts)}:v=1:a=0,fps=10", "-pix_fmt", "yuv420p", path]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return open(path, "rb").read()


@unittest.skipUnless(__import__("shutil").which("ffmpeg") and __import__("shutil").which("tesseract"),
                     "needs ffmpeg and tesseract")
class TestReelsAreReadFrameByFrame(unittest.TestCase):
    def test_a_caption_that_changes_midway_is_caught_at_both_points(self):
        raw = _reel("/tmp/_t_reel_two.mp4", ["POV: he liked her post", "she said hypergamy is real"])
        out = ocr.video_frames(raw, frames=6)
        texts = [f["text"] for f in out["frames"]]
        self.assertEqual(len(texts), 2)
        self.assertIn("POV", texts[0])
        self.assertIn("hypergamy", texts[1])
        self.assertLess(out["frames"][0]["at"], out["frames"][1]["at"])

    def test_a_caption_held_on_screen_is_one_line_not_one_per_frame(self):
        raw = _reel("/tmp/_t_reel_hold.mp4", ["THE WALL IS REAL", "THE WALL IS REAL"])
        out = ocr.video_frames(raw, frames=6)
        self.assertEqual(len(out["frames"]), 1)


class TestVideoRefusalsAreNamed(unittest.TestCase):
    def test_no_ffmpeg_says_so(self):
        def fake_which(name):
            return None if name == "ffmpeg" else "/usr/bin/tesseract"

        with mock.patch.object(ocr.shutil, "which", fake_which):
            out = ocr.video_frames(b"not a video")
        self.assertEqual(out["frames"], [])
        self.assertIn("ffmpeg", out["refusal"])

    def test_switched_off_is_not_a_silent_video(self):
        out = ocr.video_frames(b"anything", frames=0)
        self.assertIn("switched off", out["refusal"])

    def test_a_reel_with_no_video_url_is_read_as_its_still(self):
        posts = [{"at": "2027-01-01T22:00:00Z", "media_url": "https://cdn.example/still.jpg"}]
        with mock.patch.object(ocr, "available", return_value={"route": "tesseract", "why": "x"}), \
             mock.patch.object(ocr, "from_url", return_value={"text": "A STILL", "route": "tesseract"}), \
             mock.patch.object(ocr, "from_video_url") as video:
            out = ocr.scan(posts, limit=1)
        video.assert_not_called()
        self.assertEqual(out["texts"][0]["kind"], "image")

    def test_a_reel_is_read_from_the_video_not_the_thumbnail(self):
        posts = [{"at": "2027-01-01T22:00:00Z", "media_url": "https://cdn.example/still.jpg",
                  "video_url": "https://cdn.example/reel.mp4"}]
        frames = {"frames": [{"at": 0.0, "text": "FIRST"}, {"at": 3.0, "text": "SECOND"}],
                  "refusal": None}
        with mock.patch.object(ocr, "available", return_value={"route": "tesseract", "why": "x"}), \
             mock.patch.object(ocr, "from_url") as still, \
             mock.patch.object(ocr, "from_video_url", return_value=frames):
            out = ocr.scan(posts, limit=1)
        still.assert_not_called()
        self.assertEqual(out["texts"][0]["text"], "FIRST | SECOND")
        self.assertEqual(out["texts"][0]["kind"], "video")
        self.assertEqual(len(out["texts"][0]["frames"]), 2)
