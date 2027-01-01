"""stage 4: entity resolution. one person, many accounts, and the receipts for believing it.

the question stage 4 answers is not "are these the same person" as a verdict, it is "what
does the dossier actually join on". two things look like joins and are not:

  - a handle variant. `tyler` and `tyler_` resolve to different accounts often enough that
    treating the variant as identity would manufacture people out of thin air. a variant
    only joins a cluster when something else corroborates it.
  - co-occurrence. watching the same film or sharing a playlist is an association between
    two accounts, which is a finding in its own right, but it is not identity. those edges
    are kept in `associations` and never merged.

so the clusters here are built from identifier equality, and from email local-parts that
match a handle, and every cluster carries the edges that put it together. no model, no
scoring, no network.
"""

from __future__ import annotations

import dataclasses

from ..pivot import handle_variants

CONFIRMED = "confirmed"
PARTIAL = "partial"

DATING_HINT_KINDS = ("profile", "handle")


def _field(obj, name, default=None):
    """pydantic models and plain dicts both turn up here; ask once, in one place."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _canonical(kind: str, value: str) -> tuple[str, str]:
    """the identity of an identifier, independent of how a source spelled it."""
    text = (value or "").strip()
    if kind == "handle":
        return kind, text.lstrip("@").lower()
    if kind == "email":
        return kind, text.lower()
    if kind == "google_account":
        return "email", text.lower()
    if kind == "profile":
        platform, _, handle = text.partition(":")
        if handle:
            return kind, f"{platform.strip().lower()}:{handle.strip().lower()}"
        return kind, text.lower()
    return kind, text.lower()


def _platform(kind: str, value: str) -> str | None:
    if kind != "profile":
        return None
    platform = (value or "").split(":", 1)[0].strip().lower()
    return platform or None


@dataclasses.dataclass
class Node:
    key: str            # "<kind>:<canonical>"
    kind: str
    value: str          # canonical value
    raw: list[str]      # every spelling a source used
    sources: list[str]
    urls: list[str]
    implied: bool = False   # derived from a profile value, not returned by a source itself

    @property
    def platform(self) -> str | None:
        return _platform(self.kind, self.value)


@dataclasses.dataclass
class Edge:
    a: str
    b: str
    reason: str
    strength: str       # confirmed | partial


@dataclasses.dataclass
class Cluster:
    label: str
    confidence: str
    identifiers: list[dict]
    sources: list[str]
    platforms: list[str]
    evidence: list[str]
    basis: str = "handle_equality"

    @property
    def dating_platforms(self) -> list[str]:
        return sorted({i["platform"] for i in self.identifiers
                       if i.get("platform") and i.get("dating")})


def nodes(entities) -> list[Node]:
    """one node per identifier, however many sources mentioned it."""
    table: dict[str, Node] = {}
    for entity in entities or []:
        kind = _field(entity, "kind")
        value = _field(entity, "value")
        source = _field(entity, "source") or "unknown"
        url = _field(entity, "url")
        if not kind or not value:
            continue
        canonical_kind, canonical = _canonical(kind, str(value))
        key = f"{canonical_kind}:{canonical}"
        node = table.setdefault(key, Node(key=key, kind=canonical_kind, value=canonical,
                                          raw=[], sources=[], urls=[]))
        if str(value) not in node.raw:
            node.raw.append(str(value))
        if source not in node.sources:
            node.sources.append(source)
        if url and url not in node.urls:
            node.urls.append(url)
    # a profile like `letterboxd:tyler` carries the handle `tyler`. without this node the
    # dossier never joins at all on real cases, because collectors name platforms, not
    # handles. the node is marked implied so the cluster can say how it was reached.
    for node in list(table.values()):
        if node.kind != "profile":
            continue
        _, _, profile_handle = node.value.partition(":")
        if not profile_handle:
            continue
        key = f"handle:{profile_handle}"
        implied = table.get(key)
        if implied is None:
            table[key] = Node(key=key, kind="handle", value=profile_handle, raw=[profile_handle],
                              sources=list(node.sources), urls=[], implied=True)
        else:
            for source in node.sources:
                if source not in implied.sources:
                    implied.sources.append(source)
    return sorted(table.values(), key=lambda n: n.key)


def _local_part(email: str) -> str:
    return email.split("@", 1)[0].strip().lower()


def identity_edges(node_list: list[Node]) -> list[Edge]:
    """every join the dossier can actually support, with the reason it holds."""
    edges: list[Edge] = []
    handles = [n for n in node_list if n.kind == "handle"]
    emails = [n for n in node_list if n.kind == "email"]
    profiles = [n for n in node_list if n.kind == "profile"]

    # a handle and an email whose local part is that handle. partial on its own: plenty of
    # people use firstname@ and someone else owns the handle.
    for email in emails:
        local = _local_part(email.value)
        for handle in handles:
            if local and local == handle.value:
                edges.append(Edge(email.key, handle.key,
                                  f"email local-part '{local}' equals the handle", PARTIAL))

    # a profile on a platform whose value is that handle. the platform already names the
    # account, so this is equality rather than resemblance.
    for profile in profiles:
        _, _, profile_handle = profile.value.partition(":")
        for handle in handles:
            if profile_handle and profile_handle == handle.value:
                edges.append(Edge(profile.key, handle.key,
                                  f"{profile.platform} profile carries the handle", PARTIAL))

    # handle variants. never an edge on its own; see _mergeable.
    variant_of = {handle.key: set(handle_variants(handle.value)) for handle in handles}
    for a in handles:
        for b in handles:
            if a.key >= b.key:
                continue
            if b.value in variant_of[a.key] or a.value in variant_of[b.key]:
                edges.append(Edge(a.key, b.key,
                                  f"'{a.value}' and '{b.value}' are handle permutations", PARTIAL))
    return edges


def _corroborated(edges: list[Edge]) -> list[Edge]:
    """drop permutation-only joins: a variant needs a second, independent edge.

    this is the rule that stops `tyler` and `nottyler` becoming one person because a
    generator produced both strings.
    """
    permutation_pairs = {(e.a, e.b) for e in edges if "permutation" in e.reason}
    other_pairs = set()
    for edge in edges:
        if "permutation" in edge.reason:
            continue
        other_pairs.add(edge.a)
        other_pairs.add(edge.b)
    return [e for e in edges
            if "permutation" not in e.reason or (e.a in other_pairs or e.b in other_pairs)]


def clusters(node_list: list[Node], edges: list[Edge]) -> list[Cluster]:
    """union-find over the edges that survived corroboration."""
    parent: dict[str, str] = {node.key: node.key for node in node_list}

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    kept = _corroborated(edges)
    for edge in kept:
        root_a, root_b = find(edge.a), find(edge.b)
        if root_a != root_b:
            parent[root_b] = root_a

    grouped: dict[str, list[Node]] = {}
    for node in node_list:
        grouped.setdefault(find(node.key), []).append(node)

    by_key = {node.key: node for node in node_list}
    out: list[Cluster] = []
    for root, members in grouped.items():
        if len(members) < 2:
            continue  # a lone identifier is not a resolution, it is just the seed
        member_keys = {member.key for member in members}
        cluster_edges = [e for e in kept if e.a in member_keys and e.b in member_keys]
        sources_of = sorted({source for member in members for source in member.sources})
        inferred = any("local-part" in e.reason or "permutation" in e.reason for e in cluster_edges)
        # confirmed means "every platform in this cluster was verified by its own source and
        # nothing but handle equality joined them". it is a statement about the string, not
        # about a human, which is why the signal carries the note it does.
        confirmed = len(sources_of) >= 2 and not inferred and not any(m.implied and not m.sources for m in members)
        basis = ("handle_equality" if not inferred else
                 "local_part" if any("local-part" in e.reason for e in cluster_edges) else "permutation")
        handles = [m for m in members if m.kind == "handle"]
        label = max(handles, key=lambda h: len(h.sources)).value if handles else members[0].value
        sources = sorted({source for member in members for source in member.sources})
        platforms = sorted({m.platform for m in members if m.platform})
        evidence = [f"{by_key[e.a].raw[0]} <-> {by_key[e.b].raw[0]}: {e.reason}"
                    for e in cluster_edges[:8]]
        out.append(
            Cluster(
                label=label,
                confidence=CONFIRMED if confirmed else PARTIAL,
                identifiers=[{"key": m.key, "kind": m.kind, "value": m.raw[0],
                              "platform": m.platform, "sources": m.sources}
                             for m in members],
                sources=sources,
                platforms=platforms,
                basis=basis,
                evidence=evidence,
            )
        )
    return sorted(out, key=lambda c: (-len(c.identifiers), c.label))


def resolve(entities, dating_platforms=()) -> dict:
    """the whole stage as one deterministic call: nodes, edges, clusters."""
    node_list = nodes(entities)
    edges = identity_edges(node_list)
    found = clusters(node_list, edges)
    dating = {str(p).lower() for p in dating_platforms}
    payload = []
    for cluster in found:
        payload.append(
            {
                "label": cluster.label,
                "confidence": cluster.confidence,
                "identifiers": [
                    {**identifier,
                     "dating": bool(identifier.get("platform") in dating)}
                    for identifier in cluster.identifiers
                ],
                "sources": cluster.sources,
                "platforms": cluster.platforms,
                "basis": cluster.basis,
                "evidence": cluster.evidence,
            }
        )
    return {
        "identifiers": len(node_list),
        "edges": len(edges),
        "clusters": payload,
        "resolved_people": len(payload),
        "unresolved": len([n for n in node_list if n.key not in {e.a for e in edges} | {e.b for e in edges}]),
    }
