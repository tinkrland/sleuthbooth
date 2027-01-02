"""caller evidence: extracted deterministically, filed as reported, never promoted."""

from __future__ import annotations

import os
import pathlib
import tempfile
import unittest
from unittest import mock

from recon.signals import Docket
from recon.sources import evidence


class TestExtract(unittest.TestCase):
    def test_a_real_description_yields_everything_it_names(self):
        parsed = evidence.extract(
            "@sophia_02 posted a story on instagram at 1:43am on 2021-06-14, "
            "then venmo'd him 12 pounds, screenshot here https://instagram.com/p/abc123"
        )
        self.assertEqual(parsed["handles"], ["sophia_02"])
        self.assertEqual(parsed["dates"], ["2021-06-14"])
        self.assertIn("1:43am", parsed["times"])
        self.assertEqual(sorted(parsed["platforms"]), ["instagram", "venmo"])
        self.assertEqual(parsed["urls"], ["https://instagram.com/p/abc123"])

    def test_dates_in_the_shapes_people_actually_type(self):
        self.assertEqual(evidence.extract("on 31/12/2026")["dates"], ["31/12/2026"])
        self.assertEqual(evidence.extract("back in december")["dates"], ["december"])
        self.assertEqual(evidence.extract("14/06/2021 at 11:58 pm")["times"], ["11:58pm"])

    def test_nothing_is_invented_from_plain_prose(self):
        parsed = evidence.extract("he just seems off lately and i cannot say why")
        self.assertEqual(parsed["handles"], [])
        self.assertEqual(parsed["urls"], [])
        self.assertEqual(parsed["dates"], [])
        self.assertEqual(parsed["platforms"], [])

    def test_trailing_punctuation_is_not_part_of_a_handle_or_url(self):
        parsed = evidence.extract("see https://example.com/x. and @tyler.")
        self.assertEqual(parsed["urls"], ["https://example.com/x"])
        self.assertEqual(parsed["handles"], ["tyler"])


class TestAttachment(unittest.TestCase):
    def test_a_filed_attachment_can_describe_itself(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"\x89PNG fake bytes")
            path = fh.name
        try:
            print_ = evidence.fingerprint(path)
            self.assertTrue(print_["exists"])
            self.assertEqual(print_["mime"], "image/png")
            self.assertEqual(len(print_["sha256"]), 32)
            self.assertEqual(print_["bytes"], 15)
        finally:
            os.unlink(path)

    def test_a_missing_file_is_reported_not_guessed(self):
        self.assertFalse(evidence.fingerprint("/nope/missing.png")["exists"])

    def test_no_vision_key_means_filed_but_not_read(self):
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "",
                                          "MISTRAL_API_KEY": "", "MISTRAL_API_KEY_2": "", "VISION_BASE_URL": "",
                                          "VISION_API_KEY": "", "VISION_API_KEY_2": "", "SLEUTH_VISION_MODEL": "",
                                          "BACKBOARD_TOKEN": ""},
                             clear=False):
            result = evidence.read_image(__file__)
        self.assertFalse(result["read"])
        self.assertIn("GEMINI_API_KEY", result["why"])

    def test_a_configured_vision_model_is_actually_called(self):
        payload = {"choices": [{"message": {"content": "  1:43am · @sophia_02  "}}]}
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(b"fake")
            path = fh.name
        try:
            with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": "k", "GEMINI_API_KEY": "",
                                              "SLEUTH_VISION_MODEL": "v"}, clear=False):
                with mock.patch("urllib.request.urlopen") as opened:
                    opened.return_value.__enter__.return_value.read.return_value = b""
                    import json
                    opened.return_value.__enter__.return_value = mock.MagicMock()
                    with mock.patch("json.load", return_value=payload):
                        result = evidence.read_image(path)
            self.assertTrue(result["read"])
            self.assertEqual(result["text"], "1:43am · @sophia_02")
        finally:
            os.unlink(path)


class TestFiling(unittest.TestCase):
    def test_evidence_lands_as_manual_and_partial(self):
        docket = Docket("tyler")
        sig = evidence.file_evidence(docket, "@sophia_02 liked a 2021 photo at 1:43am on instagram")
        self.assertEqual(sig.kind, "manual")
        self.assertEqual(sig.source, "manual")
        self.assertEqual(sig.confidence, "partial")
        self.assertEqual(sig.observed["supplied_by"], "caller")
        self.assertIn("caller-supplied", sig.note)
        self.assertEqual(sig.observed["handles"], ["sophia_02"])
        self.assertIsNone(sig.url, "a description without a link has no url, and is not confirmed")

    def test_a_link_in_the_description_becomes_the_signal_url(self):
        docket = Docket("tyler")
        sig = evidence.file_evidence(docket, "the story is at https://instagram.com/p/abc123")
        self.assertEqual(sig.url, "https://instagram.com/p/abc123")

    def test_an_attachment_is_fingerprinted_and_labelled_unread(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as fh:
            fh.write(b"fake jpeg")
            path = fh.name
        try:
            with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": "", "GEMINI_API_KEY": "",
                                              "MISTRAL_API_KEY": "", "BACKBOARD_TOKEN": "",
                                              "SLEUTH_VISION_MODEL": ""}, clear=False):
                sig = evidence.file_evidence(Docket("tyler"), "she sent me this", path=path)
            self.assertTrue(sig.observed["attachment"]["exists"])
            self.assertFalse(sig.observed["attachment"]["read"]["read"])
        finally:
            os.unlink(path)

    def test_the_matrix_calls_it_live_and_unverified(self):
        from recon.sources import registry

        row = registry.status_table()["manual"]
        self.assertTrue(row["implemented"])
        self.assertTrue(row["reachable"])
        self.assertIn("never verified", row["why"])


if __name__ == "__main__":
    unittest.main()
