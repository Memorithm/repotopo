"""Paths from entry points to answers, with the evidence of every hop.

An entry is an executable or example (preferably a declared product entry
or one launched by a workflow); an answer is any module, by default the
profile's `responses`. A path is a chain of declared links; each hop carries
its code location and its six evidence axes, and the first hop whose chosen
axis is failed, absent, stale or unknown is the path's break (partial
evidence is shown, not counted as a break).
"""

import collections

from .evidence import AXES, BREAK


def adjacency(report):
    g = report["graph"]
    adj = collections.defaultdict(set)
    for a, b, _n in g["edges"]:
        adj[a].add(b)
    for t in g["targets"]:
        for m in t["uses"]:
            adj[t["id"]].add(m)
    return adj


def entries(report):
    """Entry points, best first: product, launched by a workflow, others."""
    rank = {"produit": 0, "workflow": 1}
    ts = [t for t in report["graph"]["targets"] if t["kind"] in ("bin", "example") and t["uses"]]
    return [t["id"] for t in sorted(ts, key=lambda t: (rank.get(t.get("status"), 2), t["id"]))]


def resolve_id(report, q):
    """Exact id, else a unique id containing `q` (modules and targets)."""
    if not q:
        return None
    ids = [n["id"] for n in report["graph"]["nodes"]] + [t["id"] for t in report["graph"]["targets"]]
    if q in ids:
        return q
    low = q.lower()
    hits = [i for i in ids if i.lower().endswith(low) or i.lower().endswith(":" + low)] or [i for i in ids if low in i.lower()]
    return hits[0] if len(hits) == 1 else (sorted(hits, key=len)[0] if hits else None)


def shortest(adj, src, dst, k=5, max_nodes=50000):
    """Up to `k` shortest paths src -> dst (lists of ids)."""
    if src == dst:
        return [[src]]
    dist, parents, queue = {src: 0}, collections.defaultdict(list), collections.deque([src])
    while queue and len(dist) < max_nodes:
        x = queue.popleft()
        if dst in dist and dist[x] >= dist[dst]:
            break
        for y in sorted(adj.get(x, ())):
            if y not in dist:
                dist[y] = dist[x] + 1
                parents[y].append(x)
                queue.append(y)
            elif dist[y] == dist[x] + 1:
                parents[y].append(x)
    if dst not in dist:
        return []
    out = []

    def back(node, acc):
        if len(out) >= k:
            return
        if node == src:
            out.append([src] + acc[::-1])
            return
        for p in parents[node]:
            back(p, acc + [node])

    back(dst, [])
    return out


def hop(report, a, b, axis):
    key = f"{a}>{b}"
    info = report["graph"].get("edge_info", {}).get(key)
    axes = (report.get("axes") or {}).get("edges", {}).get(key, {})
    full = {x: axes.get(x, {"s": "unknown"}) for x in AXES}
    if info and "declared" not in axes:
        full["declared"] = {"s": "proven", "ref": {"path": info[0], "line": info[1]}}
    return {"from": a, "to": b, "path": info[0] if info else None, "line": info[1] if info else None,
            "how": info[2] if info and len(info) > 2 else None, "axes": full,
            "state": full.get(axis, {}).get("s", "unknown")}


def find(report, src, dst, axis="observed", k=5):
    """Paths with hops and first break on `axis`."""
    adj = adjacency(report)
    a, b = resolve_id(report, src), resolve_id(report, dst)
    if not a or not b:
        raise LookupError(f"unknown node: {src if not a else dst}")
    out = []
    for p in shortest(adj, a, b, k=k):
        hops = [hop(report, x, y, axis) for x, y in zip(p, p[1:])]
        brk = next((i for i, h in enumerate(hops) if h["state"] in BREAK), None)
        out.append({"nodes": p, "hops": hops, "break": brk, "length": len(hops)})
    return {"from": a, "to": b, "axis": axis, "paths": out}
