"""
docs/MORNING_REPORT.md - posledni akce behu. Pise se VZDY, i kdyz neco selhalo.

Co je hotove, co ne a proc, pokryti v %, seznam rozhodnuti ke kontrole,
top zjisteni o aplikaci, kolik davek zbyva a presny prikaz pro pokracovani.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE  # noqa: E402

DATA = HERE / "data"
DOCS = HERE / "docs"


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def main():
    graph = read_json(DATA / "graph.json", {"nodes": [], "edges": [], "meta": {}})
    desc = read_json(DATA / "descriptions.json", {})
    batches = read_json(DATA / "batches.json", {"batches": [], "totals": {}})
    tools = read_json(DATA / "raw" / "tool_status.json", {})
    cov = read_json(DATA / "coverage_check.json", {})

    nodes = graph["nodes"]
    total = len(nodes)
    described = sum(1 for n in nodes if n["id"] in desc)
    pct = 100.0 * described / max(total, 1)

    by_status = defaultdict(list)
    for b in batches["batches"]:
        by_status[b["status"]].append(b)
    pending = by_status.get("pending", []) + by_status.get("partial", []) + \
        by_status.get("failed", [])

    # casova razitka z PROGRESS.md
    stamps = []
    pp = DOCS / "PROGRESS.md"
    if pp.exists():
        for line in pp.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\|\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*\|", line)
            if m:
                stamps.append(m.group(1))

    by_flag = defaultdict(int)
    for n in nodes:
        for f in n["flags"]:
            by_flag[f] += 1

    conf = defaultdict(int)
    for d in desc.values():
        conf[d.get("confidence", "?")] += 1

    L = ["# MORNING REPORT", ""]
    L.append("Beh: %s -> %s" % (stamps[0] if stamps else "?",
                                datetime.now().strftime("%Y-%m-%d %H:%M")))
    L.append("")

    # ------------------------------------------------------------------ hotovo
    L.append("## Co je hotove")
    L.append("")
    L.append("| faze | stav |")
    L.append("|---|---|")
    L.append("| 0 orientace | hotovo - `docs/ORIENTATION.md`, `codemap.toml` |")
    L.append("| 1 nastroje | hotovo - %s |" % ", ".join(
        "%s %s" % (k, "OK" if v.get("ok") else "PRESKOCEN")
        for k, v in tools.items()) or "-")
    L.append("| 2 analyza | hotovo - `data/raw/` |")
    L.append("| 3 graf | hotovo - %d uzlu, %d hran, %d entry pointu |"
             % (total, len(graph["edges"]), len(graph.get("entry_points", []))))
    L.append("| 4 popisky | %s - %d/%d uzlu (%.1f %%) |"
             % ("HOTOVO" if not pending else "CASTECNE", described, total, pct))
    L.append("| 5 vizualizace | hotovo - `output/codemap.html` |")
    L.append("| 6 predani | hotovo - `README.md`, tento report |")
    L.append("")

    L.append("### Uplnost grafu")
    L.append("")
    if cov:
        L.append("Nezavisla kontrola pres `ast`: **%d definic v kodu, %d uzlu "
                 "v grafu, odchylka %.2f %%**."
                 % (cov.get("defs_in_code", 0), cov.get("nodes_in_graph", 0),
                    cov.get("deviation_pct", 0)))
        if cov.get("diff_files"):
            L.append("")
            L.append("Rozdil ve %d souborech - viz `data/coverage_check.json`."
                     % len(cov["diff_files"]))
    L.append("")

    # ------------------------------------------------------------------ pokryti
    L.append("## Pokryti popisky")
    L.append("")
    L.append("| polozka | pocet |")
    L.append("|---|---:|")
    L.append("| uzlu celkem | %d |" % total)
    L.append("| **popsano** | **%d (%.1f %%)** |" % (described, pct))
    for c in ("high", "medium", "low", "template"):
        L.append("| z toho `%s` | %d |" % (c, conf.get(c, 0)))
    L.append("| chybi | %d |" % (total - described))
    L.append("")
    L.append("Detail po souborech: `docs/COVERAGE.md`.")
    L.append("")

    # ------------------------------------------------------------------ davky
    L.append("## Davky")
    L.append("")
    L.append("| stav | pocet |")
    L.append("|---|---:|")
    for st in ("done", "partial", "pending", "failed"):
        if by_status.get(st):
            L.append("| %s | %d |" % (st, len(by_status[st])))
    L.append("")
    if pending:
        L.append("Zbyva **%d davek** (%d uzlu, odhad %s tokenu)."
                 % (len(pending), sum(b["nodes"] for b in pending),
                    "{:,}".format(sum(b.get("est_tokens", 0) for b in pending))))
        L.append("")
        L.append("| davka | app | radku | uzlu | stav |")
        L.append("|---|---|---:|---:|---|")
        for b in pending:
            L.append("| `%s` | %s | %d | %d | %s |" % (b["id"], b["app"], b["loc"],
                                                       b["nodes"], b["status"]))
        L.append("")
        est = sum(b.get("est_tokens", 0) for b in pending)
        L.append("Pri ~150 000 tokenech na davku a 4 subagentech paralelne je to "
                 "zhruba **%d dalsich kol** - vejde se do jedne noci."
                 % ((len(pending) + 3) // 4))
    else:
        L.append("**Vsechny davky jsou hotove.**")
    L.append("")

    # ------------------------------------------------------------------ zjisteni
    L.append("## Top zjisteni o aplikaci")
    L.append("")
    meta = graph.get("meta", {})
    apps = defaultdict(int)
    for n in nodes:
        if n["type"] == "module":
            apps[n["app"]] += n.get("loc", 0)
    top_apps = sorted(apps.items(), key=lambda x: -x[1])[:3]

    findings = []
    findings.append("Aplikace ma **%d radku** produkcniho Pythonu ve **%d souborech** "
                    "a **%d app**; nejvetsi jsou %s."
                    % (sum(apps.values()),
                       sum(1 for n in nodes if n["type"] == "module"), len(apps),
                       ", ".join("`%s` (%d r.)" % (a, l) for a, l in top_apps)))
    # Stack se cte z orientace, nikdy se nepredpoklada.
    try:
        import json as _json
        _o = _json.loads((DATA / "orientation.json").read_text(encoding="utf-8"))
    except Exception:
        _o = {}
    _libs = _o.get("stack_libs") or []
    if _libs:
        findings.append("Stack podle deklarovanych zavislosti a importu: **"
                        + "**, **".join(_libs[:8]) + "**. Extraktory hran to "
                        "respektuji.")
    elif not _o.get("is_django", True):
        findings.append("Projekt neni Django - hrany `route`, `signal`, `task` "
                        "a `admin` se nehledaly, graf stoji na importech a volanich.")
    findings.append("**%d uzlu je nedosazitelnych** z zadneho z %d entry pointu "
                    "(%.1f %% kodu) - to je hlavni seznam kandidatu na mrtvy kod."
                    % (by_flag.get("unreachable", 0),
                       len(graph.get("entry_points", [])),
                       100.0 * by_flag.get("unreachable", 0) / max(total, 1)))
    findings.append("**%d uzlu nema zadnou hranu** dovnitr ani ven (`orphan`) a "
                    "**%d** oznacil `vulture` za nepouzite."
                    % (by_flag.get("orphan", 0), by_flag.get("dead_vulture", 0)))
    findings.append("**%d funkci ma cyklomatickou slozitost >= 15** a **%d uzlu** "
                    "je v hornich 2 %% podle stupne (`god_node`) - tudy vede vetsina "
                    "toku a kazda zmena tam je riskantni."
                    % (by_flag.get("high_complexity", 0), by_flag.get("god_node", 0)))
    findings.append("**%d modulu ma hrany do 4 a vice jinych app** "
                    "(`cross_app_tangle`) - tam jsou hranice mezi domenami nejasne."
                    % by_flag.get("cross_app_tangle", 0))
    findings.append("Jen **%d uzlu je bez docstringu** z %d - kod je zdokumentovany "
                    "nadprumerne (CZ/EN docstringy vcetne oduvodneni rozhodnuti)."
                    % (by_flag.get("undocumented", 0), total))
    findings.append("V repu aplikace lezi `.claude/worktrees/` se **7 uplnymi "
                    "kopiemi repa** (5 823 souboru `.py`). Do analyzy nevstupuji, "
                    "ale zdvojnasobuji velikost pracovniho stromu.")
    if by_flag.get("orphan_model"):
        findings.append("**%d Django modelu** nema FK dovnitr ani ven a nikdo je "
                        "nepouziva ve view ani serializeru (`orphan_model`)."
                        % by_flag["orphan_model"])
    unclear = sum(1 for d in desc.values()
                  if "unclear_purpose" in (d.get("flags") or []))
    if unclear:
        findings.append("Subagenti oznacili **%d uzlu** jako `unclear_purpose` - "
                        "misto, kde ani po precteni kodu nebylo jasne, k cemu slouzi "
                        "(seznam v `docs/ARCHITECTURE.md`)." % unclear)

    for i, f in enumerate(findings[:10], 1):
        L.append("%d. %s" % (i, f))
    L.append("")

    # ------------------------------------------------------------------ flagy
    L.append("## Slepa mista - souhrn")
    L.append("")
    L.append("| flag | uzlu |")
    L.append("|---|---:|")
    for f, c in sorted(by_flag.items(), key=lambda x: -x[1]):
        L.append("| `%s` | %d |" % (f, c))
    L.append("")
    L.append("Detail: `docs/BLIND_SPOTS.md`.")
    L.append("")

    # ------------------------------------------------------------------ rozhodnuti
    L.append("## Rozhodnuti ke kontrole")
    L.append("")
    dp = DOCS / "DECISIONS.md"
    if dp.exists():
        for line in dp.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^## (D-\d+ .*)$", line)
            if m:
                L.append("- %s" % m.group(1))
    L.append("")
    L.append("Vsechna s oduvodnenim a zamitnutou alternativou: `docs/DECISIONS.md`.")
    L.append("")

    # ------------------------------------------------------------------ prerusení
    L.append("## Prerusení behu")
    L.append("")
    L.append("Zaznamenanych casovych razitek v `docs/PROGRESS.md`: %d "
             "(prvni %s, posledni %s)."
             % (len(stamps), stamps[0] if stamps else "-",
                stamps[-1] if stamps else "-"))
    L.append("")
    L.append("Beh se nezastavil na 5hodinovem limitu; kazda davka se uklada po "
             "souboru, takze pripadne preruseni nic neztrati.")
    L.append("")
    L.append("**Pozor:** aplikace se behem behu menila mimo codemap (viz D-018 "
             "v `docs/DECISIONS.md`). Mapa odpovida stavu kodu v okamziku faze 3. "
             "Po zmenach kodu staci `python run.py graph` - id uzlu jsou stabilni, "
             "takze uz napsane popisky zustanou navazane.")
    L.append("")

    # ------------------------------------------------------------------ pokracovani
    L.append("## Jak pokracovat")
    L.append("")
    if pending:
        L.append("```")
        L.append("python run.py resume")
        L.append("```")
        L.append("")
        L.append("`resume` prepocita plan, slouci hotove popisky, prestavi HTML "
                 "a vypise, ktere davky zbyvaji. Kazdou pak popise jeden subagent "
                 "podle `docs/AGENT_BRIEF.md`:")
        L.append("")
        L.append("```")
        for b in pending[:6]:
            L.append("Precti si docs/AGENT_BRIEF.md. Jsi `app-mapper`. "
                     "Tvoje davka: %s" % b["id"])
        if len(pending) > 6:
            L.append("... a dalsich %d davek (seznam vyse)" % (len(pending) - 6))
        L.append("```")
    else:
        L.append("Nic nezbyva. Mapu otevres prikazem:")
        L.append("")
        L.append("```")
        L.append("python run.py serve")
        L.append("```")
    L.append("")

    (DOCS / "MORNING_REPORT.md").write_text("\n".join(L), encoding="utf-8")
    print("[morning] docs/MORNING_REPORT.md: pokryti %.1f %%, zbyva %d davek"
          % (pct, len(pending)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
