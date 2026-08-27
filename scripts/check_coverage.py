"""
Nezavisla kontrola uplnosti grafu.

Projde vsechny .py soubory znovu pres `ast` a spocita kazdou FunctionDef /
AsyncFunctionDef / ClassDef vcetne vnorenych. Cislo musi sedet s poctem uzlu
v graph.json (odchylka < 1 %). Rozdil se vypisuje PO SOUBORECH.

Take overuje pokryti popisku, kdyz uz descriptions.json existuje.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, iter_py_files, load_config  # noqa: E402

DATA = HERE / "data"


def ground_truth(app_path):
    """soubor -> pocet definic (tridy + funkce, vcetne vnorenych)."""
    out = {}
    broken = []
    for rel in iter_py_files(app_path):
        key = str(rel).replace("\\", "/")
        try:
            tree = ast.parse((app_path / rel).read_text(encoding="utf-8",
                                                        errors="replace"))
        except SyntaxError as exc:
            broken.append((key, str(exc)))
            out[key] = 0
            continue
        n = sum(1 for x in ast.walk(tree)
                if isinstance(x, (ast.ClassDef, ast.FunctionDef,
                                  ast.AsyncFunctionDef)))
        out[key] = n
    return out, broken


def main():
    cfg = load_config()
    app_path = Path(cfg["targets"]["app_path"])
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))

    truth, broken = ground_truth(app_path)
    in_graph = {}
    for n in graph["nodes"]:
        if n["type"] in ("app", "module", "lambda"):
            continue
        in_graph[n["file"]] = in_graph.get(n["file"], 0) + 1

    diffs = []
    for f, expected in sorted(truth.items()):
        got = in_graph.get(f, 0)
        if got != expected:
            diffs.append((f, expected, got))

    total_t = sum(truth.values())
    total_g = sum(in_graph.values())
    dev = abs(total_t - total_g) / max(total_t, 1) * 100

    print("[coverage] definic v kodu: %d, uzlu v grafu: %d, odchylka %.2f %%"
          % (total_t, total_g, dev))
    print("[coverage] modulu: %d, uzlu celkem v grafu: %d"
          % (len(truth), len(graph["nodes"])))
    if broken:
        print("[coverage] nenaparsovatelne soubory: %d" % len(broken))
        for f, e in broken[:10]:
            print("   %s: %s" % (f, e))
    if diffs:
        print("[coverage] ROZDIL v %d souborech:" % len(diffs))
        for f, e, g in diffs[:40]:
            print("   %-70s kod=%d graf=%d" % (f, e, g))
    else:
        print("[coverage] OK - kazda definice v kodu ma uzel v grafu")

    # ---- pokryti popisku (kdyz uz existuje)
    desc_path = DATA / "descriptions.json"
    desc_stats = None
    if desc_path.exists():
        desc = json.loads(desc_path.read_text(encoding="utf-8"))
        described = set(desc.keys())
        all_ids = {n["id"] for n in graph["nodes"]}
        missing = sorted(all_ids - described)
        by_conf = {}
        for v in desc.values():
            c = v.get("confidence", "?")
            by_conf[c] = by_conf.get(c, 0) + 1
        desc_stats = {"total": len(all_ids), "described": len(all_ids & described),
                      "missing": len(missing), "by_confidence": by_conf,
                      "missing_ids": missing[:200]}
        print("[coverage] popisky: %d/%d (%.1f %%), chybi %d"
              % (desc_stats["described"], desc_stats["total"],
                 100.0 * desc_stats["described"] / max(desc_stats["total"], 1),
                 desc_stats["missing"]))

    report = {"defs_in_code": total_t, "nodes_in_graph": total_g,
              "deviation_pct": round(dev, 3), "files": len(truth),
              "diff_files": [{"file": f, "code": e, "graph": g}
                             for f, e, g in diffs],
              "unparsable": [{"file": f, "error": e} for f, e in broken],
              "descriptions": desc_stats}
    (DATA / "coverage_check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if dev < 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
