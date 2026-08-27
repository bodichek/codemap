"""
docs/ARCHITECTURE.md - mapa app a jejich vztahu (mermaid), tok hlavniho
pozadavku pres app, otevrene otazky od subagentu seskupene podle temat.

Struktura se cte z grafu, texty z docs/apps/*.md a z popisku.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config  # noqa: E402

DATA = HERE / "data"
DOCS = HERE / "docs"


def app_of(by_id, nid):
    n = by_id.get(nid)
    return n["app"] if n else None


def cross_app_matrix(graph):
    by_id = {n["id"]: n for n in graph["nodes"]}
    m = defaultdict(lambda: defaultdict(int))
    kinds = defaultdict(lambda: defaultdict(set))
    for e in graph["edges"]:
        if e["type"] == "contains":
            continue
        a, b = app_of(by_id, e["source"]), app_of(by_id, e["target"])
        if a and b and a != b:
            m[a][b] += 1
            kinds[a][b].add(e["type"])
    return m, kinds


def main_flow(graph):
    """Tok hlavniho pozadavku: ROOT_URLCONF -> include -> view -> sluzby -> modely."""
    by_id = {n["id"]: n for n in graph["nodes"]}
    root = next((e for e in graph["entry_points"]
                 if e["kind"] == "root_urlconf"), None)
    if root is None:
        return []
    out = defaultdict(list)
    for e in graph["edges"]:
        if e["type"] in ("route", "calls", "ref", "task", "signal"):
            out[e["source"]].append(e)

    steps, seen, frontier = [], {root["id"]}, [(root["id"], 0)]
    while frontier:
        cur, d = frontier.pop(0)
        if d > 3:
            continue
        for e in out.get(cur, [])[:14]:
            if e["target"] in seen:
                continue
            seen.add(e["target"])
            n = by_id.get(e["target"])
            if not n:
                continue
            steps.append((d, cur, e["target"], e["type"], n["app"], n["type"]))
            frontier.append((e["target"], d + 1))
    return steps


def collect_open_questions(descriptions, by_id):
    """Seskupi `unclear_purpose` podle tematu (podle cesty souboru)."""
    groups = defaultdict(list)
    for nid, d in descriptions.items():
        if "unclear_purpose" not in (d.get("flags") or []):
            continue
        n = by_id.get(nid)
        if not n:
            continue
        parts = n["file"].split("/")
        theme = parts[1] if len(parts) > 2 else (parts[0] if parts else "?")
        theme = re.sub(r"\.py$", "", theme)
        groups[n["app"] + " / " + theme].append((nid, n, d))
    return groups


def main():
    cfg = load_config()
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    dpath = DATA / "descriptions.json"
    desc = json.loads(dpath.read_text(encoding="utf-8")) if dpath.exists() else {}
    by_id = {n["id"]: n for n in graph["nodes"]}

    apps = sorted({n["app"] for n in graph["nodes"]})
    m, kinds = cross_app_matrix(graph)

    loc_by_app = defaultdict(int)
    nodes_by_app = defaultdict(int)
    for n in graph["nodes"]:
        nodes_by_app[n["app"]] += 1
        if n["type"] == "module":
            loc_by_app[n["app"]] += n.get("loc", 0)

    L = ["# ARCHITECTURE - mapa app a jejich vztahu", ""]
    L.append("Vygenerovano z `data/graph.json` a `docs/apps/*.md`. "
             "Cislo na hrane = pocet hran mezi app (bez `contains`).")
    L.append("")

    # ---------------------------------------------------------------- mermaid
    L.append("## Mapa app")
    L.append("")
    L.append("```mermaid")
    L.append("graph LR")
    for a in apps:
        label = "%s<br/>%d radku, %d uzlu" % (a, loc_by_app[a], nodes_by_app[a])
        L.append('  %s["%s"]' % (a.replace("-", "_"), label))
    drawn = set()
    for a in apps:
        for b, cnt in sorted(m.get(a, {}).items(), key=lambda x: -x[1]):
            if cnt < 3 or (a, b) in drawn:
                continue
            drawn.add((a, b))
            L.append('  %s -->|%d| %s' % (a.replace("-", "_"), cnt,
                                          b.replace("-", "_")))
    L.append("```")
    L.append("")
    L.append("_Hrany s mene nez 3 vazbami jsou vynechane, aby byl diagram citelny; "
             "uplna matice je nize._")
    L.append("")

    # ---------------------------------------------------------------- matice
    L.append("## Matice zavislosti mezi app")
    L.append("")
    L.append("| z app | do app | hran | typy hran |")
    L.append("|---|---|---:|---|")
    rows = []
    for a in apps:
        for b, cnt in m.get(a, {}).items():
            rows.append((cnt, a, b, sorted(kinds[a][b])))
    for cnt, a, b, ks in sorted(rows, reverse=True):
        L.append("| `%s` | `%s` | %d | %s |" % (a, b, cnt, ", ".join(ks)))
    L.append("")

    # ---------------------------------------------------------------- tok
    L.append("## Tok hlavniho pozadavku")
    L.append("")
    root = next((e for e in graph["entry_points"]
                 if e["kind"] == "root_urlconf"), None)
    if root:
        L.append("Koren: `%s` (`ROOT_URLCONF`)" % root["id"])
        L.append("")
        L.append("```mermaid")
        L.append("flowchart TD")
        seen_edge = set()
        for d, src, dst, kind, app, ntype in main_flow(graph)[:40]:
            key = (src, dst)
            if key in seen_edge:
                continue
            seen_edge.add(key)
            L.append('  %s["%s"] -->|%s| %s["%s"]' % (
                re.sub(r"\W", "_", src), src.split(".")[-1] or src, kind,
                re.sub(r"\W", "_", dst), dst))
        L.append("```")
    else:
        L.append("_ROOT_URLCONF entry point se nepodarilo urcit._")
    L.append("")

    # ---------------------------------------------------------------- app dokumenty
    L.append("## App jednotlive")
    L.append("")
    appdir = DOCS / "apps"
    for a in apps:
        f = appdir / (a + ".md")
        L.append("### `%s`" % a)
        L.append("")
        L.append("%d radku, %d uzlu, %d hran ven do %d jinych app."
                 % (loc_by_app[a], nodes_by_app[a],
                    sum(m.get(a, {}).values()), len(m.get(a, {}))))
        L.append("")
        if f.exists():
            text = f.read_text(encoding="utf-8")
            # prvni odstavec za nadpisem "ucel"
            para = ""
            for block in text.split("\n\n"):
                b = block.strip()
                if b and not b.startswith("#") and not b.startswith("|"):
                    para = b
                    break
            if para:
                L.append(para[:700])
                L.append("")
            L.append("Detail: [`docs/apps/%s.md`](apps/%s.md)" % (a, a))
        else:
            L.append("_`docs/apps/%s.md` jeste neexistuje - davky teto app nejsou "
                     "hotove._" % a)
        L.append("")

    # ---------------------------------------------------------------- otazky
    groups = collect_open_questions(desc, by_id)
    total_q = sum(len(v) for v in groups.values())
    L.append("## Otevrene otazky (%d)" % total_q)
    L.append("")
    L.append("Uzly, ktere subagenti oznacili `low` confidence + `unclear_purpose` - "
             "misto, kde ani po precteni kodu nebylo jasne, k cemu slouzi.")
    L.append("")
    if groups:
        for theme in sorted(groups, key=lambda t: -len(groups[t])):
            L.append("### %s (%d)" % (theme, len(groups[theme])))
            L.append("")
            for nid, n, d in groups[theme][:25]:
                L.append("- **`%s`** - `%s:%s`  " % (nid, n["file"], n["line"]))
                L.append("  %s  " % d.get("what", ""))
                if d.get("notes"):
                    L.append("  _nejasne:_ %s" % d["notes"])
            L.append("")
    else:
        L.append("_Zatim zadne - bud jsou popisky hotove a vse bylo jasne, "
                 "nebo faze 4 jeste nedobehla._")
        L.append("")

    (DOCS / "ARCHITECTURE.md").write_text("\n".join(L), encoding="utf-8")
    print("[architecture] docs/ARCHITECTURE.md: %d app, %d mezi-app hran, "
          "%d otevrenych otazek" % (len(apps), len(rows), total_q))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
