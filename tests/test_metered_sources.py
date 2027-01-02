"""instagram and tiktok through the metered apify route, and the gate that keeps them off by default.

no network: `_apify.run` is stubbed with the item shapes the actors actually return, captured from
live runs on 2027-01-01 against natgeo (instagram 26.6M followers, tiktok 9.8M).
"""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from recon.signals import Docket
from recon.sources import _apify, instagram, querit, registry, tiktok

IG_PROFILE = {
    "username": "natgeo", "fullName": "National Geographic", "biography": "Step into wonder",
    "followersCount": 266940724, "followsCount": 132, "postsCount": 32347,
    "externalUrls": [{"url": "https://natgeo.com"}], "isBusinessAccount": True, "hasPublicStory": False,
}
IG_POSTS = [
    {"timestamp": "2026-12-31T17:00:02.000Z", "type": "Image", "likesCount": 23547,
     "commentsCount": 85, "caption": "wonder", "isPinned": False, "taggedUsers": [{"username": "natgeotravel"}]},
    {"timestamp": "2026-12-31T02:10:00.000Z", "type": "Sidecar", "likesCount": 900,
     "commentsCount": 4, "caption": "late one", "isPinned": False, "taggedUsers": []},
]
TT_ITEMS = [
    {"authorMeta": {"name": "natgeo", "nickName": "National Geographic", "signature": "Step into wonder",
                    "fans": 9800000, "following": 61, "heart": 1200000, "video": 1659,
                    "verified": True, "privateAccount": False},
     "createTimeISO": "2026-12-31T17:00:00.000Z", "playCount": 106000, "diggCount": 8620,
     "commentCount": 107, "shareCount": 300, "text": "wonder", "hashtags": [{"name": "travel"}],
     "isAd": False},
]


def _fake_run(payload_by_actor: dict):
    def run(actor: str, payload: dict, timeout: int = 280):
        items = payload_by_actor[actor]
        return items, f"{actor}, {len(items)} item(s)"
    return run


class TestInstagram(unittest.TestCase):
    def test_profile_and_posts_become_identity_and_activity(self):
        runner = _fake_run({"apify~instagram-scraper": IG_PROFILE and [IG_PROFILE]})
        # the adapter calls the actor twice: details, then posts
        calls = {"n": 0}

        def run(actor, payload, timeout=280):
            calls["n"] += 1
            items = [IG_PROFILE] if payload.get("resultsType") == "details" else IG_POSTS
            return items, f"{actor}, {len(items)} item(s)"

        with mock.patch.object(_apify, "run", side_effect=run):
            docket = Docket("natgeo")
            instagram.collect(docket, "natgeo")

        identity = docket.of("identity")[0].observed
        self.assertEqual(identity["handle"], "natgeo")
        self.assertEqual(identity["followers"], 266940724)
        self.assertEqual(identity["links"], ["https://natgeo.com"])

        activity = docket.of("activity")[0]
        self.assertEqual(activity.observed["posts_sampled"], 2)
        self.assertEqual(activity.observed["recent"][0]["likes"], 23547)
        self.assertIn("apify/instagram-scraper", activity.note)
        self.assertIn("metered", activity.note)

    def test_no_token_is_a_named_refusal(self):
        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            docket = Docket("natgeo")
            instagram.collect(docket, "natgeo")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("APIFY_API_TOKEN", docket.signals[0].note)
        self.assertIn("$0.0023", docket.signals[0].note)

    def test_an_actor_error_does_not_raise_into_the_intake(self):
        with mock.patch.object(_apify, "run", side_effect=RuntimeError("apify 402: credits")):
            docket = Docket("natgeo")
            instagram.collect(docket, "natgeo")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("402", docket.signals[0].note)

    def test_status_follows_the_token(self):
        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": "t"}, clear=False):
            self.assertEqual(instagram.status()[0], "live")
        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            self.assertEqual(instagram.status()[0], "needs-key")


class TestTikTok(unittest.TestCase):
    def test_author_block_and_videos_are_read(self):
        with mock.patch.object(_apify, "run", side_effect=_fake_run({"clockworks~free-tiktok-scraper": TT_ITEMS})):
            docket = Docket("natgeo")
            tiktok.collect(docket, "natgeo")
        identity = docket.of("identity")[0].observed
        self.assertEqual(identity["followers"], 9800000)
        self.assertTrue(identity["verified"])
        activity = docket.of("activity")[0]
        self.assertEqual(activity.observed["videos_sampled"], 1)
        self.assertEqual(activity.observed["recent"][0]["plays"], 106000)

    def test_no_videos_is_reported_not_scored_as_zero(self):
        with mock.patch.object(_apify, "run", side_effect=_fake_run({"clockworks~free-tiktok-scraper": []})):
            docket = Docket("natgeo")
            tiktok.collect(docket, "natgeo")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("private", docket.signals[0].note)


