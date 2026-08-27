"""
codemap - interaktivni mapa libovolneho Python projektu.

Zadas cestu k adresari, dostanes prohledavatelnou mapu kodu s popisky, grafem
volani a vyznacenymi slepymi misty.

    python run.py init  C:/cesta/k/projektu
    python run.py all

Nastroj a analyza jsou oddelene:

    TOOL       tenhle repozitar - scripts/, vendor/, run.py. Jen se z nej cte.
    WORKSPACE  workspaces/<jmeno-projektu>/ - sem se zapisuje uplne vsechno:
               codemap.toml, data/, docs/, output/codemap.html.

Jeden nastroj tedy zvladne libovolne mnozstvi projektu vedle sebe a v gitu
nastroje nikdy neskonci ani radka cizho kodu.

Analyzovany projekt se POUZE CTE. Nikdy se do nej nezapisuje a nikdy se
nespousti jeho kod - vse je staticka analyza pres `ast`.

Cile:
  init <cesta>   zalozi workspace a konfiguraci (faze 0)
  all            cely retez: analyze -> graph -> merge -> build -> report
  orient         faze 0: prozkoumani projektu
  analyze        faze 2: radon, vulture, pyan3, code2flow
  graph          faze 3: jednotny graf + davky + sablonove popisky
  describe       faze 4: vypise, ktere davky cekaji na popsani agentem
  describe-brief <BATCH>  zadani jedne davky pro subagenta (uzly + zdrojak)
  verify [BATCH] kontrola jedne davky, nebo celeho workspace
  describe-api   faze 4 bez agenta - jedno API volani na soubor (levne)
  estimate       kolik by faze 4 pres API stala; nic se nevola
  merge          slouceni popisku + ARCHITECTURE.md
  build          faze 5: output/codemap.html
  serve          otevre hotovou mapu
  report         docs/MORNING_REPORT.md
  status         stav workspace
  list           seznam vsech workspace
  clean          smaze odvozene veci; popisky a dokumenty NIKDY

Vyber workspace: `--ws <jmeno>`, promenna `CODEMAP_WS`, jinak posledni pouzity.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent
S = TOOL / "scripts"
WORKSPACES = TOOL / "workspaces"
LAST = TOOL / ".codemap-last"

BIN = TOOL / ".venv" / "Scripts"
if not BIN.exists():
    BIN = TOOL / ".venv" / "bin"
PY = BIN / ("python.exe" if (BIN / "python.exe").exists() else "python")
if not PY.exists():
    PY = Path(sys.executable)


# --------------------------------------------------------------------------- workspace
def slugify(name: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "projekt"


def ws_path(name: str) -> Path:
    return WORKSPACES / slugify(name)


def all_workspaces():
    if not WORKSPACES.exists():
        return []
    return sorted(p for p in WORKSPACES.iterdir()
                  if (p / "codemap.toml").exists())


def current_ws(argv) -> Path | None:
    """Poradi: --ws <jmeno>  ->  CODEMAP_WS  ->  posledni pouzity  ->  jediny."""
    if "--ws" in argv:
        i = argv.index("--ws")
        if i + 1 < len(argv):
            return ws_path(argv[i + 1])
    env = os.environ.get("CODEMAP_WS")
    if env:
        return Path(env).resolve()
    if LAST.exists():
        p = Path(LAST.read_text(encoding="utf-8").strip())
        if (p / "codemap.toml").exists():
            return p
    ws = all_workspaces()
    return ws[0] if len(ws) == 1 else None


def require_ws(argv) -> Path:
    ws = current_ws(argv)
    if ws is None or not (ws / "codemap.toml").exists():
        existing = all_workspaces()
        msg = ["Neni vybrany zadny workspace.",
               "  python run.py init <cesta-k-projektu>"]
        if existing:
            msg.append("Existujici: " + ", ".join(p.name for p in existing))
            msg.append("  python run.py <cil> --ws <jmeno>")
        raise SystemExit("\n".join(msg))
    return ws


def strip_ws_flag(argv):
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a == "--ws":
            skip = True
            continue
        out.append(a)
    return out


def run(*args, ws: Path | None = None, check=True):
    env = dict(os.environ)
    if ws is not None:
        env["CODEMAP_WS"] = str(ws)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    cmd = [str(PY)] + [str(a) for a in args]
    print("$ " + " ".join(cmd[1:]), flush=True)
    rc = subprocess.call(cmd, cwd=str(TOOL), env=env)
    if rc != 0 and check:
        print("!! skoncilo s kodem %d" % rc)
    return rc


# --------------------------------------------------------------------------- cile
def t_install(argv):
    """Virtualni prostredi nastroje. Nikdy nesaha do prostredi analyzovaneho projektu."""
    if not (TOOL / ".venv").exists():
        subprocess.check_call([sys.executable, "-m", "venv", str(TOOL / ".venv")])
        print("vytvoreno %s" % (TOOL / ".venv"))
    req = TOOL / "requirements.txt"
    args = ["-r", str(req)] if req.exists() else [
        "networkx", "radon", "vulture", "code2flow", "pyan3"]
    return subprocess.call([str(PY), "-m", "pip", "install", "-q"] + args)


def t_init(argv):
    """Zalozi workspace pro jeden projekt a spusti fazi 0."""
    args = [a for a in argv if not a.startswith("-")]
    if not args:
        raise SystemExit("Pouziti: python run.py init <cesta-k-projektu> "
                         "[--name <jmeno>]")
    target = Path(args[0]).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit("Cesta '%s' neexistuje nebo neni adresar." % target)

    name = target.name
    if "--name" in argv:
        i = argv.index("--name")
        if i + 1 < len(argv):
            name = argv[i + 1]
    ws = ws_path(name)

    if (ws / "codemap.toml").exists() and "--force" not in argv:
        print("Workspace %s uz existuje - pokracuji v nem." % ws.name)
    for sub in ("data", "docs", "output"):
        (ws / sub).mkdir(parents=True, exist_ok=True)
    LAST.write_text(str(ws), encoding="utf-8")

    print("workspace: %s" % ws)
    print("projekt:   %s" % target)
    rc = run(S / "orient.py", target, ws=ws)
    write_guard(target)
    render_agent_brief(ws, target, name)
    print()
    print("Hotovo. Dalsi krok:")
    print("  python run.py all --ws %s" % ws.name)
    return rc


def write_guard(target: Path):
    """Zamek proti zapisu do analyzovaneho projektu (pro Claude Code).

    Pise se do .claude/settings.local.json, coz je lokalni override - do gitu
    nastroje se nedostane.
    """
    p = TOOL / ".claude" / "settings.local.json"
    p.parent.mkdir(exist_ok=True)
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        cfg = {}
    perms = cfg.setdefault("permissions", {})
    deny = perms.setdefault("deny", [])
    t = target.as_posix()
    for rule in ('Edit(%s/**)' % t, 'Write(%s/**)' % t):
        if rule not in deny:
            deny.append(rule)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print("zamek proti zapisu do projektu: %s" % p.relative_to(TOOL))


def render_agent_brief(ws: Path, target: Path, name: str):
    """Zadani pro subagenta s doplnenymi cestami tohoto workspace."""
    tpl = TOOL / "templates" / "AGENT_BRIEF.md"
    if not tpl.exists():
        return
    txt = (tpl.read_text(encoding="utf-8")
           .replace("{{TOOL}}", str(TOOL))
           .replace("{{WORKSPACE}}", str(ws))
           .replace("{{PROJECT}}", str(target))
           .replace("{{NAME}}", name))
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "AGENT_BRIEF.md").write_text(txt, encoding="utf-8")


def t_orient(argv):
    ws = require_ws(argv)
    return run(S / "orient.py", *strip_ws_flag(argv), ws=ws)


def t_analyze(argv):
    ws = require_ws(argv)
    return run(S / "analyze.py", *strip_ws_flag(argv), ws=ws, check=False)


def t_graph(argv):
    ws = require_ws(argv)
    run(S / "ast_nodes.py", ws=ws)
    run(S / "django_edges.py", ws=ws)
    run(S / "build_graph.py", ws=ws)
    run(S / "check_coverage.py", ws=ws, check=False)
    run(S / "batches.py", ws=ws)
    run(S / "templates.py", ws=ws)
    return 0


def t_describe(argv):
    """Vypise, ktere davky cekaji. Popisky pise agent, nebo `describe-api`."""
    ws = require_ws(argv)
    data = json.loads((ws / "data" / "batches.json").read_text(encoding="utf-8"))
    todo = [b for b in data["batches"] if b["status"] != "done"]
    if not todo:
        print("Vsechny davky jsou hotove.")
        return 0
    print("Ceka %d davek (z %d celkem):" % (len(todo), len(data["batches"])))
    for b in todo:
        print("  %-22s %-14s %5d radku %4d uzlu  stav=%s popsano=%d"
              % (b["id"], b["app"], b["loc"], b["nodes"], b["status"],
                 b.get("described", 0)))
    print()
    print("Dve cesty, jak je popsat:")
    print("  1) levne, bez agenta:  python run.py describe-api --batch")
    print("  2) subagentem:         zadani v %s"
          % (ws / "docs" / "AGENT_BRIEF.md"))
    return 0


def t_describe_api(argv):
    ws = require_ws(argv)
    rest = strip_ws_flag(argv) or ["--estimate"]
    return run(S / "describe_api.py", *rest, ws=ws, check=False)


def t_estimate(argv):
    ws = require_ws(argv)
    return run(S / "describe_api.py", "--estimate", *strip_ws_flag(argv), ws=ws)


def t_describe_brief(argv):
    """Brief jedne davky pro subagenta - vypis uzlu i zdrojaku."""
    ws = require_ws(argv)
    rest = strip_ws_flag(argv)
    if not rest:
        raise SystemExit("Pouziti: python run.py describe-brief <BATCH_ID>")
    return run(S / "batch_brief.py", *rest, ws=ws, check=False)


def t_verify(argv):
    """Kontrola jedne davky (nebo celeho workspace bez argumentu)."""
    ws = require_ws(argv)
    rest = strip_ws_flag(argv)
    if not rest:
        return run(S / "describe_api.py", "--verify", ws=ws, check=False)
    return run(S / "verify_batch.py", *rest, ws=ws, check=False)


def t_merge(argv):
    ws = require_ws(argv)
    run(S / "app_descriptions.py", ws=ws)
    run(S / "merge.py", ws=ws)
    run(S / "architecture.py", ws=ws)
    return run(S / "check_coverage.py", ws=ws, check=False)


def t_build(argv):
    ws = require_ws(argv)
    return run(S / "build_html.py", ws=ws)


def t_report(argv):
    ws = require_ws(argv)
    return run(S / "morning_report.py", ws=ws)


def t_serve(argv):
    ws = require_ws(argv)
    target = ws / "output" / "codemap.html"
    if not target.exists():
        print("%s neexistuje - spust nejdriv `python run.py build`" % target)
        return 1
    print("Otevirám %s" % target)
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.call(["open", str(target)])
    else:
        subprocess.call(["xdg-open", str(target)])
    return 0


def t_list(argv):
    ws = all_workspaces()
    if not ws:
        print("Zadny workspace. Zaloz ho: python run.py init <cesta-k-projektu>")
        return 0
    cur = current_ws(argv)
    for p in ws:
        try:
            import tomllib
            cfg = tomllib.loads((p / "codemap.toml").read_text(encoding="utf-8"))
            src = cfg["targets"]["app_path"]
        except Exception:
            src = "?"
        mark = "*" if cur and p.resolve() == cur.resolve() else " "
        html = (p / "output" / "codemap.html")
        state = "mapa hotova" if html.exists() else "rozpracovano"
        print(" %s %-28s %-12s %s" % (mark, p.name, state, src))
    return 0


def t_status(argv):
    ws = require_ws(argv)
    print("workspace: %s" % ws)
    bp = ws / "data" / "batches.json"
    if not bp.exists():
        print("Jeste nebyl vygenerovan plan davek - spust `python run.py graph`.")
        return 1
    data = json.loads(bp.read_text(encoding="utf-8"))
    st = {}
    for b in data["batches"]:
        st[b["status"]] = st.get(b["status"], 0) + 1
    tot = data["totals"]
    print("Davky: " + ", ".join("%s=%d" % kv for kv in sorted(st.items())))
    print("Uzlu v davkach: %d, radku: %d" % (tot["nodes"], tot["loc"]))
    cp = ws / "data" / "coverage_check.json"
    if cp.exists():
        c = json.loads(cp.read_text(encoding="utf-8"))
        print("Uplnost grafu: %d definic v kodu vs %d uzlu (odchylka %.2f %%)"
              % (c["defs_in_code"], c["nodes_in_graph"], c["deviation_pct"]))
        d = c.get("descriptions")
        if d:
            print("Popisky: %d/%d (%.1f %%), chybi %d"
                  % (d["described"], d["total"],
                     100.0 * d["described"] / max(d["total"], 1), d["missing"]))
    html = ws / "output" / "codemap.html"
    if html.exists():
        print("Mapa: %s (%.1f MB)" % (html, html.stat().st_size / 1e6))
    return 0


def t_all(argv):
    ws = require_ws(argv)
    t_analyze(argv)
    t_graph(argv)
    t_merge(argv)
    t_build(argv)
    t_report(argv)
    print()
    print("Faze 0-3 a 5 hotove. Popisky (faze 4) jsou zvlast:")
    return t_describe(argv)


def t_clean(argv):
    """Smaze jen ODVOZENE veci. Popisky a dokumenty NIKDY."""
    ws = require_ws(argv)
    for p in [ws / "data" / "raw", ws / "data" / "src_mirror",
              ws / "data" / "apps", ws / "data" / "graph.json",
              ws / "output" / "codemap.html"]:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()
        print("smazano: %s" % p.relative_to(ws))
    print("Zachovano: data/descriptions/ (popisky), docs/, codemap.toml")
    return 0


TARGETS = {
    "init": t_init, "install": t_install, "orient": t_orient,
    "analyze": t_analyze, "graph": t_graph, "describe": t_describe,
    "describe-api": t_describe_api, "estimate": t_estimate,
    "describe-brief": t_describe_brief, "verify": t_verify,
    "merge": t_merge, "build": t_build, "serve": t_serve, "report": t_report,
    "all": t_all, "status": t_status, "list": t_list, "clean": t_clean,
}


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    target = argv[0]
    fn = TARGETS.get(target)
    if fn is None:
        print("Neznamy cil '%s'.\nDostupne: %s" % (target, ", ".join(TARGETS)))
        return 2
    return fn(argv[1:]) or 0


if __name__ == "__main__":
    raise SystemExit(main())
