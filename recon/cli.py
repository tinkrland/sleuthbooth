"""run collection straight from the shell, no model involved.

    python3 -m recon.cli torvalds
    python3 -m recon.cli torvalds --sources github,bluesky --brief
"""

from __future__ import annotations

import argparse
import json
import pathlib

from .signals import Docket
from .sources import CAPABILITY, collect_all


def main() -> int:
    parser = argparse.ArgumentParser(prog="recon")
    parser.add_argument("handle")
    parser.add_argument("--sources", help="comma separated subset")
    parser.add_argument("--brief", action="store_true", help="also render the situation report")
    parser.add_argument("--json", action="store_true", help="dump the raw docket")
    parser.add_argument("--quiet-since", metavar="ISO",
                        help="when the caller says the subject last replied; makes counter movement "
                             "while quiet a finding instead of a number")
    args = parser.parse_args()

    docket = Docket(args.handle.strip().lstrip("@"))
    only = [s.strip() for s in args.sources.split(",")] if args.sources else None
    tried = collect_all(docket, docket.subject, only=only, quiet_since=args.quiet_since)

    print(f"subject {docket.subject}  sources tried: {', '.join(tried)}")
    for sig in docket.signals:
        mark = {"confirmed": "+", "partial": "~", "blocked": "x", "unavailable": "-"}.get(sig.confidence, "?")
        print(f"  {mark} {sig.source:<12} {sig.kind:<9} {sig.confidence}")
        if sig.note:
            print(f"      note: {sig.note}")

    if args.json:
        print(json.dumps(docket.to_dict(), indent=2)[:6000])

    if args.brief:
        from brief.analyse import analyse
        from brief.render import render, _case_id

        findings = analyse(docket)
        markdown = render(docket, findings)
        pathlib.Path("briefings").mkdir(exist_ok=True)
        out = pathlib.Path("briefings") / f"{_case_id(docket)}.md"
        out.write_text(markdown)
        print(f"\nbriefing -> {out}\n")
        print(markdown)

    if not any(s.confidence == "confirmed" for s in docket.signals):
        print("\nnothing confirmed. reachable sources:",
              ", ".join(k for k, v in CAPABILITY.items() if v[0] == "live"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