class TestMeteredGate(unittest.TestCase):
    def test_a_default_run_names_the_metered_source_and_skips_it(self):
        only_metered = {"instagram": instagram, "tiktok": tiktok}
        with mock.patch.dict(registry.ADAPTERS, only_metered, clear=True):
            with mock.patch.object(instagram, "collect") as ig, mock.patch.object(tiktok, "collect") as tt:
                docket = Docket("natgeo")
                tried = registry.collect_all(docket, "natgeo")
        self.assertFalse(ig.called or tt.called)
        self.assertEqual(tried, [])
        notes = [s.note for s in docket.signals]
        self.assertTrue(all("metered source, not run by default" in note for note in notes), notes)

    def test_naming_it_explicitly_runs_it(self):
        with mock.patch.object(instagram, "collect") as ig:
            docket = Docket("natgeo")
            registry.collect_all(docket, "natgeo", only=["instagram"])
        self.assertTrue(ig.called)

    def test_the_environment_can_allow_metered_runs(self):
        with mock.patch.dict(os.environ, {"SLEUTH_ALLOW_METERED": "1"}, clear=False):
            with mock.patch.object(instagram, "collect") as ig:
                registry.collect_all(Docket("natgeo"), "natgeo", only=["instagram"])
        self.assertTrue(ig.called)

    def test_metered_is_declared_not_discovered(self):
        self.assertEqual(registry.metered(), ["instagram", "lastfm", "snapchat", "tiktok", "x"])


class TestQuerit(unittest.TestCase):
    def _payload(self):
        return {"results": {"result": [
            {"url": "https://www.instagram.com/natgeo/", "title": "natgeo", "snippet": "explore"},
            {"url": "https://news.example/natgeo", "title": "news", "snippet": "story"},
        ]}}

    def test_hits_and_the_surfaces_they_imply(self):
        with mock.patch.dict(os.environ, {"QUERIT_API_KEY": "q"}, clear=False):
            with mock.patch("urllib.request.urlopen") as opened:
                opened.return_value.__enter__.return_value = mock.MagicMock()
                with mock.patch("json.load", return_value=self._payload()):
                    hits = querit.search("natgeo")
        self.assertEqual(len(hits), 2)
        self.assertEqual(querit.surfaces(hits), {"instagram": ["https://www.instagram.com/natgeo/"]})

    def test_a_mention_is_filed_as_partial_never_confirmed(self):
        with mock.patch.object(querit, "search", return_value=[{"url": "https://x.com/natgeo", "title": "t",
                                                               "snippet": "s", "age": None}]):
            docket = Docket("natgeo")
            querit.collect(docket, "natgeo")
        signal = docket.signals[0]
        self.assertEqual(signal.confidence, "partial")
        self.assertIn("mention", signal.note)
        self.assertEqual(signal.observed["surfaces"], {"x": ["https://x.com/natgeo"]})

    def test_no_key_is_a_named_refusal(self):
        with mock.patch.dict(os.environ, {"QUERIT_API_KEY": ""}, clear=False):
            docket = Docket("natgeo")
            querit.collect(docket, "natgeo")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("QUERIT_API_KEY", docket.signals[0].note)


class TestApifyHelper(unittest.TestCase):
    def test_missing_token_raises_before_any_request(self):
        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            with mock.patch("urllib.request.urlopen") as opened:
                with self.assertRaises(_apify.MissingKey):
                    _apify.run("apify~instagram-scraper", {})
        self.assertFalse(opened.called)

    def test_the_item_cap_is_bounded(self):
        with mock.patch.dict(os.environ, {"SLEUTH_APIFY_MAX_ITEMS": "500"}, clear=False):
            self.assertEqual(_apify.max_items(), 50)
        with mock.patch.dict(os.environ, {"SLEUTH_APIFY_MAX_ITEMS": "nonsense"}, clear=False):
            self.assertEqual(_apify.max_items(), _apify.DEFAULT_MAX_ITEMS)


if __name__ == "__main__":
    unittest.main()
