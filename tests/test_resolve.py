"""offline tests for stage 4: entity resolution over the dossier, and its refusals.

the interesting cases are the joins that should not happen. a handle permutation with nothing
behind it stays two people, and a co-watch stays an association rather than an identity. those
are the tests worth having, because the failure mode of this stage is manufacturing people.
"""

from __future__ import annotations

import datetime as dt
import unittest

from engine import queue, tasks
from engine.analysis import resolve
from engine.schemas import Dossier, Entity, SourceAuditEntry, Surface
from engine.workers import resolve as worker


def _dossier(entities) -> Dossier:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return Dossier(
        case_id="SB-RESOLVE-1", created_at=now, expires_at=now,
        subject={"seed": "tyler"}, surface=Surface(seed="tyler", resolved=True, handle="tyler"),
        entities=entities,
        source_audit=[SourceAuditEntry(source="pivot", status="live")],
    )


class TestNodes(unittest.TestCase):
    def test_one_identifier_however_many_sources(self):
        node_list = resolve.nodes([
            Entity(kind="handle", value="Tyler", source="maigret"),
            Entity(kind="handle", value="@tyler", source="sherlock"),
        ])
        self.assertEqual(len(node_list), 1)
        self.assertEqual(sorted(node_list[0].sources), ["maigret", "sherlock"])
        self.assertEqual(node_list[0].value, "tyler")

    def test_a_profile_keeps_its_platform(self):
        node = next(n for n in resolve.nodes([Entity(kind="profile", value="spotify:abc123", source="spotify")])
                    if n.kind == "profile")
        self.assertEqual(node.platform, "spotify")
        self.assertEqual(node.value, "spotify:abc123")

    def test_a_profile_implies_its_handle(self):
        node_list = resolve.nodes([Entity(kind="profile", value="letterboxd:tyler", source="letterboxd")])
        implied = next(n for n in node_list if n.kind == "handle")
        self.assertEqual(implied.value, "tyler")
        self.assertTrue(implied.implied)
        self.assertEqual(implied.sources, ["letterboxd"])

    def test_two_platforms_under_one_handle_resolve_to_one_person(self):
        found = resolve.resolve([
            Entity(kind="profile", value="github:tyler", source="github"),
            Entity(kind="profile", value="letterboxd:tyler", source="letterboxd"),
        ])
        self.assertEqual(found["resolved_people"], 1)
        cluster = found["clusters"][0]
        self.assertEqual(cluster["confidence"], "confirmed")
        self.assertEqual(cluster["basis"], "handle_equality")
        self.assertEqual(cluster["platforms"], ["github", "letterboxd"])

    def test_google_account_counts_as_an_address(self):
        node = resolve.nodes([Entity(kind="google_account", value="T@Dawg.com", source="ghunt")])[0]
        self.assertEqual(node.kind, "email")


class TestClusters(unittest.TestCase):
    def test_a_platform_profile_joins_its_handle(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="profile", value="letterboxd:tyler", source="letterboxd"),
        ])
        self.assertEqual(found["resolved_people"], 1)
        self.assertEqual(found["clusters"][0]["confidence"], "confirmed")
        self.assertIn("letterboxd", found["clusters"][0]["platforms"])

    def test_a_permutation_alone_is_two_people(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="handle", value="nottyler", source="maigret"),
        ])
        self.assertEqual(found["resolved_people"], 0)

    def test_a_permutation_with_corroboration_is_one_person_but_partial(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="handle", value="tyler_", source="maigret"),
            Entity(kind="email", value="tyler@gmail.com", source="pivot"),
        ])
        self.assertEqual(found["resolved_people"], 1)
        cluster = found["clusters"][0]
        self.assertEqual(cluster["confidence"], "partial")
        self.assertTrue(any("local-part" in line for line in cluster["evidence"]))

    def test_an_address_whose_local_part_matches_joins_partially(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="email", value="tyler@example.com", source="pivot"),
        ])
        self.assertEqual(found["clusters"][0]["confidence"], "partial")

    def test_a_different_local_part_never_joins(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="email", value="someone@example.com", source="pivot"),
        ])
        self.assertEqual(found["resolved_people"], 0)

    def test_dating_platforms_are_flagged_from_config(self):
        found = resolve.resolve([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="profile", value="tinder:tyler", source="maigret"),
        ], dating_platforms={"tinder", "hinge"})
        identifiers = found["clusters"][0]["identifiers"]
        self.assertTrue(any(i["dating"] for i in identifiers))

    def test_a_lone_identifier_is_not_a_resolution(self):
        found = resolve.resolve([Entity(kind="handle", value="tyler", source="maigret")])
        self.assertEqual(found["clusters"], [])
        self.assertEqual(found["identifiers"], 1)


class TestWorker(unittest.TestCase):
    def test_people_become_entities_and_a_signal(self):
        result = worker.collect("SB-RESOLVE-1", {}, _dossier([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="profile", value="letterboxd:tyler", source="letterboxd"),
        ]))
        self.assertIn("identity_cluster", [s.kind for s in result["signals"]])
        self.assertIn(("person", "tyler"), {(e.kind, e.value) for e in result["entities"]})
        self.assertEqual(result["audit"][0].status, "live")

    def test_nothing_to_join_is_reported_as_a_finding_not_a_failure(self):
        result = worker.collect("SB-RESOLVE-1", {}, _dossier([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="handle", value="nottyler", source="maigret"),
        ]))
        self.assertEqual(result["signals"], [])
        self.assertEqual(result["audit"][0].status, "live")
        self.assertIn("candidate, not a person", result["audit"][0].detail)

    def test_a_confirmed_cluster_makes_the_signal_confirmed(self):
        result = worker.collect("SB-RESOLVE-1", {}, _dossier([
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="profile", value="letterboxd:tyler", source="letterboxd"),
        ]))
        self.assertEqual(result["signals"][0].confidence, "confirmed")


class TestStaging(unittest.TestCase):
    def test_resolution_is_the_last_stage(self):
        self.assertEqual(queue.STAGES[-1], ["resolve"])
        self.assertEqual(queue.WORKERS[-1], "resolve")
        self.assertIn("resolve", tasks.WORKER_MODULES)

    def test_resolution_runs_after_every_collector_and_after_correlation(self):
        stage_of = {name: index for index, stage in enumerate(queue.STAGES) for name in stage}
        for earlier in ("pivot", "email_recon", "letterboxd", "spotify", "forensics"):
            self.assertLess(stage_of[earlier], stage_of["resolve"])


if __name__ == "__main__":
    unittest.main()
