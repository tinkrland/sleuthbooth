"""x, snapchat, reddit and imessage: three routes that exist and one that does not.

shapes captured from live runs on 2027-01-01: apidojo/tweet-scraper for elonmusk, tri_angle/snapchat-
scraper for fcbarcelona, and reddit's oauth api (documented shapes, mocked here because the sandbox
has no client id yet).
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
import urllib.error
from unittest import mock

from recon.signals import Docket
from recon.sources import _apify, imessage, reddit, snapchat, x

X_ITEMS = [
    {
        "type": "tweet", "url": "https://x.com/elonmusk/status/1",
        "createdAt": "Fri Jan 01 19:08:47 +0000 2027", "likeCount": 330, "retweetCount": 51,
        "replyCount": 17, "isReply": False, "isRetweet": True, "text": "RT @Rothmus: critics said",
        "author": {"userName": "elonmusk", "name": "Elon Musk", "followers": 239346598,
                   "following": 700, "statusesCount": 52000, "description": "tech",
                   "location": "Austin", "isBlueVerified": True, "isVerified": False,
                   "canDm": False, "protected": False,
                   "entities": {"url": {"urls": [{"expanded_url": "https://tesla.com"}]}}},
    },
    {
        "type": "tweet", "url": "https://x.com/elonmusk/status/2",
        "createdAt": "Fri Jan 01 02:11:00 +0000 2027", "likeCount": 12, "retweetCount": 1,
        "replyCount": 0, "isReply": True, "isRetweet": False, "text": "late reply",
        "author": {"userName": "elonmusk"},
    },
]

SNAP_ITEM = {
    "profileUrl": "https://www.snapchat.com/@fcbarcelona", "username1": "FC Barcelona",
    "username2": "fcbarcelona", "profileDescription": "official", "profileLocation": "Barcelona",
    "subscribers": 4083400, "category": "Sports Team", "websiteUrl": "http://barca.link",
    "isVerified": True,
    "stories": [],
    "spotlights": [
        {"title": "autographs", "views": 21013, "permalink": "https://snapchat.com/p/1",
         "keywords": ["fans"], "snaps": [{"timestamp": 1767000000000}]},
        {"title": "training", "views": 900, "snaps": [{"timestamp": 1767100000000}]},
    ],
}

REDDIT_ABOUT = {"data": {"name": "torvalds", "id": "abc", "link_karma": 100, "comment_karma": 250,
                         "created_utc": 1200000000, "has_verified_email": True, "is_mod": False,
                         "is_gold": False, "over_18": False}}
REDDIT_COMMENTS = {"data": {"children": [
    {"data": {"created_utc": 1767200000, "subreddit": "linux", "score": 12,
              "body": "talk is cheap", "permalink": "/r/linux/comments/1/x/abc/"}},
]}}
REDDIT_POSTS = {"data": {"children": [
    {"data": {"created_utc": 1767000000, "subreddit": "linux", "score": 900, "title": "release"}},
]}}


class TestX(unittest.TestCase):
    def test_profile_and_posts_are_read_with_the_twitter_date_format(self):
        with mock.patch.object(_apify, "run", return_value=(X_ITEMS, "actor, 2 item(s)")):
            docket = Docket("elonmusk")
            x.collect(docket, "elonmusk")
        identity = docket.of("identity")[0].observed
        self.assertEqual(identity["handle"], "elonmusk")
        self.assertEqual(identity["followers"], 239346598)
        self.assertEqual(identity["links"], ["https://tesla.com"])
        activity = docket.of("activity")[0]
        self.assertEqual(activity.observed["tweets_sampled"], 2)
        self.assertEqual(activity.observed["last_activity"], "2027-01-01T19:08:47+00:00")
        self.assertTrue(activity.observed["recent"][0]["repost"])
        self.assertTrue(activity.observed["recent"][1]["reply"])
        self.assertIn("apidojo/tweet-scraper", activity.note)

    def test_no_tweets_is_a_named_refusal(self):
        with mock.patch.object(_apify, "run", return_value=([], "actor, 0 item(s)")):
            docket = Docket("ghost")
            x.collect(docket, "ghost")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("protected", docket.signals[0].note)

    def test_no_token_names_the_route_and_the_price(self):
        with mock.patch.dict(os.environ, {"APIFY_API_TOKEN": ""}, clear=False):
            docket = Docket("elonmusk")
            x.collect(docket, "elonmusk")
            self.assertEqual(x.status()[0], "needs-key")
        self.assertIn("$0.0001", docket.signals[0].note)

    def test_a_bad_date_does_not_invent_a_time(self):
        self.assertIsNone(x._stamp("yesterday"))


class TestSnapchat(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.counters = tempfile.mktemp(suffix=".json")
        self.env = mock.patch.dict(os.environ, {"SLEUTH_COUNTERS_FILE": self.counters}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.counters):
            os.unlink(self.counters)

    def test_public_profile_and_spotlight_timestamps(self):
        with mock.patch.object(_apify, "run", return_value=([SNAP_ITEM], "actor, 1 item(s)")):
            docket = Docket("fcbarcelona")
            snapchat.collect(docket, "fcbarcelona")
        identity = docket.of("identity")[0].observed
        self.assertEqual(identity["subscribers"], 4083400)
        self.assertEqual(identity["location"], "Barcelona")
        activity = docket.of("activity")[0]
        self.assertEqual(activity.observed["spotlights"], 2)
        self.assertIsNotNone(activity.observed["last_public_snap"])
        self.assertIn("not last time he opened the app", activity.note)

    def test_a_username_snapchat_does_not_have_is_reported_in_snapchats_words(self):
        item = {"profileUrl": "https://www.snapchat.com/@nobody", "reasonCode": "not-found",
                "reasonDescription": "Snapchat has no profile with this username."}
        with mock.patch.object(_apify, "run", return_value=([item], "actor, 1 item(s)")):
            docket = Docket("nobody")
            snapchat.collect(docket, "nobody")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("no profile with this username", docket.signals[0].note)

    def test_a_millisecond_timestamp_is_converted(self):
        stamp = snapchat._stamp(1767000000000)
        self.assertEqual(stamp.year, 2025)
        self.assertEqual(stamp.tzinfo.utcoffset(stamp).total_seconds(), 0)


class TestReddit(unittest.TestCase):
    def test_without_credentials_it_names_both_variables(self):
        with mock.patch.dict(os.environ, {"REDDIT_CLIENT_ID": "", "REDDIT_CLIENT_SECRET": ""}, clear=False):
            docket = Docket("torvalds")
            reddit.collect(docket, "torvalds")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("REDDIT_CLIENT_ID", docket.signals[0].note)
        self.assertIn("reddit.com/prefs/apps", docket.signals[0].note)

    def test_an_empty_credential_pair_is_not_a_credential(self):
        """regression: ('', '') is a truthy tuple, which once reported reddit as live and keyless."""
        with mock.patch.dict(os.environ, {"REDDIT_CLIENT_ID": "", "REDDIT_CLIENT_SECRET": ""}, clear=False):
            self.assertEqual(reddit.status()[0], "needs-key")

    def test_account_comments_and_posts_become_two_signals(self):
        creds = {"REDDIT_CLIENT_ID": "id", "REDDIT_CLIENT_SECRET": "secret"}
        with mock.patch.dict(os.environ, creds, clear=False):
            with mock.patch.object(reddit, "_token", return_value="tok"):
                with mock.patch.object(reddit, "_get") as get:
                    get.side_effect = [REDDIT_ABOUT, REDDIT_COMMENTS, REDDIT_POSTS]
                    docket = Docket("torvalds")
                    reddit.collect(docket, "torvalds")
        identity = docket.of("identity")[0].observed
        self.assertEqual(identity["karma"], 350)
        self.assertEqual(identity["account_created"], "2008-01-10T21:20:00+00:00")
        activity = docket.of("activity")[0].observed
        self.assertEqual(activity["comments_sampled"], 1)
        self.assertEqual(activity["posts_sampled"], 1)
        self.assertEqual(activity["last_activity"], "2025-12-31T16:53:20+00:00")
        self.assertEqual(activity["recent_comments"][0]["subreddit"], "linux")

    def test_a_missing_user_is_reddits_404_not_a_crash(self):
        creds = {"REDDIT_CLIENT_ID": "id", "REDDIT_CLIENT_SECRET": "secret"}
        with mock.patch.dict(os.environ, creds, clear=False):
            with mock.patch.object(reddit, "_token", return_value="tok"):
                with mock.patch.object(reddit, "_get",
                                       side_effect=urllib.error.HTTPError("u", 404, "gone", {}, None)):
                    docket = Docket("nobody")
                    reddit.collect(docket, "nobody")
        self.assertIn("does not exist", docket.signals[0].note)

    def test_refused_credentials_are_reported(self):
        with mock.patch.dict(os.environ, {"REDDIT_CLIENT_ID": "id", "REDDIT_CLIENT_SECRET": "x"}, clear=False):
            with mock.patch.object(reddit, "_token", side_effect=RuntimeError("reddit refused the credentials")):
                docket = Docket("torvalds")
                reddit.collect(docket, "torvalds")
        self.assertIn("refused", docket.signals[0].note)


class TestIMessage(unittest.TestCase):
    def test_collect_always_refuses_and_says_why(self):
        docket = Docket("tyler")
        imessage.collect(docket, "tyler")
        self.assertEqual(docket.signals[0].confidence, "blocked")
        self.assertIn("end-to-end", docket.signals[0].note)

    def test_a_supplied_chat_db_gives_the_newest_message_per_handle(self):
        path = tempfile.mktemp(suffix=".db")
        db = sqlite3.connect(path)
        db.executescript("""
            CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
            CREATE TABLE message (ROWID INTEGER PRIMARY KEY, handle_id INTEGER, date INTEGER);
            INSERT INTO handle (ROWID, id) VALUES (1, '+447700900123');
            INSERT INTO message (handle_id, date) VALUES (1, 700000000000000000), (1, 750000000000000000);
        """)
        db.commit()
        db.close()
        try:
            result = imessage.read_chat_db(path)
        finally:
            os.unlink(path)
        self.assertTrue(result["read"])
        self.assertEqual(result["conversations"][0]["handle"], "+447700900123")
        self.assertEqual(result["conversations"][0]["messages"], 2)
        self.assertIn("not the subject's last-seen", result["note"])

    def test_a_missing_file_is_a_reason_not_an_exception(self):
        self.assertFalse(imessage.read_chat_db("/nope/chat.db")["read"])

    def test_a_file_that_is_not_a_chat_db_is_reported(self):
        path = tempfile.mktemp(suffix=".db")
        with open(path, "wb") as fh:
            fh.write(b"not sqlite at all")
        try:
            result = imessage.read_chat_db(path)
        finally:
            os.unlink(path)
        self.assertFalse(result["read"])
        self.assertIn("chat.db", result["why"])


class TestMatrixAgrees(unittest.TestCase):
    def test_the_new_rows_are_in_the_matrix_and_metered_where_they_cost(self):
        from recon.sources import registry

        table = registry.status_table()
        for name in ("x", "snapchat", "reddit", "imessage"):
            self.assertIn(name, table)
            self.assertTrue(table[name]["implemented"])
        self.assertEqual(registry.metered(), ["instagram", "lastfm", "snapchat", "tiktok", "x"])
        self.assertEqual(table["imessage"]["status"], "unavailable")
        self.assertFalse(table["imessage"]["reachable"])


if __name__ == "__main__":
    unittest.main()
