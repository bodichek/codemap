"""
Popisky pro souhrnne uzly `app:<jmeno>`.

Uzel app neni definice v kodu - je to strecha nad moduly. Jeho popisek se
neda precist ze zdrojaku, tak se sklada z `docs/apps/<app>.md`, ktery napsal
subagent po posledni davce app, a z cisel z grafu.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE  # noqa: E402

DATA = HERE / "data"
DOCS = HERE / "docs"


def purpose_from_doc(app):
    """Prvni vecny odstavec z docs/apps/<app>.md - subagent tam pise ucel app."""
    f = DOCS / "apps" / (app + ".md")
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8")
    # preskoc nadpisy, tabulky, seznamy a metadata
    for block in text.split("\n\n"):
        b = block.strip()
        if not b or b.startswith(("#", "|", "-", "*", ">", "```", "_")):
            continue
        b = re.sub(r"\s+", " ", b)
        b = re.sub(r"[*`]", "", b)
        if len(b) < 40:
            continue
        return b
    return None


def first_sentences(text, n=2, limit=260):
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = " ".join(parts[:n]).strip()
    return out[:limit].rstrip() + ("..." if len(out) > limit else "")


def main():
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    nodes = graph["nodes"]

    loc = defaultdict(int)
    counts = defaultdict(lambda: defaultdict(int))
    flags = defaultdict(lambda: defaultdict(int))
    for n in nodes:
        if n["type"] == "app":
            continue
        counts[n["app"]][n["type"]] += 1
        counts[n["app"]]["__all__"] += 1
        if n["type"] == "module":
            loc[n["app"]] += n.get("loc", 0)
        for f in n["flags"]:
            flags[n["app"]][f] += 1

    entry_kinds = defaultdict(lambda: defaultdict(int))
    by_id = {n["id"]: n for n in nodes}
    for e in graph["entry_points"]:
        node = by_id.get(e["id"])
        if node:
            entry_kinds[node["app"]][e["kind"]] += 1

    # zavislosti na jine app
    deps = defaultdict(set)
    for e in graph["edges"]:
        if e["type"] == "contains":
            continue
        a = by_id.get(e["source"], {}).get("app")
        b = by_id.get(e["target"], {}).get("app")
        if a and b and a != b:
            deps[a].add(b)

    out = {}
    for n in nodes:
        if n["type"] != "app":
            continue
        app = n["name"]
        c = counts[app]
        doc = purpose_from_doc(app)

        if doc:
            what = first_sentences(doc, 2)
        elif app == "_shared":
            what = ("Kod mimo jakoukoliv Django app - skripty v rootu repa, "
                    "`scripts/` a standalone `transcription/`.")
        else:
            what = ("Django app `%s`: %d modulu, %d trid, %d funkci a metod "
                    "na %d radcich." % (app, c["module"],
                                        c["class"] + c["model"] + c["admin"] +
                                        c["schema"] + c["form"] + c["view"],
                                        c["function"] + c["method"], loc[app]))

        ek = entry_kinds[app]
        top_ek = sorted(ek.items(), key=lambda x: -x[1])[:4]
        why_bits = []
        if top_ek:
            why_bits.append("Vstupuje se do ni pres " +
                            ", ".join("%s (%d)" % (k, v) for k, v in top_ek) + ".")
        if deps[app]:
            d = sorted(deps[app])
            why_bits.append("Zavisi na %d dalsich app: %s."
                            % (len(d), ", ".join("`%s`" % x for x in d[:8])
                               + (" a dalsich" if len(d) > 8 else "")))
        else:
            why_bits.append("Nema hranu do zadne jine app - stoji samostatne.")
        why = " ".join(why_bits)

        fl = flags[app]
        notes_bits = ["%d uzlu, %d radku." % (c["__all__"], loc[app])]
        for key, label in (("unreachable", "nedosazitelnych"),
                           ("god_node", "god node"),
                           ("high_complexity", "se slozitosti >= 15"),
                           ("dead_vulture", "oznacenych vulture jako nepouzite")):
            if fl.get(key):
                notes_bits.append("%d %s." % (fl[key], label))
        if (DOCS / "apps" / (app + ".md")).exists():
            notes_bits.append("Detail v `docs/apps/%s.md`." % app)
        notes = " ".join(notes_bits)

        out[n["id"]] = {"what": what, "why": why, "notes": notes,
                        "confidence": "high" if doc else "medium",
                        "flags": [] if doc else ["unclear_purpose"],
                        "source": "app_descriptions.py"}

    p = DATA / "descriptions_apps.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    have_doc = sum(1 for v in out.values() if v["confidence"] == "high")
    print("[app_desc] popsano %d app uzlu (%d z docs/apps/*.md, %d dopocteno "
          "z grafu)" % (len(out), have_doc, len(out) - have_doc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
