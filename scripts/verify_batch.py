"""
Kontrola jedne davky: ma kazdy uzel z davky popisek?

Spousti to subagent na konci sve prace i orchestrator po jejim prevzeti.
Aktualizuje stav davky v data/batches.json (`done` / `partial`).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE  # noqa: E402

DATA = HERE / "data"
VALID_CONF = {"high", "medium", "low", "template"}


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Pouziti: verify_batch.py <BATCH_ID> [--quiet]")
    batch_id = sys.argv[1]
    quiet = "--quiet" in sys.argv

    payload = json.loads((DATA / "batches.json").read_text(encoding="utf-8"))
    batch = next((b for b in payload["batches"] if b["id"] == batch_id), None)
    if batch is None:
        raise SystemExit("Davka '%s' neexistuje." % batch_id)
    app = batch["app"]

    sub = json.loads((DATA / "apps" / (app + ".graph.json")).read_text(
        encoding="utf-8"))
    tmpl_path = DATA / "descriptions_template.json"
    tmpl = json.loads(tmpl_path.read_text(encoding="utf-8")) if tmpl_path.exists() \
        else {}

    expected = []
    for f in batch["files"]:
        for n in sub["nodes_by_file"].get(f, []):
            expected.append(n["id"])

    outp = DATA / "descriptions" / app / (batch_id + ".json")
    got = {}
    bad_shape = []
    if outp.exists():
        try:
            got = json.loads(outp.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit("CHYBA: %s neni platny JSON (%s)" % (outp, exc))
        for k, v in got.items():
            if not isinstance(v, dict) or "what" not in v or "why" not in v:
                bad_shape.append(k)
            elif v.get("confidence") not in VALID_CONF:
                bad_shape.append(k)

    covered = {nid for nid in expected if nid in got or nid in tmpl}
    missing = [nid for nid in expected if nid not in covered]

    # posledni davka app?
    app_batches = [b for b in payload["batches"] if b["app"] == app]
    is_last = app_batches and app_batches[-1]["id"] == batch_id
    app_doc = HERE / "docs" / "apps" / (app + ".md")

    ok = not missing and not bad_shape and (not is_last or app_doc.exists())

    batch["described"] = len(covered)
    batch["status"] = "done" if ok else ("partial" if covered else "pending")
    (DATA / "batches.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    if not quiet:
        print("DAVKA %s | app %s" % (batch_id, app))
        print("  ocekavano %d, popsano %d (z toho sablonou %d)"
              % (len(expected), len(covered),
                 sum(1 for n in expected if n in tmpl and n not in got)))
        if bad_shape:
            print("  SPATNY TVAR u %d zaznamu (chybi what/why nebo confidence "
                  "neni high|medium|low): %s" % (len(bad_shape),
                                                 ", ".join(bad_shape[:10])))
        if missing:
            print("  CHYBI %d popisku:" % len(missing))
            for m in missing[:60]:
                print("    " + m)
            if len(missing) > 60:
                print("    ... a dalsich %d" % (len(missing) - 60))
        if is_last:
            print("  POSLEDNI DAVKA APP - napis jeste docs/apps/%s.md%s"
                  % (app, " (uz existuje)" if app_doc.exists() else ""))
        print("  " + ("OK - davka je hotova" if ok else "NENI HOTOVO"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
