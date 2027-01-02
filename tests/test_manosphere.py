"""the alarm flag: public attachment, matched through the watchlist, never inferred from a watch list."""

from __future__ import annotations

import unittest

from engine.analysis import threat_score
from engine.schemas import Signal
from recon import watchlist


class FakeDossier:
    def __init__(self, signals):
        self.signals = signals


def scoreable(signals):
    return FakeDossier(signals)


class TestWatchlist(unittest.TestCase):
    def test_subreddits_handles_and_phrases_match(self):
        hits = watchlist.scan(subreddits=["TheRedPill", "funny"], handles=["@sneako"],
                              texts=["the hypergamy argument"], logins=["AndrewTate"])
        self.assertEqual(hits["subreddits"], ["theredpill"])
        self.assertEqual(hits["handles"], ["sneako"])
        self.assertEqual(hits["twitch"], ["andrewtate"])
        self.assertEqual(hits["phrases"], ["hypergamy"])

    def test_ordinary_life_matches_nothing(self):
        self.assertEqual(watchlist.scan(subreddits=["funny", "AskUK"],
                                        texts=["great pizza, red sauce"], logins=["someguy"]), {})


class TestTheIndicator(unittest.TestCase):
    def test_reddit_history_sparks_it_with_the_sub_named(self):
        signals = [Signal(worker="reddit", kind="activity",
                          observed={"recent_comments": [{"subreddit": "TheRedPill", "text": "hi"}]})]
        label, evidence = threat_score._consumption(scoreable(signals))
        self.assertIn("manosphere", label)
        self.assertEqual(evidence, ["posts in r/theredpill"])

    def test_follows_and_text_each_contribute_their_own_line(self):
        signals = [
            Signal(worker="social_diff", kind="new_follows",
                   observed={"follows": [{"handle": "sneako.bsky.social"}]}),
            Signal(worker="x", kind="activity",
                   observed={"recent": [{"text": "black pill, obviously"}]}),
        ]
        _, evidence = threat_score._consumption(scoreable(signals))
        self.assertIn("follows @sneako.bsky.social", evidence)
        self.assertTrue(any("black pill" in line for line in evidence))

    def test_no_hits_means_no_points(self):
        signals = [Signal(worker="x", kind="activity", observed={"recent": [{"text": "lunch"}]})]
        self.assertEqual(threat_score._consumption(scoreable(signals))[1], [])

    def test_the_weight_is_in_the_table(self):
        self.assertEqual(threat_score.WEIGHTS["manosphere_consumption"], 14)
