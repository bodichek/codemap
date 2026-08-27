"""
Faze 4, priprava: podgrafy po app (data/apps/<app>.graph.json) a plan davek
(data/batches.json) + odhad tokenu.

Davka = souvisla skupina souboru jedne app s ~batch_target_loc radky.
Jeden subagent = jedna davka. Idempotentni: uz hotove davky (`done`) se
neprepisuji, aby `resume` navazal presne tam, kde beh skoncil.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config  # noqa: E402

DATA = HERE / "data"
APPS = DATA / "apps"

# Priorita app pri vycerpani rozpoctu: entry-point app prvni,
# `_shared` a legacy posledni (pravidlo z promptu).
def app_priority(app_row, entry_counts):
    name = app_row["name"]
    if name == "_shared":
        return (9, -app_row["loc"])
    if any(k in name for k in ("legacy", "old", "v1", "tmp")):
        return (8, -app_row["loc"])
    return (0 if entry_counts.get(name) else 1, -app_row["loc"])


def main():
    cfg = load_config()
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    APPS.mkdir(parents=True, exist_ok=True)

    nodes = graph["nodes"]
    edges = graph["edges"]
    by_id = {n["id"]: n for n in nodes}
    target_loc = cfg["budget"].get("batch_target_loc", 3500)

    entry_ids = {e["id"] for e in graph["entry_points"]}
    entry_counts = defaultdict(int)
    for eid in entry_ids:
        n = by_id.get(eid)
        if n:
            entry_counts[n["app"]] += 1

    nodes_by_app = defaultdict(list)
    for n in nodes:
        nodes_by_app[n["app"]].append(n)

    # ---------------------------------------------------------------- podgrafy
    for app, app_nodes in nodes_by_app.items():
        ids = {n["id"] for n in app_nodes}
        inner, boundary = [], []
        for e in edges:
            s_in, t_in = e["source"] in ids, e["target"] in ids
            if s_in and t_in:
                inner.append(e)
            elif s_in or t_in:
                other = e["target"] if s_in else e["source"]
                boundary.append(dict(e, neighbour_app=by_id.get(other, {}).get("app")))

        # uzly seskupene PO SOUBORECH - subagent pracuje soubor po souboru
        per_file = defaultdict(list)
        for n in app_nodes:
            if n["type"] != "app":
                per_file[n["file"]].append(n)
        for f in per_file:
            per_file[f].sort(key=lambda n: (n["line"], n["id"]))

        # volajici/volani pro kazdy uzel app (subagent potrebuje `why`)
        callers = defaultdict(list)
        callees = defaultdict(list)
        for e in edges:
            if e["type"] in ("contains", "imports"):
                continue
            if e["target"] in ids:
                callers[e["target"]].append(e["source"])
            if e["source"] in ids:
                callees[e["source"]].append(e["target"])

        payload = {
            "app": app,
            "loc": sum(n["loc"] for n in app_nodes if n["type"] == "module"),
            "files": sorted(per_file.keys()),
            "entry_points": [e for e in graph["entry_points"]
                             if by_id.get(e["id"], {}).get("app") == app],
            "nodes_by_file": {f: per_file[f] for f in sorted(per_file)},
            "edges_inner": inner,
            "edges_boundary": boundary,
            "callers": {k: sorted(set(v))[:25] for k, v in callers.items()},
            "callees": {k: sorted(set(v))[:25] for k, v in callees.items()},
        }
        (APPS / (app + ".graph.json")).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    # ---------------------------------------------------------------- davky
    old = {}
    bpath = DATA / "batches.json"
    if bpath.exists():
        try:
            for b in json.loads(bpath.read_text(encoding="utf-8"))["batches"]:
                old[b["id"]] = b
        except (ValueError, KeyError):
            pass

    app_rows = {a["name"]: a for a in cfg["apps"]}
    ordered_apps = sorted(nodes_by_app,
                          key=lambda a: app_priority(
                              app_rows.get(a, {"name": a, "loc": 0}), entry_counts))

    batches = []
    for app in ordered_apps:
        files = sorted({n["file"] for n in nodes_by_app[app] if n["type"] != "app"})
        floc = {}
        fnodes = {}
        for n in nodes_by_app[app]:
            if n["type"] == "module":
                floc[n["file"]] = n["loc"]
            if n["type"] != "app":
                fnodes[n["file"]] = fnodes.get(n["file"], 0) + 1

        cur, cur_loc, idx = [], 0, 1
        def flush():
            nonlocal cur, cur_loc, idx
            if not cur:
                return
            bid = "%s-%02d" % (app, idx)
            prev = old.get(bid, {})
            batches.append({
                "id": bid, "app": app, "files": list(cur),
                "loc": cur_loc,
                "nodes": sum(fnodes.get(f, 0) for f in cur),
                "status": prev.get("status", "pending"),
                "described": prev.get("described", 0),
                "attempts": prev.get("attempts", 0),
                "note": prev.get("note", ""),
            })
            cur, cur_loc = [], 0
            idx += 1

        for f in files:
            n = floc.get(f, 0)
            if cur and cur_loc + n > target_loc:
                flush()
            cur.append(f)
            cur_loc += n
            if cur_loc >= target_loc:
                flush()
        flush()

    # ---------------------------------------------------------------- odhad
    for b in batches:
        b["est_in_tokens"] = b["loc"] * 12
        b["est_out_tokens"] = b["nodes"] * 60
        b["est_tokens"] = b["est_in_tokens"] + b["est_out_tokens"]

    total = sum(b["est_tokens"] for b in batches)
    budget = cfg["budget"]
    payload = {
        "generated_from": "data/graph.json",
        "batch_target_loc": target_loc,
        "totals": {
            "batches": len(batches),
            "files": sum(len(b["files"]) for b in batches),
            "loc": sum(b["loc"] for b in batches),
            "nodes": sum(b["nodes"] for b in batches),
            "est_tokens": total,
            "max_batches": budget.get("max_batches"),
            "max_estimated_tokens": budget.get("max_estimated_tokens"),
            "over_budget": total > budget.get("max_estimated_tokens", 10 ** 12),
        },
        "batches": batches,
    }
    bpath.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                     encoding="utf-8")

    print("[batches] %d davek, %d souboru, %d radku, %d uzlu"
          % (len(batches), payload["totals"]["files"], payload["totals"]["loc"],
             payload["totals"]["nodes"]))
    print("[batches] odhad tokenu: %s (rozpocet %s) -> %s"
          % ("{:,}".format(total),
             "{:,}".format(budget.get("max_estimated_tokens", 0)),
             "PREKROCENO" if payload["totals"]["over_budget"] else "vejde se"))
    per_app = defaultdict(lambda: [0, 0, 0])
    for b in batches:
        per_app[b["app"]][0] += 1
        per_app[b["app"]][1] += b["nodes"]
        per_app[b["app"]][2] += b["est_tokens"]
    print("   %-16s %6s %7s %12s" % ("app", "davek", "uzlu", "odhad tokenu"))
    for app in ordered_apps:
        d = per_app[app]
        print("   %-16s %6d %7d %12s" % (app, d[0], d[1], "{:,}".format(d[2])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
