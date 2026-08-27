"""
Prida do docs/PROGRESS.md radek za kazdou davku, ktera je hotova a jeste
zaznam nema. Spousti orchestrator po kazde vlne subagentu.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE  # noqa: E402

PROGRESS = HERE / "docs" / "PROGRESS.md"


def main():
    data = json.loads((HERE / "data" / "batches.json").read_text(encoding="utf-8"))
    text = PROGRESS.read_text(encoding="utf-8") if PROGRESS.exists() else ""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    added = []
    lines = []
    for b in data["batches"]:
        if b["status"] != "done":
            continue
        marker = "davka %s" % b["id"]
        if marker in text:
            continue
        lines.append("| %s | %s | app %s, %d souboru, %d radku, popsano %d/%d uzlu |"
                     % (ts, marker, b["app"], len(b["files"]), b["loc"],
                        b.get("described", 0), b["nodes"]))
        added.append(b["id"])
    if lines:
        with open(PROGRESS, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("[progress] pridano %d radku: %s" % (len(added), ", ".join(added) or "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
