"""the intake loop: persona + tools + one model, no orchestration framework."""

from __future__ import annotations

import json

from . import llm
from .persona import SYSTEM
from .tools import TOOL_SPECS, IntakeDesk


class Desk:
    def __init__(self, desk: IntakeDesk | None = None, model: str | None = None):
        self.desk = desk or IntakeDesk()
        self.model = model
        self.messages: list[dict] = [{"role": "system", "content": SYSTEM}]
        self.transcript: list[dict] = []

    def say(self, caller_text: str, max_hops: int = 5) -> str:
        """one caller turn in, one desk turn out. tool calls resolve inline."""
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
