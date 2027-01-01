"""the intake loop: persona + tools + one model, no orchestration framework."""

from __future__ import annotations

import json

from . import glossary, llm
from .persona import SYSTEM

VOCAB_NOTE = """vocabulary note, for you only, never read aloud. the caller used terms this desk has
definitions for. use them to name the pattern in the caller's own language, once, then return to
evidence. a word is not a finding.
{terms}
rule: where the note says caller report only, say that out loud when you lean on it."""


def _vocabulary_note(grounding: list[dict]) -> str:
    lines = []
    for item in grounding:
        lines.append(
            f"- {item['term']} ({item['pattern']}: {item['pattern_means']}). "
            f"read: {item['read']}. in public data: {item['signal']}."
            + (f" route it through {item['route']}." if item["route"] else "")
        )
    return VOCAB_NOTE.format(terms="\n".join(lines))
from .tools import TOOL_SPECS, IntakeDesk


class Desk:
    def __init__(self, desk: IntakeDesk | None = None, model: str | None = None):
        self.desk = desk or IntakeDesk()
        self.model = model
        self.messages: list[dict] = [{"role": "system", "content": SYSTEM}]
        self.transcript: list[dict] = []

    def say(self, caller_text: str, max_hops: int = 5) -> str:
        """one caller turn in, one desk turn out. tool calls resolve inline."""
        grounding = glossary.read_for(caller_text)
        if grounding:
            self.messages.append({"role": "system", "content": _vocabulary_note(grounding)})
            self.transcript.append({"role": "grounding", "terms": [item["term"] for item in grounding],
                                    "patterns": [item["pattern"] for item in grounding]})
        self.messages.append({"role": "user", "content": caller_text})
        self.transcript.append({"role": "caller", "content": caller_text})

        for _ in range(max_hops):
            message = llm.chat(self.messages, tools=TOOL_SPECS, model=self.model)
            calls = message.get("tool_calls") or []
            if not calls:
                text = (message.get("content") or "").strip()
                self.messages.append({"role": "assistant", "content": text})
                self.transcript.append({"role": "desk", "content": text})
                return text

            self.messages.append(
                {"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}
            )
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self.desk.dispatch(name, args)
                self.transcript.append({"role": "tool", "name": name, "args": args, "result": result})
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", name),
                        "content": json.dumps(result)[:4000],
                    }
                )

        fallback = "that took longer than it should have. say it again, shorter."
        self.messages.append({"role": "assistant", "content": fallback})
        self.transcript.append({"role": "desk", "content": fallback})
        return fallback
