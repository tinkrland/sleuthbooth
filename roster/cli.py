"""the front desk's paperwork, from the shell. no model involved.

    python3 -m roster.cli clients
    python3 -m roster.cli who +447700900123
    python3 -m roster.cli docket emma
    python3 -m roster.cli add emma joshua --alias josh_92 --alias github:joshua
    python3 -m roster.cli mute emma aron --why "over since october"
    python3 -m roster.cli profile emma joshua
    python3 -m roster.cli call emma --subject joshua --note "rang about the story"

every command prints what it did and exits 0, or prints the reason and exits 1.
"""

from __future__ import annotations

import argparse
import json

from .registry import STATUSES, Registry


def _target(reg: Registry, client: str, label: str):
    target = reg.target(client, label)
    if target is None:
        raise SystemExit(f"no target '{label}' on {client}'s docket. python3 -m roster.cli docket {client}")
    return target


def _live(case_id: str) -> dict | None:
    """the dossier, if the engine is importable and the case is still inside its ttl."""
    try:
        from engine.store import store

        dossier = store().load(case_id)
    except Exception:
        return None
    if dossier is None:
        return None
    score = dossier.score
    return {
        "score": getattr(score, "value", None) if score else None,
        "band": getattr(score, "band", None) if score else None,
        "status": dossier.status,
        "signals": len(dossier.signals),
        "sources": sorted({s.worker for s in dossier.signals}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roster", description="who called, whose docket, which target")
    parser.add_argument("--db", help="roster sqlite path (default: $SLEUTH_ROSTER_DB or .state/roster.sqlite3)")
    parser.add_argument("--json", action="store_true", help="dump the raw structure")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("clients", help="everyone who has rung the desk")

    who = sub.add_parser("who", help="resolve a number, email or handle to a client")
    who.add_argument("alias")

    docket = sub.add_parser("docket", help="one client's board: active, muted, closed")
    docket.add_argument("client")

    call = sub.add_parser("call", help="log a call against a client")
    call.add_argument("client")
    call.add_argument("--subject", default="")
    call.add_argument("--note", default="")
    call.add_argument("--channel", default="voice")

    add = sub.add_parser("add", help="put a target on the docket")
    add.add_argument("client")
    add.add_argument("label")
    add.add_argument("--alias", action="append", default=[], help="handle, email or number for them")
    add.add_argument("--note", default="")

    for name, help_text in (("mute", "take a target off the active board, keep the file"),
                            ("unmute", "put a muted target back"),
                            ("close", "finish a file without deleting it")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("client")
        cmd.add_argument("label")
        cmd.add_argument("--why", default="")

    note = sub.add_parser("note", help="file something the client said, in their words")
    note.add_argument("client")
    note.add_argument("label")
    note.add_argument("body")
    note.add_argument("--kind", default="context")
    note.add_argument("--url", default=None)

    profile = sub.add_parser("profile", help="one target's file")
    profile.add_argument("client")
    profile.add_argument("label")

    link = sub.add_parser("link", help="file an engine case id on a target")
    link.add_argument("client")
    link.add_argument("label")
    link.add_argument("case_id")

    args = parser.parse_args(argv)
    reg = Registry(args.db) if args.db else Registry()

    if args.cmd == "clients":
        rows = reg.clients()
        if args.json:
            print(json.dumps(rows, indent=2))
            return 0
        if not rows:
            print("nobody has called yet.")
            return 0
        for row in rows:
            print(f"  {row['client_id']:<14} calls {row['calls']:<3} last {row['last_seen'] or '-'}"
                  f"  aliases {', '.join(row['aliases']) or '-'}")
        return 0

    if args.cmd == "who":
        row = reg.who_called(args.alias)
        if row is None:
            print(f"{args.alias} does not resolve to anyone.")
            return 1
        print(json.dumps(row, indent=2) if args.json else
              f"{args.alias} -> {row['client_id']} ({row['name']}), {row['calls']} calls, last {row['last_seen']}")
        return 0

    if args.cmd == "docket":
        board = reg.docket(args.client)
        if board is None:
            print(f"no client '{args.client}'. try: python3 -m roster.cli add {args.client} <name>")
            return 1
        if args.json:
            print(json.dumps(board, indent=2))
            return 0
        client = board["client"]
        print(f"{client['client_id']} ({client['name']})  calls {client['calls']}  last {client['last_seen'] or '-'}")
        if client["notes"]:
            print(f"  about: {client['notes']}")
        for status in STATUSES:
            rows = board["targets"][status]
            print(f"  {status} ({len(rows)})")
            for target in rows:
                when = target["last_checked"] or "never collected"
                score = f"score {target['last_score']}" if target["last_score"] is not None else ""
                line = target["status_note"] or target.get("last_note") or ""
                why = f"  -- {line}" if line else ""
                print(f"    {target['label']:<12} checks {target['checks']:<2} {when} {score}{why}")
        return 0

    if args.cmd == "call":
        row = reg.touch(args.client, subject=args.subject, note=args.note, channel=args.channel)
        print(f"{row['client_id']}: call {row['calls']} logged at {row['last_seen']}")
        return 0

    if args.cmd == "add":
        target = reg.add_target(args.client, args.label, aliases=args.alias, note=args.note)
        print(f"{target['label']} on {target['client_id']}'s docket as {target['status']}"
              f" ({target['target_id']}), aliases {', '.join(target['aliases']) or '-'}")
        return 0

    if args.cmd in ("mute", "unmute", "close"):
        target = _target(reg, args.client, args.label)
        status = {"mute": "muted", "unmute": "active", "close": "closed"}[args.cmd]
        updated = reg.set_status(target["target_id"], status, args.why)
        kept = len(reg.profile(updated["target_id"])["cases"])
        print(f"{updated['label']} is now {updated['status']}"
              f"{' -- ' + args.why if args.why else ''}. {kept} case(s) kept on file.")
        return 0

    if args.cmd == "note":
        target = _target(reg, args.client, args.label)
        reg.note(target["target_id"], args.body, kind=args.kind, url=args.url)
        print(f"filed on {target['label']}: {args.body}")
        return 0

    if args.cmd == "profile":
        target = _target(reg, args.client, args.label)
        prof = reg.profile(target["target_id"])
        if prof["cases"]:
            newest = prof["cases"][0]["case_id"]
            live = _live(newest)
            if live:
                prof = reg.attach_live(prof, _DossierView(newest, live))
        if args.json:
            print(json.dumps(prof, indent=2))
            return 0
        print(prof["summary"])
        for case in prof["cases"]:
            print(f"  case {case['case_id']}  {case['filed_at']}  {case['status'] or '-'}"
                  f"  score {case['score'] if case['score'] is not None else '-'}  signals {case['signals']}")
        for note in prof["notes"]:
            print(f"  note {note['at']}  [{note['kind']}] {note['body']}")
        for step in prof["status_history"]:
            print(f"  status {step['at']}  {step['status']}  {step['note']}")
        return 0

    if args.cmd == "link":
        target = _target(reg, args.client, args.label)
        live = _live(args.case_id) or {}
        prof = reg.link_case(target["target_id"], args.case_id, seed=target["label"],
                             score=live.get("score"), band=live.get("band"),
                             status=live.get("status"), signals=live.get("signals"),
                             sources=live.get("sources"))
        print(f"{args.case_id} filed on {target['label']}. checks {prof['target']['checks']}.")
        return 0

    parser.error(f"unknown command {args.cmd}")
    return 2


class _DossierView:
    """the three fields attach_live reads, so the cli never imports the engine schema."""

    def __init__(self, case_id: str, live: dict):
        self.case_id = case_id
        self.status = live.get("status")
        self.score = _Score(live.get("score"), live.get("band"))
        self.created_at = None
        self.expires_at = None
        self.signals = [None] * int(live.get("signals") or 0)


class _Score:
    def __init__(self, value, band):
        self.value = value
        self.band = band


if __name__ == "__main__":
    raise SystemExit(main())
