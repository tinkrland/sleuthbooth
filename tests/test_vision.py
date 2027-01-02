"""one vision helper, the free provider first, and an honest refusal when neither key exists."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from recon import vision


NO_KEYS = {
    "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "",
    "MISTRAL_API_KEY": "", "MISTRAL_API_KEY_2": "",
    "VISION_BASE_URL": "", "VISION_API_KEY": "", "VISION_API_KEY_2": "",
    "NEBIUS_API_KEY": "", "NEBIUS_STATIC_KEY_ID": "", "NEBIUS_STATIC_KEY_SECRET": "",
    "SLEUTH_VISION_MODEL": "",
    "BACKBOARD_TOKEN": "", "SLEUTH_BACKBOARD_PROVIDER": "", "SLEUTH_BACKBOARD_MODEL": "",
}


def env(**overrides) -> dict:
    """a clean world, then the keys this test means to have."""
    return {**NO_KEYS, **overrides}


def _gemini_payload(text: str = "1:43am · @sophia_02 · 14/06/2021") -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


class TestProviderChoice(unittest.TestCase):
    def test_gemini_wins_because_it_is_free(self):
        with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g", NEBIUS_API_KEY="n"), clear=False):
            state = vision.configured()
        self.assertEqual(state["provider"], "gemini")
        self.assertEqual(state["model"], vision.DEFAULT_GEMINI_MODEL)

    def test_mistral_is_used_when_gemini_is_absent(self):
        with mock.patch.dict(os.environ, env(MISTRAL_API_KEY="m"), clear=False):
            state = vision.configured()
        self.assertEqual(state["provider"], "mistral")
        self.assertEqual(state["base"], "https://api.mistral.ai/v1")
        self.assertEqual(state["model"], vision.DEFAULT_MISTRAL_MODEL)

    def test_gemini_still_wins_over_mistral(self):
        with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g", MISTRAL_API_KEY="m"), clear=False):
            self.assertEqual(vision.configured()["provider"], "gemini")

    def test_nebius_is_the_fallback(self):
        with mock.patch.dict(os.environ, env(NEBIUS_API_KEY="n"), clear=False):
            self.assertEqual(vision.configured()["provider"], "nebius")

    def test_the_model_is_overridable(self):
        with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g", SLEUTH_VISION_MODEL="gemini-3-flash"),
                             clear=False):
            self.assertEqual(vision.configured()["model"], "gemini-3-flash")

    def test_no_key_names_the_variable_instead_of_guessing(self):
        with mock.patch.dict(os.environ, env(), clear=False):
            state = vision.configured()
            result = vision.read_image(__file__)
        self.assertIsNone(state["provider"])
        self.assertFalse(result["read"])
        self.assertIn("GEMINI_API_KEY", result["why"])


class TestFreeAlternatives(unittest.TestCase):
    """a google project without a free tier is a billing fact, not a dead end."""

    def test_any_openai_compatible_free_provider_can_be_configured(self):
        groq = env(VISION_BASE_URL="https://api.groq.com/openai/v1", VISION_API_KEY="gsk",
                   SLEUTH_VISION_MODEL="llama-4-scout")
        with mock.patch.dict(os.environ, groq, clear=False):
            state = vision.configured()
        self.assertEqual(state["provider"], "openai")
        self.assertEqual(state["model"], "llama-4-scout")

    def test_the_generic_provider_speaks_chat_completions(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"x")
            path = fh.name
        groq = env(VISION_BASE_URL="https://api.groq.com/openai/v1", VISION_API_KEY="gsk",
                   SLEUTH_VISION_MODEL="llama-4-scout")
        try:
            with mock.patch.dict(os.environ, groq, clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.return_value.__enter__.return_value = mock.MagicMock()
                    with mock.patch("json.load", return_value={"choices": [{"message": {"content": "1:43am"}}]}):
                        result = vision.read_image(path)
            self.assertTrue(result["read"])
            self.assertEqual(result["provider"], "openai")
            self.assertEqual(result["text"], "1:43am")
            request = opened.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer gsk")
        finally:
            os.unlink(path)

    def test_a_free_tier_403_says_what_to_do_instead(self):
        import io
        import urllib.error

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"x")
            path = fh.name
        body = io.BytesIO(b'{"error": {"code": 403, "message": "The Gemini API free tier is not available for this project."}}')
        try:
            with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g"), clear=False):
                with mock.patch("urllib.request.urlopen",
                                side_effect=urllib.error.HTTPError("u", 403, "forbidden", {}, body)):
                    result = vision.read_image(path)
            self.assertFalse(result["read"])
            self.assertIn("VISION_BASE_URL", result["why"])
        finally:
            os.unlink(path)


class TestFallthrough(unittest.TestCase):
    """a key that authenticates but has no credit must not cost the read."""

    def _image(self) -> str:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"fake png bytes")
            return fh.name

    def test_a_billing_refusal_falls_through_to_the_next_provider(self):
        import io
        import urllib.error

        path = self._image()
        dead = io.BytesIO(b'{"error": {"code": 402, "message": "You need a subscription to access this API."}}')
        try:
            both = env(GEMINI_API_KEY="g", MISTRAL_API_KEY="m")
            with mock.patch.dict(os.environ, both, clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.side_effect = [
                        urllib.error.HTTPError("u", 402, "payment", {}, dead),
                        mock.MagicMock(),
                    ]
                    with mock.patch("json.load", return_value={"choices": [{"message": {"content": "1:43am"}}]}):
                        result = vision.read_image(path)
            self.assertTrue(result["read"])
            self.assertEqual(result["provider"], "mistral")
            self.assertEqual(result["text"], "1:43am")
            self.assertTrue(result["skipped"][0].startswith("gemini 402"))
            self.assertIn("VISION_BASE_URL", result["skipped"][0])
        finally:
            os.unlink(path)

    def test_when_every_route_refuses_the_reason_names_them_all(self):
        import io
        import urllib.error

        path = self._image()
        try:
            both = env(GEMINI_API_KEY="g", MISTRAL_API_KEY="m")
            with mock.patch.dict(os.environ, both, clear=False):
                with mock.patch("urllib.request.urlopen", side_effect=[
                        urllib.error.HTTPError("u", 403, "forbidden", {},
                                               io.BytesIO(b'{"error":{"message":"free tier"}}')),
                        urllib.error.HTTPError("u", 402, "payment", {},
                                               io.BytesIO(b'{"error":{"message":"subscription"}}'))]):
                    result = vision.read_image(path)
            self.assertFalse(result["read"])
            self.assertEqual(result["tried"], ["gemini", "mistral"])
            self.assertIn("gemini 403", result["why"])
            self.assertIn("mistral 402", result["why"])
        finally:
            os.unlink(path)

    def test_the_probe_reports_which_route_answered(self):
        with mock.patch.dict(os.environ, env(MISTRAL_API_KEY="m"), clear=False):
            with mock.patch.object(vision, "_chat", return_value="ok"):
                result = vision.probe()
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "mistral")

    def test_the_probe_says_refused_when_nothing_can_read(self):
        with mock.patch.dict(os.environ, env(), clear=False):
            result = vision.probe()
        self.assertFalse(result["ok"])
        self.assertIn("GEMINI_API_KEY", result["why"])

    def test_a_resaved_key_is_read_from_the_suffixed_variable(self):
        with mock.patch.dict(os.environ, env(MISTRAL_API_KEY_2="m2"), clear=False):
            self.assertEqual(vision.configured()["provider"], "mistral")
        with mock.patch.dict(os.environ, env(VISION_BASE_URL="https://api.groq.com/openai/v1",
                                             VISION_API_KEY_2="gsk"), clear=False):
            self.assertEqual(vision.configured()["provider"], "openai")

    def test_backboard_sits_between_mistral_and_the_generic_provider(self):
        with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g", MISTRAL_API_KEY="m", BACKBOARD_TOKEN="b",
                                            VISION_BASE_URL="http://x", VISION_API_KEY="k",
                                            NEBIUS_API_KEY="n"), clear=False):
            self.assertEqual([r["provider"] for r in vision.routes()],
                             ["gemini", "mistral", "backboard", "openai", "nebius"])

    def test_the_routes_are_ordered_cheapest_first(self):
        with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g", MISTRAL_API_KEY="m", NEBIUS_API_KEY="n",
                                             VISION_BASE_URL="https://api.groq.com/openai/v1",
                                             VISION_API_KEY="k"), clear=False):
            self.assertEqual([r["provider"] for r in vision.routes()],
                             ["gemini", "mistral", "openai", "nebius"])


class TestReads(unittest.TestCase):
    def _image(self) -> str:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"fake png bytes")
            return fh.name

    def test_a_gemini_read_returns_text_and_says_who_read_it(self):
        path = self._image()
        try:
            with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g"), clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.return_value.__enter__.return_value = mock.MagicMock()
                    with mock.patch("json.load", return_value=_gemini_payload()):
                        result = vision.read_image(path)
            self.assertTrue(result["read"])
            self.assertEqual(result["provider"], "gemini")
            self.assertIn("@sophia_02", result["text"])
            request = opened.call_args.args[0]
            self.assertIn("models/gemini-2.5-flash:generateContent", request.full_url)
            self.assertEqual(request.get_header("X-goog-api-key"), "g")
        finally:
            os.unlink(path)

    def test_a_nebius_read_uses_the_openai_shape(self):
        path = self._image()
        try:
            with mock.patch.dict(os.environ, env(NEBIUS_API_KEY="n"), clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.return_value.__enter__.return_value = mock.MagicMock()
                    with mock.patch("json.load", return_value={"choices": [{"message": {"content": " text "}}]}):
                        result = vision.read_image(path)
            self.assertTrue(result["read"])
            self.assertEqual(result["provider"], "nebius")
            self.assertEqual(result["text"], "text")
        finally:
            os.unlink(path)

    def test_an_http_error_is_a_reason_not_a_crash(self):
        path = self._image()
        try:
            import urllib.error

            with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g"), clear=False):
                with mock.patch("urllib.request.urlopen",
                                side_effect=urllib.error.HTTPError("u", 429, "quota", {}, None)):
                    result = vision.read_image(path)
            self.assertFalse(result["read"])
            self.assertIn("429", result["why"])
        finally:
            os.unlink(path)

    def test_a_missing_file_never_reaches_the_network(self):
        with mock.patch("urllib.request.urlopen") as opened:
            result = vision.read_image("/nope/missing.png")
        self.assertFalse(result["read"])
        self.assertFalse(opened.called)


class TestConsumers(unittest.TestCase):
    def test_caller_evidence_uses_the_shared_helper(self):
        from recon.sources import evidence

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"x")
            path = fh.name
        try:
            with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g"), clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.return_value.__enter__.return_value = mock.MagicMock()
                    with mock.patch("json.load", return_value=_gemini_payload("hello")):
                        from recon.signals import Docket

                        sig = evidence.file_evidence(Docket("tyler"), "she sent this", path=path)
            self.assertTrue(sig.observed["attachment"]["read"]["read"])
            self.assertEqual(sig.observed["attachment"]["read"]["provider"], "gemini")
            self.assertIn("vision model", sig.note)
        finally:
            os.unlink(path)

    def test_the_avatar_worker_takes_the_free_provider(self):
        from engine.workers import vision as worker

        with mock.patch("recon.net.fetch_bytes", return_value=(b"img", "image/png")):
            with mock.patch.dict(os.environ, env(GEMINI_API_KEY="g"), clear=False):
                with mock.patch("recon.vision.complete",
                                return_value={"read": True, "provider": "gemini",
                                              "text": json.dumps({"tags": ["gym mirror selfie"], "cliche_score": 71})}):
                    result = worker.tag_avatar("https://cdn.example/a.jpg")
        self.assertEqual(result["tags"], ["gym mirror selfie"])
        self.assertEqual(result["cliche_score"], 71)
        self.assertEqual(result["provider"], "gemini")


if __name__ == "__main__":
    unittest.main()
