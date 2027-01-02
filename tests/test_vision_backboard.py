"""one gateway over many providers, and the dead keys that must stop costing a request each."""

from __future__ import annotations

import io
import json
import unittest
from unittest import mock

from recon import ocr, vision

BODY = {"content": "THE WALL IS REAL", "thread_id": "t1", "status": "ok"}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestBackboardRoute(unittest.TestCase):
    def test_the_token_puts_backboard_in_the_chain(self):
        with mock.patch.dict("os.environ", {"BACKBOARD_TOKEN": "tok"}, clear=False):
            providers = [r["provider"] for r in vision.routes()]
        self.assertIn("backboard", providers)

    def test_the_image_goes_as_a_real_file_part_with_provider_and_model(self):
        captured = {}

        def fake_urlopen(req, timeout=60):
            captured["url"] = req.full_url
            captured["body"] = req.data
            captured["headers"] = dict(req.headers)
            return FakeResponse(json.dumps(BODY).encode())

        state = {"provider": "backboard", "base": vision.BACKBOARD_BASE, "llm": "anthropic",
                 "model": "claude-haiku-4-5-20251001"}
        with mock.patch.dict("os.environ", {"BACKBOARD_TOKEN": "tok"}, clear=False), \
             mock.patch.object(vision.urllib.request, "urlopen", fake_urlopen):
            text = vision._backboard(state, "aGVsbG8=", "image/png", "transcribe", 30)

        self.assertEqual(text, "THE WALL IS REAL")
        self.assertTrue(captured["url"].endswith("/threads/messages"))
        body = captured["body"]
        self.assertIn(b'name="content"', body)
        self.assertIn(b"transcribe", body)
        self.assertIn(b'name="llm_provider"', body)
        self.assertIn(b"claude-haiku-4-5-20251001", body)
        self.assertIn(b'filename="image.png"', body)
        self.assertIn(b"hello", body)  # base64 decoded back to the raw bytes
        self.assertEqual({k.lower(): v for k, v in captured["headers"].items()}.get("x-api-key"), "tok")


class TestDeadKeysAreNotRetried(unittest.TestCase):
    def setUp(self):
        vision._DEAD.clear()

    def tearDown(self):
        vision._DEAD.clear()

    def test_a_billing_refusal_is_remembered_and_skipped_next_time(self):
        calls = []

        def boom(state, encoded, mime, prompt, timeout):
            calls.append(state["provider"])
            raise __import__("urllib.error", fromlist=["HTTPError"]).HTTPError(
                "u", 403, "no credit", {}, io.BytesIO(b"{}"))

        with mock.patch.object(vision, "_dispatch", side_effect=boom), vision.session():
            first = vision.complete(b"x", "image/png", "p")
            second = vision.complete(b"x", "image/png", "p")
            dead_inside = vision.dead()

        self.assertFalse(first["read"])
        self.assertFalse(second["read"])
        self.assertIn("403", first["why"])
        self.assertIn("skipped", second["why"])
        self.assertEqual(len(calls), 3)  # each provider once, then the dead ones are skipped
        self.assertEqual(dead_inside.get("gemini"), "403")


class TestThePreambleIsNotEvidence(unittest.TestCase):
    def test_a_leading_meta_sentence_is_dropped(self):
        self.assertEqual(ocr._clean("Based on the image, here is the transcription: HELLO"), "HELLO")

    def test_real_text_that_contains_a_colon_survives(self):
        self.assertEqual(ocr._clean("HELLO: THE WALL"), "HELLO: THE WALL")

    def test_no_text_is_still_empty(self):
        self.assertEqual(ocr._clean("NO_TEXT"), "")
