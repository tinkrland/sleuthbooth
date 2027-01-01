"""end-to-end demo over the real http contract, in-process.

    python3 -m engine.demo torvalds --candidates dave --depth surface

exercises POST /api/cases/start, polls GET /api/cases/{id}/intel, prints the dossier.
the point is to prove the two-tier split: tier 1 returns fast, the dossier fills in later.
"""

from __future__ import annotations

import argparse
import json
import time

from fastapi.testclient import TestClient

from engine.api import app


def main() -> int:
    parser = argparse.ArgumentParser(prog="engine.demo")
    parser.add_argument("seed")
    parser.add_argument("--candidates", nargs="*", default=[])
    parser.add_argument("--depth", default="surface", choices=["surface", "standard", "deep"])
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--json", action="store_true", help="dump the full dossier")
    args = parser.parse_args()

    client = TestClient(app)
    started = time.time()

    response = client.post("/api/cases/start", json={
        "seed": args.seed,
        "candidates": args.candidates,
        "depth": args.depth,
    })
    response.raise_for_status()
    start = response.json()
    tier1_ms = int((time.time() - started) * 1000)

    print(f"case        {start['case_id']}")
    print(f"tier 1      {tier1_ms}ms  (budget 800ms)")
    print(f"surface     resolved={start['surface']['resolved']} handle={start['surface']['handle']} "
          f"followers={start['surface']['followers']}")
    print(f"bio         {(start['surface']['bio'] or '-')[:90]}")
    print(f"avatar tags {start['surface']['avatar_tags'] or '(pending, cached only)'}")
    print(f"dispatched  {', '.join(start['dispatched'])}")
    caps = client.get("/api/capabilities").json()["osint"]
    reachable = [name for name, entry in caps.items() if entry["reachable"]]
    dormant = [name for name, entry in caps.items() if not entry["implemented"]]
    print(f"capability  {len(reachable)}/{len(caps)} reachable ({', '.join(reachable)})")
    print(f"dormant     {', '.join(dormant)} (skeletons: no honest route yet)")
    print(f"expires     {start['expires_at']}")

    deadline = time.time() + args.timeout
    status = start["status"]
    while status == "running" and time.time() < deadline:
        time.sleep(1.0)
        intel = client.get(start["poll"]).json()
        status = intel["status"]
        workers = intel["progress"]["workers"]
        line = " ".join(f"{name}:{state[0]}" for name, state in workers.items())
        print(f"  [{intel['progress']['done']}/{intel['progress']['total']}] {line}", end="\r")
    print()

    dossier = client.get(f"/api/cases/{start['case_id']}/dossier.json").json()
    score = dossier.get("score") or {}
    print(f"status      {dossier['status']}")
    print(f"elapsed     {dossier['progress'].get('elapsed_ms')}ms total")
    print(f"entities    {len(dossier['entities'])}  signals {len(dossier['signals'])}")
    print(f"score       {score.get('value')}/100 ({score.get('band')})")
    for indicator in score.get("indicators") or []:
        print(f"  +{indicator['weight']:<3} {indicator['label']}")
        for evidence in indicator["evidence"][:2]:
            print(f"        {evidence}")
    resolved = next((s for s in dossier["signals"] if s["kind"] == "identity_cluster"), None)
    if resolved:
        observed = resolved["observed"]
        print(f"resolved    {observed['resolved_people']} person(s) from {observed['identifiers']} "
              f"identifier(s), {observed['edges']} edge(s)")
    print("verdict     " + (dossier.get("verdict") or ""))
    if dossier.get("pinned"):
        print(f"pinned      {dossier['pinned'].get('handle')} "
              f"({dossier.get('excluded_entities', 0)} entity(s) excluded, "
              f"{len(dossier.get('excluded') or [])} handle(s) ruled out)")
    elif len(dossier.get("entities") or []) > 1:
        handles = {e["value"] for e in dossier["entities"] if e["kind"] == "handle"}
        if len(handles) > 1:
            print(f"candidates  {len(handles)} handle(s) found; pin one with "
                  f"POST /api/cases/{dossier['case_id']}/pin")
    print("audit:")
    for entry in dossier["source_audit"]:
        print(f"  {entry['status']:<11} {entry['source']:<22} {entry['detail'][:80]}")
    if dossier.get("prior_lore"):
        print(f"prior lore  {len(dossier['prior_lore'])} earlier case(s) on this seed")

    if args.json:
        print(json.dumps(dossier, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
