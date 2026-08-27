"""
Faze 2 - externi analyzatory nad celym projektem najednou (hrany mezi app jsou
to nejcennejsi, po app by se ztratily). Vystupy do data/raw/.
Kazdy nastroj: 3 pokusy, pak preskoc a zaloguj. Nikdy nespousti kod aplikace.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mirror  # noqa: E402
from common import HERE, TOOL, load_config  # noqa: E402

RAW = HERE / "data" / "raw"
MIRROR = HERE / "data" / "src_mirror"
# Nastroje bezi z prostredi NASTROJE (TOOL), ne z pracovniho prostoru ani
# z prostredi analyzovaneho projektu.
BIN = TOOL / ".venv" / "Scripts"
if not BIN.exists():
    BIN = TOOL / ".venv" / "bin"
PY = BIN / ("python.exe" if (BIN / "python.exe").exists() else "python")
if not PY.exists():
    PY = Path(sys.executable)
    BIN = PY.parent

STATUS_PATH = RAW / "tool_status.json"
TIMEOUT = 30 * 60


def log(msg):
    print("[analyze] " + msg, flush=True)


def run(cmd, out_path=None, timeout=TIMEOUT, attempts=3, ok_if_exists=None):
    """Spusti prikaz; stdout do out_path. Vraci (ok, poznamka)."""
    for i in range(1, attempts + 1):
        t0 = time.time()
        try:
            proc = subprocess.run([str(c) for c in cmd], capture_output=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            log("timeout %ds (pokus %d/%d)" % (timeout, i, attempts))
            continue
        except OSError as exc:
            return False, "nespustitelne: " + str(exc)
        dur = time.time() - t0
        if out_path is not None and proc.stdout:
            out_path.write_bytes(proc.stdout)
        check = ok_if_exists if ok_if_exists is not None else out_path
        good = check is not None and check.exists() and check.stat().st_size > 0
        if good or proc.returncode == 0:
            return True, "ok za %.0fs (%d B)" % (
                dur, check.stat().st_size if check and check.exists() else 0)
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        log("selhalo rc=%d (pokus %d/%d): %s" % (
            proc.returncode, i, attempts, err[-1][:200] if err else ""))
    return False, "%d pokusu neuspesnych - preskoceno" % attempts


def main():
    cfg = load_config()
    RAW.mkdir(parents=True, exist_ok=True)
    n_files = mirror.build()
    log("zrcadlo: %d souboru" % n_files)

    status = {}
    if STATUS_PATH.exists():
        try:
            status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        except ValueError:
            status = {}

    force = "--force" in sys.argv

    def skip(name, *outputs):
        if force:
            return False
        return status.get(name, {}).get("ok") and all(
            (RAW / o).exists() for o in outputs)

    def record(name, ok, note, outputs):
        status[name] = {"ok": bool(ok), "note": note, "outputs": list(outputs)}
        STATUS_PATH.write_text(json.dumps(status, ensure_ascii=False, indent=2),
                               encoding="utf-8")
        log("%s: %s" % (name, note))

    # ------------------------------------------------------------------ radon cc
    if not skip("radon_cc", "radon_cc.json"):
        ok, note = run([PY, "-m", "radon", "cc", "-j", "-s", MIRROR],
                       RAW / "radon_cc.json")
        record("radon_cc", ok, note, ["radon_cc.json"])

    # ------------------------------------------------------------------ radon raw
    if not skip("radon_raw", "radon_raw.json"):
        ok, note = run([PY, "-m", "radon", "raw", "-j", MIRROR],
                       RAW / "radon_raw.json")
        record("radon_raw", ok, note, ["radon_raw.json"])

    # ------------------------------------------------------------------ vulture
    # vulture konci rc=3 kdyz neco najde - to je uspech, ne chyba.
    if not skip("vulture", "vulture.txt"):
        out = RAW / "vulture.txt"
        ok, note = run([PY, "-m", "vulture", "--min-confidence", "60", MIRROR],
                       out, attempts=2)
        ok = out.exists()
        record("vulture", ok, note if ok else "vystup nevznikl", ["vulture.txt"])

    # ------------------------------------------------------------------ code2flow
    if not skip("code2flow", "code2flow.json"):
        out = RAW / "code2flow.json"
        C2F = BIN / "code2flow.exe"
        if not C2F.exists():
            C2F = BIN / "code2flow"
        ok, note = run([C2F, "--language", "py", "--output", out,
                        "--skip-parse-errors", "--no-trimming", "--quiet", MIRROR],
                       RAW / "code2flow.stdout.txt", attempts=2, ok_if_exists=out)
        record("code2flow", out.exists() and out.stat().st_size > 0, note,
               ["code2flow.json"])

    # ------------------------------------------------------------------ pyan3
    # pyan3 chce explicitni soubory a pada na velikosti; pri neuspechu delime po app.
    if not skip("pyan3", "pyan3.dot"):
        out = RAW / "pyan3.dot"
        files = sorted(str(p) for p in MIRROR.rglob("*.py"))
        ok, note = run([PY, "-m", "pyan", "--dot", "--grouped", "--annotated",
                        "--no-defines"] + files, out, attempts=1, timeout=20 * 60)
        if not (out.exists() and out.stat().st_size > 0):
            log("pyan3 nad celkem neprosel - delim po app")
            parts, tried = [], 0
            for app in cfg.get("apps", []):
                sub = sorted(str(p) for p in (MIRROR / app["path"]).rglob("*.py")) \
                    if (MIRROR / app["path"]).is_dir() else []
                if not sub:
                    continue
                tried += 1
                p = RAW / ("pyan3_%s.dot" % app["name"])
                run([PY, "-m", "pyan", "--dot", "--grouped", "--annotated",
                     "--no-defines"] + sub, p, attempts=1, timeout=10 * 60)
                if p.exists() and p.stat().st_size > 0:
                    parts.append(p.name)
            record("pyan3", bool(parts), "po app: %d/%d uspesne" % (len(parts), tried),
                   parts)
        else:
            record("pyan3", True, note, ["pyan3.dot"])

    log("hotovo: " + ", ".join("%s=%s" % (k, "ok" if v["ok"] else "SKIP")
                               for k, v in status.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
