"""
Brief pro jednu davku - vstup pro subagenta `app-mapper`.

Vypise pro kazdy soubor davky vsechny jeho uzly s kontextem, ktery subagent
potrebuje k napsani `what` / `why`: typ, radky, signatura, dekoratory, flagy,
volajici a volani, dosazitelnost. Oznaci uzly, ktere uz maji sablonovy popisek.

Od druhe verze vypisuje i ZDROJOVY KOD kazdeho souboru. Duvod je merny: v minulem
behu subagenti volali `Read` 516x, `Bash` 418x a `Grep` 39x, a kazdy takovy krok
stal cely aktualni kontext. Kdyz kod prijde rovnou v briefu, odpadne objevovaci
faze a kontext naroste jednou misto postupne. `--no-source` vraci stare chovani.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config  # noqa: E402

# Vystup jde do pipe subagentovi, ne do cp1250 konzole. Bez tohoto by se
# diakritika ve zdrojacich rozsypala na otazniky.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA = HERE / "data"


def load_batch(batch_id):
    payload = json.loads((DATA / "batches.json").read_text(encoding="utf-8"))
    for b in payload["batches"]:
        if b["id"] == batch_id:
            return b, payload
    raise SystemExit("Davka '%s' neexistuje. Dostupne: %s" % (
        batch_id, ", ".join(b["id"] for b in payload["batches"][:10]) + " ..."))


def short(nid, app):
    """Zkrati id o prefix app, aby byl vypis citelny."""
    return nid[len(app) + 1:] if nid.startswith(app + ".") else nid


MAX_SRC_LINES = 1200          # nad tim se vypise jen rozsah, at brief neexploduje


def print_source(app_path, rel, nodes):
    """Vypise zdrojak souboru s cislovanymi radky, aby na nej sly odkazovat."""
    p = app_path / rel
    try:
        src = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print("### ZDROJAK nelze precist (%s) - pouzij Read na %s"
              % (exc, p.as_posix()))
        return
    lines = src.splitlines()
    if len(lines) > MAX_SRC_LINES:
        print("### ZDROJAK je dlouhy (%d radku) - vypsan cely, cti po castech"
              % len(lines))
    print("```python")
    for i, ln in enumerate(lines, 1):
        print("%5d| %s" % (i, ln))
    print("```")


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Pouziti: batch_brief.py <BATCH_ID> [--no-source]")
    batch_id = sys.argv[1]
    with_source = "--no-source" not in sys.argv
    cfg = load_config()
    app_path = Path(cfg["targets"]["app_path"])
    batch, payload = load_batch(batch_id)
    app = batch["app"]

    sub = json.loads((DATA / "apps" / (app + ".graph.json")).read_text(
        encoding="utf-8"))
    tmpl = {}
    tp = DATA / "descriptions_template.json"
    if tp.exists():
        tmpl = json.loads(tp.read_text(encoding="utf-8"))

    done = {}
    outp = DATA / "descriptions" / app / (batch_id + ".json")
    if outp.exists():
        try:
            done = json.loads(outp.read_text(encoding="utf-8"))
        except ValueError:
            done = {}

    callers = sub.get("callers", {})
    callees = sub.get("callees", {})
    entry_kind = {e["id"]: e["kind"] for e in sub.get("entry_points", [])}

    print("=" * 78)
    print("DAVKA %s | app %s | %d souboru | %d radku | %d uzlu"
          % (batch_id, app, len(batch["files"]), batch["loc"], batch["nodes"]))
    print("Zapisuj do: data/descriptions/%s/%s.json" % (app, batch_id))
    if done:
        print("POZOR: %d uzlu uz popsanych z drivejsiho behu - popisuj jen chybejici."
              % len(done))
    print("Korenova cesta aplikace: %s" % app_path)
    if with_source:
        print("ZDROJAKY JSOU V TOMTO BRIEFU - nepouzivej Read ani Grep na soubory "
              "davky.")
    print("=" * 78)

    remaining = 0
    for f in batch["files"]:
        nodes = sub["nodes_by_file"].get(f, [])
        todo = [n for n in nodes if n["id"] not in done]
        remaining += len(todo)
        print("\n### SOUBOR %s   (%d uzlu, %d k popisu)" % (f, len(nodes), len(todo)))
        if not with_source:
            print("### Precti: %s" % (app_path / f).as_posix())
        for n in nodes:
            nid = n["id"]
            mark = "[HOTOVO]" if nid in done else (
                "[SABLONA-over]" if nid in tmpl else "")
            line = "  %-16s %-52s r.%s-%s %s" % (
                n["type"], short(nid, app)[:52], n["line"], n.get("end_line"), mark)
            print(line)
            if n.get("signature"):
                print("      sig: %s" % n["signature"][:110])
            if n.get("decorators"):
                print("      dek: %s" % ", ".join(n["decorators"])[:110])
            if n.get("flags"):
                print("      flagy: %s" % ", ".join(n["flags"]))
            if nid in entry_kind:
                print("      ENTRY POINT (%s) - vstupuje se sem zvenci, ne volanim "
                      "z kodu" % entry_kind[nid])
            cl = callers.get(nid, [])
            ce = callees.get(nid, [])
            if cl:
                print("      volaji ji: %s" % ", ".join(cl[:6]))
            elif nid not in entry_kind and n["type"] not in ("module", "app"):
                print("      volaji ji: NIKDO (v grafu neni zadny volajici)")
            if ce:
                print("      vola: %s" % ", ".join(ce[:6]))
            if n.get("reachable_from"):
                print("      dosazitelne z: %s" % ", ".join(n["reachable_from"][:4]))
            if nid in tmpl:
                print("      sablona what: %s" % tmpl[nid]["what"])
                print("      sablona why : %s" % tmpl[nid]["why"])
        if with_source:
            print()
            print_source(app_path, f, nodes)

    print("\n" + "=" * 78)
    print("K POPISU CELKEM: %d uzlu" % remaining)
    print("Az budes hotov: .venv/Scripts/python.exe scripts/verify_batch.py %s"
          % batch_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
