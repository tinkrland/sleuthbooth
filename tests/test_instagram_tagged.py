"""instagram tagged posts: the feed where he is not the author."""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import Docket


class TestInstagramTagged(unittest.TestCase):
    """tagged posts are other people's pictures of him, which is where the company shows up."""

    def _run(self, tagged_items):
        from recon.sources import instagram

        def fake_run(actor, payload, *a, **k):
            if payload.get("resultsType") == "details":
                return ([{"username": "him", "followersCount": 10}], 0.0)
            if payload.get("resultsType") == "posts":
                return ([{"timestamp": "2027-01-01T22:00:00.000Z", "displayUrl": "https://cdn/x.jpg"}], 0.0)
            if payload.get("resultsType") == "tagged":
                return (tagged_items, 0.0)
            return ([], 0.0)

        scan = mock.patch.object(instagram.ocr, "scan",
                                 return_value={"route": "tesseract", "texts": [], "checked": 0,
                                               "found": 0, "refusals": []})
        with mock.patch.object(instagram._apify, "run", fake_run), scan as ocr_spy:
            docket = Docket("him")
            instagram.collect(docket, "him")
        self.scan_calls = ocr_spy.call_count
        return docket

    def test_taggers_are_named_and_the_claim_is_attributed_to_them(self):
        items = [{"ownerUsername": "sophia", "timestamp": "2026-12-24T02:10:00.000Z",
                  "caption": "dinner", "locationName": "Soho", "likesCount": 4}]
        docket = self._run(items)
        tagged = [s for s in docket.signals if s.observed.get("tagged_sampled")][0]
        self.assertEqual(tagged.observed["taggers"], ["sophia"])
        self.assertEqual(tagged.observed["tagged_recent"][0]["location"], "Soho")
        self.assertIn("pivot, not a transcript", tagged.note)

    def test_tagged_media_is_never_ocrd_only_his_own_grid_is(self):
        items = [{"ownerUsername": "sophia", "timestamp": "2026-12-24T02:10:00.000Z",
                  "displayUrl": "https://cdn/tagged.jpg"}]
        docket = self._run(items)
        self.assertEqual(self.scan_calls, 1)  # his own posts, once; tagged is untouched
        for signal in docket.signals:
            for post in signal.observed.get("tagged_recent") or []:
                self.assertNotIn("media_text", post)

    def test_tagged_media_leaves_as_reverse_image_candidates(self):
        items = [{"ownerUsername": "sophia", "timestamp": "2026-12-24T02:10:00.000Z",
                  "displayUrl": "https://cdn/tagged.jpg", "locationName": "Soho"}]
        docket = self._run(items)
        tagged = [s for s in docket.signals if s.observed.get("tagged_sampled")][0]
        candidate = tagged.observed["reverse_image_candidates"][0]
        self.assertEqual(candidate["media_url"], "https://cdn/tagged.jpg")
        self.assertEqual(candidate["by"], "sophia")
        self.assertIn("reverse image search", candidate["why"])

    def test_no_tagged_posts_is_said_out_loud(self):
        docket = self._run([])
        tagged = [s for s in docket.signals if "tagged" in (s.note or "")][-1]
        self.assertIn("no tagged posts returned", tagged.note)
