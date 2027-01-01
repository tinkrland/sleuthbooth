"""bluesky's public records: his likes and his replies, which no other closed platform offers.

no network. `fetch` is stubbed with the shapes the public endpoints actually return, including the
did document that says which PDS holds the account's records.
"""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import Docket
from recon.sources import bluesky, registry

PROFILE = {"did": "did:plc:abc", "handle": "tyler.bsky.social", "displayName": "tyler",
           "followersCount": 40, "followsCount": 61, "postsCount": 12,
           "createdAt": "2024-02-02T00:00:00.000Z"}

FEED = {"feed": [
    {"post": {"record": {"text": "replying to her", "createdAt": "2026-12-30T23:10:00.000Z",
                         "reply": {"parent": {"uri": "at://did:plc:friend/app.bsky.feed.post/1"}}},
              "likeCount": 1, "replyCount": 0}},
    {"post": {"record": {"text": "just posting", "createdAt": "2026-12-29T12:00:00.000Z"},
              "likeCount": 3, "replyCount": 0}},
]}

LIKES = {"records": [
    {"value": {"createdAt": "2026-12-30T02:14:00.000Z",
               "subject": {"uri": "at://did:plc:friend/app.bsky.feed.post/9"}}},
    {"value": {"createdAt": "2026-12-28T02:40:00.000Z",
               "subject": {"uri": "at://did:plc:friend/app.bsky.feed.post/8"}}},
    {"value": {"createdAt": "2026-12-27T18:00:00.000Z",
               "subject": {"uri": "at://did:plc:other/app.bsky.feed.post/7"}}},
]}

DOC = {"service": [{"id": "did:plc:abc#atproto_pds", "serviceEndpoint": "https://pds.example"}]}


def _fetch(url: str, **kwargs):
    if "app.bsky.actor.getProfile" in url and "did:plc:friend" in url:
        return {"handle": "sophia.bsky.social", "did": "did:plc:friend"}
    if "app.bsky.actor.getProfile" in url:
        return {"handle": "other.bsky.social", "did": "did:plc:other"}
    if "getAuthorFeed" in url:
        return FEED
    if "plc.directory" in url:
        return DOC
    if "listRecords" in url:
        return LIKES
    raise AssertionError(f"unexpected fetch: {url}")


class TestBlueskyActivity(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch("recon.sources.bluesky.fetch", side_effect=_fetch)
        self.fetch = self.patch.start()
        self.addCleanup(self.patch.stop)
        self.docket = Docket("tyler.bsky.social")
        bluesky.collect(self.docket, "tyler.bsky.social")

    def _signal(self, marker: str) -> dict:
        for sig in self.docket.of("activity"):
            if marker in sig.observed:
                return sig.observed
        raise AssertionError(f"no activity signal with {marker}")

    def test_like_history_is_collected_from_the_accounts_own_pds(self):
        likes = self._signal("likes_sampled")
        self.assertEqual(likes["likes_sampled"], 3)
        urls = [call.args[0] for call in self.fetch.call_args_list]
        self.assertTrue(any("pds.example" in url and "listRecords" in url for url in urls),
                        "the did document names the PDS, and the records come from there")

    def test_the_hour_of_a_like_is_the_point_of_the_like(self):
        likes = self._signal("likes_sampled")
        self.assertEqual(likes["n"], 3)
        self.assertAlmostEqual(likes["late_night_share"], 0.667, places=2)
        self.assertEqual(likes["recent_likes"][0]["at"], "2026-12-30T02:14:00+00:00")

    def test_whose_posts_he_likes_is_named_not_a_did(self):
        authors = self._signal("likes_sampled")["liked_authors"]
        self.assertEqual(authors[0], {"handle": "sophia.bsky.social", "count": 2})

    def test_replies_are_counted_and_their_targets_named(self):
        posts = self._signal("posts_sampled")
        self.assertEqual(posts["replies_sampled"], 1)
        self.assertEqual(posts["reply_share"], 0.5)
        self.assertEqual(posts["reply_targets"][0]["handle"], "sophia.bsky.social")

    def test_a_refused_like_list_is_reported_and_the_posts_still_land(self):
        with mock.patch("recon.sources.bluesky.fetch",
                        side_effect=lambda url, **kw: (_ for _ in ()).throw(RuntimeError("403")) if "listRecords" in url else _fetch(url, **kw)):
            docket = Docket("tyler.bsky.social")
            bluesky.collect(docket, "tyler.bsky.social")
        self.assertTrue(any(s.confidence == "blocked" and "likes" in s.note for s in docket.signals))
        self.assertTrue(any(s.observed.get("posts_sampled") for s in docket.of("activity")))


class TestXIsMeteredNow(unittest.TestCase):
    """x stopped being a refusal the day a metered route was paid for. it is still off by default."""

    def test_x_is_implemented_and_metered(self):
        from recon.sources import x

        row = registry.status_table()["x"]
        self.assertTrue(row["implemented"])
        self.assertIn("x", registry.metered())
        self.assertTrue(row["why"])
        self.assertIn("$0.0001", row["why"])

    def test_without_a_token_it_still_files_a_refusal_not_a_guess(self):
        import os
        from unittest import mock

        from recon.sources import x

        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            docket = Docket("tyler")
            x.collect(docket, "tyler")
        self.assertEqual(docket.signals[0].source, "x")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("APIFY_API_TOKEN", docket.signals[0].note)


if __name__ == "__main__":
    unittest.main()
