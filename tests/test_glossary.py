"""offline tests for the vocabulary layer: definitions, matching, and what the desk is told.

the glossary earns its place only if it changes what the desk says, so the last test here is the
one that matters: a caller turn containing dating vocabulary must arrive with grounding attached,
and a caller turn without any must not.
"""

from __future__ import annotations

import pathlib
import unittest
from unittest import mock

from desk import glossary
from desk.agent import Desk, _vocabulary_note
from desk.tools import TOOL_SPECS

CALLER = ("we've been in a situationship for four months. he soft launched me but never posted my face. "
          "he's orbiting my stories and left me on read twice, then double texted at 2am. "
          "my friend says it's breadcrumbing and benching, and honestly the talking stage never ended.")


class TestTable(unittest.TestCase):
    def test_every_term_is_sourced_and_classified(self):
        for term in glossary.TERMS:
            with self.subTest(term=term.term):
                self.assertIn(term.pattern, glossary.PATTERNS)
                self.assertIn(term.source, glossary.SOURCES)
                self.assertTrue(glossary.SOURCES[term.source].startswith("https://"))
                for field in ("meaning", "read", "signal"):
                    self.assertTrue(getattr(term, field).strip(), f"{term.term} has an empty {field}")

    def test_terms_are_unique(self):
        names = [term.term for term in glossary.TERMS]
        self.assertEqual(len(names), len(set(names)))

    def test_no_alias_shadows_another_term(self):
        owners: dict[str, str] = {}
        for term in glossary.TERMS:
            for alias in {term.term, *term.aliases}:
                self.assertNotIn(alias, owners, f"'{alias}' claimed by both {owners.get(alias)} and {term.term}")
                owners[alias] = term.term

    def test_every_route_is_a_real_desk_tool(self):
        tools = {spec["function"]["name"] for spec in TOOL_SPECS}
        for term in glossary.TERMS:
            if term.route:
                with self.subTest(term=term.term):
                    self.assertIn(term.route, tools)


class TestMatching(unittest.TestCase):
    def test_a_real_caller_turn_is_understood(self):
        found = [term.term for term in glossary.terms_in(CALLER)]
        for expected in ("situationship", "soft launch", "orbiting", "left on read",
                         "double texting", "breadcrumbing", "benching", "talking stage"):
            self.assertIn(expected, found)

    def test_inflections_count(self):
        found = [term.term for term in glossary.terms_in("soft-launching, benched, ghosted, pocketed, orbiting")]
        self.assertEqual(found, ["soft launch", "benching", "ghosting", "pocketing", "orbiting"])

    def test_plain_speech_matches_nothing(self):
        self.assertEqual(glossary.terms_in("he works at a bank and likes hiking on sunday"), [])

    def test_a_term_is_counted_once_however_often_it_is_used(self):
        found = [term.term for term in glossary.terms_in("situationship, situationship, situationships")]
        self.assertEqual(found, ["situationship"])

    def test_longest_phrase_wins(self):
        found = [term.term for term in glossary.terms_in("the talking stage, then a soft launch")]
        self.assertEqual(found, ["talking stage", "soft launch"])

    def test_lookup_by_alias(self):
        self.assertEqual(glossary.lookup("on the bench").term, "benching")
        self.assertIsNone(glossary.lookup("not a term"))


class TestGrounding(unittest.TestCase):
    def test_read_for_carries_the_read_and_the_source(self):
        grounding = glossary.read_for("he's orbiting me")
        self.assertEqual(grounding[0]["term"], "orbiting")
        self.assertEqual(grounding[0]["route"], "check_asymmetry")
        self.assertTrue(grounding[0]["source"].startswith("https://"))

    def test_patterns_are_deduplicated_in_order(self):
        self.assertEqual(glossary.patterns_in("breadcrumbing then orbiting then benching"),
                         ["low_effort", "roster_management"])

    def test_the_note_says_which_claims_are_caller_report_only(self):
        note = _vocabulary_note(glossary.read_for("he breadcrumbed me"))
        self.assertIn("caller report only", note)
        self.assertIn("a word is not a finding", note)


class TestDeskUsesIt(unittest.TestCase):
    def _reply(self):
        return {"content": "understood. handle?", "tool_calls": []}

    def test_vocabulary_reaches_the_model_as_grounding(self):
        desk = Desk(desk=mock.Mock())
        with mock.patch("desk.agent.llm.chat", return_value=self._reply()) as chat:
            desk.say(CALLER)
        system_notes = [m["content"] for m in desk.messages
                        if m["role"] == "system" and m["content"].startswith("vocabulary note, for you only")]
        self.assertEqual(len(system_notes), 1)
        self.assertIn("situationship", system_notes[0])
        self.assertEqual(desk.transcript[0]["role"], "grounding")
        self.assertIn("orbiting", desk.transcript[0]["terms"])
        self.assertTrue(chat.called)

    def test_plain_talk_gets_no_grounding(self):
        desk = Desk(desk=mock.Mock())
        with mock.patch("desk.agent.llm.chat", return_value=self._reply()):
            desk.say("his handle is the same as his github")
        self.assertEqual([m for m in desk.messages
                          if m["role"] == "system" and m["content"].startswith("vocabulary note, for you only")], [])
        self.assertEqual(desk.transcript[0]["role"], "caller")


class TestRenderedDoc(unittest.TestCase):
    def test_the_committed_glossary_matches_the_table(self):
        path = pathlib.Path(__file__).resolve().parent.parent / "research" / "GLOSSARY.md"
        self.assertTrue(path.exists(), "run python3 -m desk.glossary")
        self.assertEqual(path.read_text(), glossary.to_markdown(),
                         "research/GLOSSARY.md is stale: run python3 -m desk.glossary")


if __name__ == "__main__":
    unittest.main()
