"""terminal intake desk. this is the voice call, minus the voice.

    python3 -m desk.chat                       # interactive, you are the caller
    python3 -m desk.chat --once "he liked a 2021 photo at 1:43am, github is @torvalds"
"""

from __future__ import annotations

import argparse
import sys

from .agent import Desk
from .tools import IntakeDesk

BANNER = """thesleuthbooth
hello, you've reached thesleuthbooth. how can we help you?
(ctrl-d to hang up)
"""


def main() -> int:
    parser = argparse.ArgumentParser(prog="desk")
    parser.add_argument("--once", help="single caller turn, print the desk reply, exit")
    parser.add_argument("--model", help="override the live model")
    parser.add_argument("--quiet", action="store_true", help="hide tool traces")
    parser.add_argument("--caller", default="local",
                        help="caller id for session memory; the same caller and subject reuses the last collection")
    args = parser.parse_args()

    desk = Desk(desk=IntakeDesk(caller=args.caller), model=args.model)

    if args.once:
        reply = desk.say(args.once)
        print(reply)
        if not args.quiet:
            for step in desk.transcript:
                if step["role"] == "tool":
                    print(f"  [{step['name']}] {str(step['result'])[:300]}", file=sys.stderr)
        return 0

    print(BANNER)
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\ndesk> call ended. the file stays open.")
            return 0
        if not line:
            continue
        if line in ("quit", "exit", "bye"):
            print("desk> call ended. the file stays open.")
            return 0
        reply = desk.say(line)
        print(f"desk> {reply}\n")


if __name__ == "__main__":
    raise SystemExit(main())
