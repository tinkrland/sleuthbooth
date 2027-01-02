"""twitch is keyless, so the read and the refusal are what need pinning."""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import CONFIRMED, Docket, PARTIAL
from recon.sources import twitch

LIVE = {"id": "71092938", "login": "xqc", "displayName": "xQc",
        "createdAt": "2014-09-12T23:50:05.989719Z", "description": "THE JUICER.",
        "followers": {"totalCount": 12761451}, "roles": {"isPartner": True, "isAffiliate": False},
        "stream": {"id": "1", "viewersCount": 41234, "title": "hypergamy debate",
                   "game": {"name": "Just Chatting"},
                   "tags": [{"localizedName": "English"}, {"localizedName": "Red Pill"}]}}
OFFLINE = {**LIVE, "stream": None}


class TestItReads(unittest.TestCase):
    def test_a_live_channel_carries_category_and_tags(self):
        with mock.patch.object(twitch, "_post", return_value=LIVE):
            d = Docket("xqc")
            twitch.collect(d, "@xqc")
        identity = d.of("identity")[0]
        self.assertEqual(identity.observed["followers"], 12761451)
        activity = d.of("activity")[0]
        self.assertEqual(activity.confidence, CONFIRMED)
        self.assertEqual(activity.observed["game"], "Just Chatting")
        self.assertIn("Red Pill", activity.observed["tags"])

    def test_an_offline_channel_is_partial_not_a_quiet_zero(self):
        with mock.patch.object(twitch, "_post", return_value=OFFLINE):
            d = Docket("xqc")
            twitch.collect(d, "xqc")
        self.assertFalse(d.of("activity")[0].observed["live"])
        self.assertEqual(d.of("activity")[0].confidence, PARTIAL)

    def test_watchlist_tags_are_flagged_on_the_channel_itself(self):
        with mock.patch.object(twitch, "_post", return_value=LIVE):
            d = Docket("xqc")
            twitch.collect(d, "xqc")
        self.assertIn("phrases", d.of("activity")[0].observed["watchlist"])

    def test_no_channel_blocks_with_the_reason(self):
        with mock.patch.object(twitch, "_post", side_effect=RuntimeError("twitch has no channel")):
            d = Docket("nobody")
            twitch.collect(d, "nobody")
        self.assertFalse(d.usable())
        self.assertIn("never viewers", d.signals[-1].note)


class TestTheRefusalsAreNamed(unittest.TestCase):
    def test_twitch_says_viewers_are_not_public(self):
        from recon.sources import capability
        status, gives, why = capability.CAPABILITY["twitch"]
        self.assertIn("viewer", why)
        self.assertIn("graphql", why)

    def test_discord_is_reachable_only_through_an_opt_in(self):
        from recon.sources import registry
        table = registry.status_table()
        self.assertEqual(table["discord"]["status"], "live")
        self.assertIn("lanyard", table["discord"]["why"])
        self.assertIn("nobody else is visible", table["discord"]["why"])
        from recon.sources import capability
        self.assertIn("anonymise", capability.CAPABILITY["discord"][2])
