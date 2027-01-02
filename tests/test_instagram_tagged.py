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

        with mock.patch.object(instagram._apify, "run", fake_run), \
             mock.patch.object(instagram.ocr, "scan", return_value={"route": "tesseract", "texts": [],
                                                                   "checked": 0, "found": 0,
                                                                   "refusals": []}):
            docket = Docket("him")
            instagram.collect(docket, "him")
        return docket

    def test_taggers_are_named_and_the_claim_is_attributed_to_them(self):
        items = [{"ownerUsername": "sophia", "timestamp": "2026-12-24T02:10:00.000Z",
                  "caption": "dinner", "locationName": "Soho", "likesCount": 4}]
        docket = self._run(items)
        tagged = [s for s in docket.signals if s.observed.get("tagged_sampled")][0]
        self.assertEqual(tagged.observed["taggers"], ["sophia"])
        self.assertEqual(tagged.observed["tagged_recent"][0]["location"], "Soho")
        self.assertIn("the caption is theirs", tagged.note)

    def test_no_tagged_posts_is_said_out_loud(self):
        docket = self._run([])
        tagged = [s for s in docket.signals if "tagged" in (s.note or "")][-1]
        self.assertIn("no tagged posts returned", tagged.note)
