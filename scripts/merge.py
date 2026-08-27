"""
Slouceni popisku ze vsech davek -> data/descriptions.json + docs/COVERAGE.md
a finalni docs/BLIND_SPOTS.md.

Kolize id: vyhrava vyssi confidence; pri shode novejsi soubor. Kolize se hlasi.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE  # noqa: E402

DATA = HERE / "data"
DOCS = HERE / "docs"

CONF_RANK = {"low": 1, "template": 2, "medium": 3, "high": 4}

FLAG_POPIS = {
    "unreachable": "Nedosazitelne z zadneho entry pointu (vcetne signalu a tasku).",
    "orphan": "Zadna hrana dovnitr ani ven (mimo entry pointy).",
    "dead_vulture": "vulture to oznacil za nepouzite s confidence >= 60 %.",
    "god_node": "Stupen (in+out) v hornich 2 % - uzel, pres ktery vede vse.",
    "undocumented": "Bez docstringu.",
    "high_complexity": "Cyklomaticka slozitost (radon CC) >= 15.",
    "isolated_community": "Komunita s <= 2 hranami ven.",
    "low_confidence_edges": "Vic nez 50 % hran ma confidence < 0.5 - statika si neni jista.",
    "cross_app_tangle": "Modul ma hrany do >= 4 jinych app - nejasna hranice.",
    "orphan_model": "Django model bez FK dovnitr i ven a bez pouziti ve view/serializeru.",
    "unrouted_view": "View, na ktere nevede zadna `route` hrana.",
    "not_installed": "App neni v INSTALLED_APPS.",
    "parse_error": "Soubor se nepodarilo naparsovat.",
}


def merge_descriptions():
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    merged, collisions, sources = {}, [], {}

    def put(nid, rec, src, mtime):
        if nid in merged:
            old_rank = CONF_RANK.get(merged[nid].get("confidence"), 0)
            new_rank = CONF_RANK.get(rec.get("confidence"), 0)
            if new_rank < old_rank:
                collisions.append((nid, sources[nid], src, "ponechan puvodni"))
                return
            if new_rank == old_rank and mtime <= sources.get(nid + "@mtime", 0):
                collisions.append((nid, sources[nid], src, "ponechan novejsi"))
                return
            collisions.append((nid, sources[nid], src, "prepsan"))
        merged[nid] = rec
        sources[nid] = src
        sources[nid + "@mtime"] = mtime

    # 1) sablony (nejnizsi priorita krome `low`)
    tp = DATA / "descriptions_template.json"
    if tp.exists():
        for nid, rec in json.loads(tp.read_text(encoding="utf-8")).items():
            put(nid, rec, "templates.py", tp.stat().st_mtime)

    # 2) souhrnne uzly app (skladane z docs/apps/*.md)
    ap = DATA / "descriptions_apps.json"
    if ap.exists():
        for nid, rec in json.loads(ap.read_text(encoding="utf-8")).items():
            put(nid, rec, "app_descriptions.py", ap.stat().st_mtime)

    # 3) davky od subagentu
    ddir = DATA / "descriptions"
    if ddir.exists():
        for f in sorted(ddir.rglob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                print("[merge] POSKOZENY JSON, preskakuji: %s" % f)
                continue
            if not isinstance(data, dict):
                continue
            for nid, rec in data.items():
                if not isinstance(rec, dict) or "what" not in rec:
                    continue
                rec.setdefault("confidence", "medium")
                rec["source"] = f.parent.name + "/" + f.stem
                put(nid, rec, str(f.relative_to(HERE)), f.stat().st_mtime)

    for k in [k for k in sources if k.endswith("@mtime")]:
        sources.pop(k)

    (DATA / "descriptions.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    return graph, merged, collisions


def write_coverage(graph, merged, collisions):
    nodes = graph["nodes"]
    all_ids = [n["id"] for n in nodes]
    described = [nid for nid in all_ids if nid in merged]
    missing = [nid for nid in all_ids if nid not in merged]

    by_conf = defaultdict(int)
    overridden = 0
    for nid in described:
        by_conf[merged[nid].get("confidence", "?")] += 1
        if merged[nid].get("overridden_template"):
            overridden += 1

    by_id = {n["id"]: n for n in nodes}
    missing_by_file = defaultdict(list)
    for nid in missing:
        missing_by_file[by_id[nid]["file"]].append(nid)

    pct = 100.0 * len(described) / max(len(all_ids), 1)
    L = ["# COVERAGE - pokryti popisky", ""]
    L.append("| polozka | pocet |")
    L.append("|---|---:|")
    L.append("| uzlu celkem | %d |" % len(all_ids))
    L.append("| **popsano** | **%d (%.1f %%)** |" % (len(described), pct))
    L.append("| popsano modelem (high) | %d |" % by_conf.get("high", 0))
    L.append("| popsano modelem (medium) | %d |" % by_conf.get("medium", 0))
    L.append("| popsano modelem (low) | %d |" % by_conf.get("low", 0))
    L.append("| popsano sablonou | %d |" % by_conf.get("template", 0))
    L.append("| prepsanych sablon | %d |" % overridden)
    L.append("| **chybi** | **%d** |" % len(missing))
    L.append("")

    if missing:
        L.append("## Chybejici popisky po souborech")
        L.append("")
        for f in sorted(missing_by_file, key=lambda x: -len(missing_by_file[x])):
            ids = missing_by_file[f]
            L.append("### `%s` (%d)" % (f, len(ids)))
            L.append("")
            for nid in ids[:50]:
                n = by_id[nid]
                L.append("- `%s` (%s, r. %s)" % (nid, n["type"], n["line"]))
            if len(ids) > 50:
                L.append("- ... a dalsich %d" % (len(ids) - 50))
            L.append("")
        L.append("Doplnis je prikazem `python run.py resume`.")
        L.append("")
    else:
        L.append("**Pokryti je uplne - kazdy uzel v grafu ma popisek.**")
        L.append("")

    if collisions:
        L.append("## Kolize id (%d)" % len(collisions))
        L.append("")
        L.append("| id | puvod A | puvod B | vysledek |")
        L.append("|---|---|---|---|")
        for nid, a, b, res in collisions[:80]:
            L.append("| `%s` | %s | %s | %s |" % (nid, a, b, res))
        L.append("")

    (DOCS / "COVERAGE.md").write_text("\n".join(L), encoding="utf-8")
    return len(described), len(all_ids), missing


def write_blind_spots(graph, merged):
    nodes = graph["nodes"]
    by_id = {n["id"]: n for n in nodes}
    by_flag = defaultdict(list)
    for n in nodes:
        for f in n["flags"]:
            by_flag[f].append(n)

    L = ["# BLIND SPOTS - slepa mista v kodu", ""]
    L.append("Vygenerovano z `data/graph.json`. Kazdy uzel ma i popisek "
             "(`data/descriptions.json`), ktery je tu vypsany u top polozek.")
    L.append("")
    L.append("## Statistika po flagach")
    L.append("")
    L.append("| flag | uzlu | co to znamena |")
    L.append("|---|---:|---|")
    for f in sorted(by_flag, key=lambda x: -len(by_flag[x])):
        L.append("| `%s` | %d | %s |" % (f, len(by_flag[f]),
                                         FLAG_POPIS.get(f, "")))
    L.append("")

    for f in sorted(by_flag, key=lambda x: -len(by_flag[x])):
        items = by_flag[f]
        rank = sorted(items, key=lambda n: -(n["in_degree"] + n["out_degree"]
                                             + n.get("loc", 0)))
        L.append("## `%s` - top %d z %d" % (f, min(30, len(items)), len(items)))
        L.append("")
        for n in rank[:30]:
            d = merged.get(n["id"], {})
            what = d.get("what", "_zatim bez popisku_")
            L.append("- **`%s`** (%s) - `%s:%s`  " % (n["id"], n["type"],
                                                      n["file"], n["line"]))
            L.append("  %s" % what)
        L.append("")

    # nedosazitelny kod po app
    unreach = defaultdict(list)
    for n in by_flag.get("unreachable", []):
        unreach[n["app"]].append(n)
    L.append("## Nedosazitelny kod po app")
    L.append("")
    L.append("| app | nedosazitelnych uzlu | radku v nich |")
    L.append("|---|---:|---:|")
    for app in sorted(unreach, key=lambda a: -len(unreach[a])):
        L.append("| `%s` | %d | %d |" % (app, len(unreach[app]),
                                         sum(n.get("loc", 0) for n in unreach[app])))
    L.append("")

    # unclear_purpose od subagentu
    unclear = [(nid, d) for nid, d in merged.items()
               if "unclear_purpose" in (d.get("flags") or [])]
    L.append("## `unclear_purpose` - cemu nikdo nerozumel (%d)" % len(unclear))
    L.append("")
    if unclear:
        for nid, d in sorted(unclear)[:120]:
            n = by_id.get(nid, {})
            L.append("- **`%s`** - `%s:%s`  " % (nid, n.get("file", "?"),
                                                 n.get("line", "?")))
            L.append("  %s  " % d.get("what", ""))
            if d.get("notes"):
                L.append("  _nejasne:_ %s" % d["notes"])
    else:
        L.append("_Zadny uzel neoznaceny jako nejasny._")
    L.append("")

    (DOCS / "BLIND_SPOTS.md").write_text("\n".join(L), encoding="utf-8")


def main():
    DOCS.mkdir(exist_ok=True)
    graph, merged, collisions = merge_descriptions()
    described, total, missing = write_coverage(graph, merged, collisions)
    write_blind_spots(graph, merged)
    print("[merge] popisku: %d, pokryti %d/%d (%.1f %%), kolizi %d"
          % (len(merged), described, total, 100.0 * described / max(total, 1),
             len(collisions)))
    if missing:
        print("[merge] CHYBI %d popisku - viz docs/COVERAGE.md" % len(missing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
