"""
Vytvori data/src_mirror/ - kopii POUZE tech .py souboru aplikace, ktere se analyzuji.

Proc: externi nastroje (code2flow, pyan3) neumi vylucovat cesty a seznam 400 souboru
prekracuje bezpecnou delku prikazove radky na Windows (28 kB z 32 kB limitu).
Nad zrcadlem se spousti jako nad jednim adresarem. Aplikace se pritom jen cte.
Idempotentni: kopiruje jen zmenene soubory, mazane odstranuje.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, iter_py_files, load_config  # noqa: E402

MIRROR = HERE / "data" / "src_mirror"


def build():
    cfg = load_config()
    app_path = Path(cfg["targets"]["app_path"])
    wanted = set()
    copied = skipped = 0

    for rel in iter_py_files(app_path):
        src = app_path / rel
        dst = MIRROR / rel
        wanted.add(rel)
        if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime \
                and dst.stat().st_size == src.stat().st_size:
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    removed = 0
    if MIRROR.exists():
        for p in sorted(MIRROR.rglob("*.py"), reverse=True):
            if p.relative_to(MIRROR) not in wanted:
                p.unlink()
                removed += 1

    print("[mirror] %d souboru (%d kopirovano, %d beze zmeny, %d odstraneno) -> %s"
          % (len(wanted), copied, skipped, removed, MIRROR))
    return len(wanted)


if __name__ == "__main__":
    build()
