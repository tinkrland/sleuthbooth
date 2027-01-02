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
