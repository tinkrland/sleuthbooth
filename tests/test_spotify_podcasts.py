"""spotify publishes no podcast history, so the one surface it does publish is what gets pinned."""

from __future__ import annotations

import unittest
from unittest import mock

from engine.workers import spotify

EPISODE_ITEMS = {"items": [
    {"added_at": "2027-01-01T02:14:00Z", "added_by": {"id": "rj"},
     "item": {"name": "Why Hypergamy Is Real", "type": "episode",
              "show": {"name": "The Rational Male", "publisher": "Rollo Tomassi"}}},
    {"added_at": "2027-01-01T02:20:00Z", "added_by": {"id": "rj"},
     "item": {"name": "Would It Matter", "type": "track", "artists": [{"name": "Skillet"}]}},
], "next": None}

TRACK_ITEMS = {"items": [
    {"added_at": "2026-12-31T03:05:00Z", "added_by": {"id": "rj"},
     "track": {"name": "Would It Matter", "artists": [{"name": "Skillet"}]}},
], "next": None}


class TestEpisodeAwarePlaylists(unittest.TestCase):
    def test_an_episode_is_read_with_its_show_and_the_date_it_was_added(self):
        with mock.patch.object(spotify, "_get", return_value=(EPISODE_ITEMS, 200, "")):
            found = spotify.playlist_items("tok", "pl1")
        self.assertEqual(found["episode_count"], 1)
        episode = found["episodes"][0]
        self.assertEqual(episode["show"], "The Rational Male")
        self.assertEqual(episode["publisher"], "Rollo Tomassi")
        self.assertEqual(episode["added_at"], "2027-01-01T02:14:00Z")
        self.assertEqual(found["tracks"], 2)

    def test_music_only_playlists_still_parse_through_the_old_key(self):
        with mock.patch.object(spotify, "_get", return_value=(TRACK_ITEMS, 200, "")):
            found = spotify.playlist_items("tok", "pl1")
        self.assertEqual(found["episode_count"], 0)
        self.assertEqual(found["sample"][0]["track"], "Would It Matter")

    def test_a_saved_episode_becomes_one_signal_naming_the_show(self):
        with mock.patch.object(spotify, "_get", return_value=(EPISODE_ITEMS, 200, "")):
            signal = spotify.podcast_trace("tok", [{"id": "pl1", "name": "night"}])
        self.assertEqual(signal.kind, "podcast_playlist")
        self.assertEqual(signal.observed["shows"], ["The Rational Male"])
        self.assertEqual(signal.confidence, "confirmed")
        self.assertIn("no listening history", signal.note)

    def test_no_episodes_means_no_signal_rather_than_an_empty_one(self):
        with mock.patch.object(spotify, "_get", return_value=(TRACK_ITEMS, 200, "")):
            self.assertIsNone(spotify.podcast_trace("tok", [{"id": "pl1", "name": "night"}]))

    def test_an_api_error_does_not_become_a_finding(self):
        with mock.patch.object(spotify, "_get", return_value=(None, 403, "nope")):
            self.assertIsNone(spotify.podcast_trace("tok", [{"id": "pl1"}]))
