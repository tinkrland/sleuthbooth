"""discord's one public door is lanyard, so pin the read, the snowflake maths and the refusal."""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import CONFIRMED, Docket, PARTIAL
from recon.sources import discord

MONITORED = {"success": True, "data": {
    "discord_user": {"id": "94490510688792576", "username": "phin", "global_name": "Phineas",
                     "avatar": "6b8c6a21ee4e549695f20c51036642e2"},
    "discord_status": "dnd", "listening_to_spotify": True,
    "spotify": {"song": "Would It Matter", "artist": "Skillet", "album": "Rise"},
    "active_on_discord_desktop": True, "active_on_discord_mobile": False,
    "active_on_discord_web": False, "active_on_discord_embedded": False, "active_on_discord_vr": False,
    "activities": [{"name": "Twitch", "type": 1, "state": "Andrew Tate", "details": "live",
                    "url": "https://twitch.tv/andrewtate", "timestamps": {"start": 1767000000000}}],
}}
NOT_MONITORED = {"success": False, "error": {"code": "user_not_monitored",
                                             "message": "User is not being monitored by Lanyard"}}


class TestItReads(unittest.TestCase):
    def test_presence_activity_and_spotify(self):
        with mock.patch.object(discord.net, "fetch", return_value=MONITORED):
            d = Docket("94490510688792576")
            discord.collect(d, "94490510688792576")
        identity = d.of("identity")[0]
        self.assertEqual(identity.observed["username"], "phin")
        self.assertEqual(identity.observed["created_at"], "2015-09-18T17:51:33+00:00")
        activity = d.of("activity")[0]
        self.assertEqual(activity.confidence, CONFIRMED)
        self.assertEqual(activity.observed["status"], "dnd")
        self.assertEqual(activity.observed["devices"], ["desktop"])
        self.assertEqual(activity.observed["activities"][0]["name"], "Twitch")
        self.assertEqual(activity.observed["spotify"]["artists"], ["Skillet"])

    def test_a_streaming_activity_on_the_watchlist_is_flagged(self):
        with mock.patch.object(discord.net, "fetch", return_value=MONITORED):
            d = Docket("94490510688792576")
            discord.collect(d, "94490510688792576")
        self.assertIn("andrew tate", d.of("activity")[0].observed["watchlist"]["phrases"])

    def test_offline_is_partial(self):
        payload = {"success": True, "data": {**MONITORED["data"], "discord_status": "offline"}}
        with mock.patch.object(discord.net, "fetch", return_value=payload):
            d = Docket("94490510688792576")
            discord.collect(d, "94490510688792576")
        self.assertEqual(d.of("activity")[0].confidence, PARTIAL)


class TestItRefuses(unittest.TestCase):
    def test_not_monitored_blocks_and_says_it_is_not_offline(self):
        with mock.patch.object(discord.net, "fetch", return_value=NOT_MONITORED):
            d = Docket("1")
            discord.collect(d, "1")
        self.assertFalse(d.usable())
        self.assertIn("not being monitored", d.signals[-1].note)
        self.assertIn("joined its public server", d.signals[-1].note)

    def test_a_username_blocks_with_the_reason_it_needs_a_snowflake(self):
        d = Docket("phin")
        discord.collect(d, "phin")
        self.assertFalse(d.usable())
        self.assertIn("numeric snowflake", d.signals[-1].note)

    def test_a_widget_describes_a_room_and_cannot_name_a_member(self):
        payload = {"name": "Discord API", "presence_count": 12913,
                   "members": [{"id": "0", "username": "4...", "status": "dnd",
                                "game": {"name": "Chess"}}]}
        with mock.patch.object(discord.net, "fetch", return_value=payload):
            out = discord.widget("81384788765712384")
        self.assertEqual(out["games_being_played"], ["Chess"])
        self.assertFalse(out["identifies_a_person"])


class TestSnowflake(unittest.TestCase):
    def test_the_id_carries_its_own_creation_time(self):
        self.assertEqual(discord.snowflake_created("94490510688792576"), "2015-09-18T17:51:33+00:00")
        self.assertIsNone(discord.snowflake_created("phin"))


LANYARD_SPOTIFY = {"success": True, "data": {
    "discord_user": {"id": "94490510688792576", "username": "phin", "global_name": "Phineas",
                     "avatar": "6b8c6a21ee4e549695f20c51036642e2"},
    "discord_status": "online", "listening_to_spotify": True,
    "spotify": {"track": "Would It Matter", "artists": ["Skillet"], "album": "Rise",
                "album_art_url": "https://i.scdn.co/image/x", "track_id": "4abc",
                "timestamps": {"start": 1767000000000, "end": 1767000180000}},
    "active_on_discord_desktop": True, "active_on_discord_mobile": False,
    "active_on_discord_web": False, "active_on_discord_embedded": False, "active_on_discord_vr": False,
    "activities": [],
}}


class TestSpotifyThroughDiscord(unittest.TestCase):
    """a spotify account connected to discord is a listening clock with no spotify key at all."""

    def _collect(self, payload):
        with mock.patch.object(discord.net, "fetch", return_value=payload):
            d = Docket("94490510688792576")
            discord.collect(d, "94490510688792576")
        return d

    def test_the_listen_is_its_own_signal_with_a_start_time(self):
        d = self._collect(LANYARD_SPOTIFY)
        listen = d.of("listening")[0]
        self.assertEqual(listen.observed["track"], "Would It Matter")
        self.assertEqual(listen.observed["artists"], ["Skillet"])
        self.assertEqual(listen.observed["started_at"], "2025-12-29T09:20:00+00:00")
        self.assertEqual(listen.confidence, CONFIRMED)

    def test_the_old_song_artist_spelling_still_reads(self):
        legacy = {"success": True, "data": {**LANYARD_SPOTIFY["data"], "spotify": {
            "song": "Would It Matter", "artist": "Skillet", "album": "Rise"}}}
        d = self._collect(legacy)
        self.assertEqual(d.of("listening")[0].observed["track"], "Would It Matter")
        self.assertEqual(d.of("listening")[0].observed["artists"], ["Skillet"])

    def test_nothing_playing_is_no_signal_rather_than_an_empty_one(self):
        d = self._collect({**LANYARD_SPOTIFY, "data": {**LANYARD_SPOTIFY["data"],
                                                       "listening_to_spotify": False, "spotify": None}})
        self.assertEqual(d.of("listening"), [])

    def test_a_listen_lands_on_the_clock_and_can_pair_with_statsfm(self):
        from engine import forensics

        events = forensics.timeline([
            {"kind": "listening", "observed": {"track": "Would It Matter",
                                               "started_at": "2027-01-01T22:02:00+00:00"}},
            {"kind": "stream_telemetry", "observed": {"streams": [
                {"at": "2027-01-01T23:40:00+00:00", "track": "Would It Matter"}]}},
        ])
        self.assertEqual({e["source"] for e in events}, {"discord", "statsfm"})
        windows = forensics.cross_source_windows(events)
        self.assertEqual(windows[0]["sources"], ["discord", "statsfm"])
