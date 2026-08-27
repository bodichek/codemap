"""
Faze 0 - orientace v projektu. Ciste staticka analyza (AST + filesystem).
Vystup: <workspace>/docs/ORIENTATION.md, data/orientation.json a codemap.toml.

Funguje na libovolnem Python projektu. Django rozpozna podle `INSTALLED_APPS`
a rozdeli kod po app; kdyz zadne settings nenajde, bere kazdy balicek prvni
urovne jako "app" a vse ostatni jako `_shared`.

Cestu k projektu dostane argumentem. Nikdy nic nezapisuje do analyzovaneho
projektu a nikdy nespousti jeho kod.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (HARD_EXCLUDE_DIRS, HERE, WS, decorator_str,  # noqa: E402
                    detect_stack, dotted, guess_project_name, iter_py_files,
                    literal, load_config, loc, module_name, parse, read_text,
                    stack_libs)

def _target() -> Path:
    """Cesta k projektu: argument, jinak `app_path` z uz existujici konfigurace."""
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args:
        return Path(args[0]).expanduser().resolve()
    cfg_file = WS / "codemap.toml"
    if cfg_file.exists():
        return Path(load_config(cfg_file)["targets"]["app_path"]).resolve()
    raise SystemExit(
        "Chybi cesta k projektu.\n"
        "  python run.py init <cesta-k-projektu>")


APP_PATH = _target()
if not APP_PATH.is_dir():
    raise SystemExit("Cesta '%s' neexistuje nebo neni adresar." % APP_PATH)


# --------------------------------------------------------------------------- settings
def extract_assign(tree, name):
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id == name:
                    return node.value
    return None


def installed_apps(settings_file):
    tree = parse(settings_file)
    if tree is None:
        return []
    node = extract_assign(tree, "INSTALLED_APPS")
    if node is None:
        return []
    vals = []
    for el in getattr(node, "elts", []):
        v = literal(el)
        if isinstance(v, str):
            vals.append(v)
    return vals


def str_list(settings_file, name):
    tree = parse(settings_file)
    if tree is None:
        return []
    node = extract_assign(tree, name)
    v = literal(node) if node is not None else None
    return list(v) if isinstance(v, (list, tuple)) else []


def root_urlconf(settings_file):
    tree = parse(settings_file)
    if tree is None:
        return "core.urls"
    node = extract_assign(tree, "ROOT_URLCONF")
    v = literal(node) if node is not None else None
    return v if isinstance(v, str) else "core.urls"


def context_processors(settings_file):
    tree = parse(settings_file)
    if tree is None:
        return []
    node = extract_assign(tree, "TEMPLATES")
    v = literal(node) if node is not None else None
    out = []
    if isinstance(v, list):
        for entry in v:
            if isinstance(entry, dict):
                out += list((entry.get("OPTIONS") or {}).get("context_processors") or [])
    return out


# --------------------------------------------------------------------------- entry points
HTTP_VERBS = ("get", "post", "put", "patch", "delete")
ROUTER_HEADS = ("router", "api", "public_router", "content_router")


def scan_entry_points(files):
    """Vraci dict kategorie -> seznam {qualname, file, line, detail}."""
    ep = defaultdict(list)
    for rel in files:
        abs_p = APP_PATH / rel
        tree = parse(abs_p)
        if tree is None:
            continue
        mod = module_name(rel)
        src = read_text(abs_p)
        is_urls = "urls" in rel.stem

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fname = dotted(node.func).split(".")[-1]

                if is_urls and fname in ("path", "re_path"):
                    route = literal(node.args[0]) if node.args else None
                    if len(node.args) > 1:
                        a1 = node.args[1]
                        if isinstance(a1, ast.Call) and dotted(a1.func).endswith("include"):
                            inc = literal(a1.args[0]) if a1.args else None
                            ep["url_include"].append({
                                "qualname": str(inc), "file": str(rel), "line": node.lineno,
                                "detail": "include na route " + repr(route)})
                            continue
                        target = dotted(a1)
                        if target:
                            ep["url_view"].append({
                                "qualname": target, "file": str(rel), "line": node.lineno,
                                "detail": "route " + repr(route)})

                if dotted(node.func).endswith(".connect"):
                    tgt = dotted(node.args[0]) if node.args else ""
                    if tgt:
                        ep["signal"].append({
                            "qualname": tgt, "file": str(rel), "line": node.lineno,
                            "detail": dotted(node.func)})

                if fname in ("async_task", "schedule"):
                    tgt = literal(node.args[0]) if node.args else None
                    if isinstance(tgt, str) and "." in tgt:
                        ep["background_task"].append({
                            "qualname": tgt, "file": str(rel), "line": node.lineno,
                            "detail": fname})

            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in node.decorator_list:
                    ds = decorator_str(d)
                    head = ds.split(".")[0]
                    verb = ds.split(".")[-1]
                    if head in ROUTER_HEADS and verb in HTTP_VERBS:
                        route = None
                        if isinstance(d, ast.Call) and d.args:
                            route = literal(d.args[0])
                        ep["api_endpoint"].append({
                            "qualname": mod + "." + node.name, "file": str(rel),
                            "line": node.lineno,
                            "detail": verb.upper() + " " + str(route)})
                    if ds.endswith("receiver"):
                        sig = ""
                        if isinstance(d, ast.Call) and d.args:
                            sig = dotted(d.args[0]) or str(literal(d.args[0]))
                        ep["signal"].append({
                            "qualname": mod + "." + node.name, "file": str(rel),
                            "line": node.lineno, "detail": "receiver " + sig})

        if "management" in rel.parts and "commands" in rel.parts and rel.name != "__init__.py":
            ep["management_command"].append({
                "qualname": mod + ".Command.handle", "file": str(rel), "line": 1,
                "detail": rel.stem})

        # Substringovy sken by chytil i tenhle skript, proto se vyzaduje
        # skutecny import wagtailu v tom souboru.
        if "hooks.register" in src and re.search(r"^\s*(from|import)\s+wagtail",
                                                 src, re.M):
            ep["wagtail_hook"].append({
                "qualname": mod, "file": str(rel), "line": 1, "detail": "wagtail hooks"})
    return ep


# --------------------------------------------------------------------------- app profil
FEATURE_FILES = {
    "models": ("models.py", "models"),
    "views": ("views.py", "views"),
    "urls": ("urls.py", "urls"),
    "admin": ("admin.py", "admin"),
    "signals": ("signals.py", "signals"),
    "tasks": ("tasks.py", "tasks"),
    "api": ("api.py", "api"),
    "forms": ("forms.py", "forms"),
    "services": ("services.py", "services"),
    "middleware": ("middleware.py", "middleware"),
    "templatetags": (None, "templatetags"),
    "management": (None, "management"),
}


def app_profile(app_dir):
    feats = []
    for key, (fname, dname) in FEATURE_FILES.items():
        hit = False
        if fname and (app_dir / fname).exists():
            hit = True
        if dname and (app_dir / dname).is_dir():
            hit = True
        if hit:
            feats.append(key)
    return feats


# Vzory souboru, ktere v korenu projektu stoji za zminku (tajemstvi, data, smlouvy).
LOOSE_PATTERNS = ("*.sqlite3", "*.db", ".env", ".env.*", "*.pem", "*.key", "*.pfx",
                  "*.docx", "*.xlsx", "*.csv", "*.dump", "*.sql", "*.bak")


def find_loose_files(root: Path, limit: int = 12):
    out = []
    for pat in LOOSE_PATTERNS:
        for p in sorted(root.glob(pat)):
            if p.is_file() and p.name not in out:
                out.append(p.name)
    return out[:limit]


def find_nested_copies(root: Path, min_files: int = 300):
    """Vyloucene stromy, ktere by jinak analyzu nafoukly.

    Typicky vnorena virtualni prostredi, worktree agentu nebo kopie repa.
    Poznaji se podle vlastniho `.git` nebo podle stovek `.py` uvnitr vyloucene
    cesty. Do analyzy nevstupuji - tohle je jen upozorneni pro cloveka.
    """
    import os as _os
    out = []
    for dirpath, dirnames, filenames in _os.walk(root):
        rel = Path(dirpath).relative_to(root)
        if rel == Path("."):
            continue
        parts = set(rel.parts)
        own_repo = ".git" in dirnames and rel != Path(".")
        if not (parts & HARD_EXCLUDE_DIRS) and not own_repo:
            continue
        n = sum(1 for _r, _d, fs in _os.walk(dirpath) for f in fs
                if f.endswith(".py"))
        if n >= min_files or (own_repo and n > 0):
            out.append((rel.as_posix(), n))
        dirnames[:] = []
    return sorted(out, key=lambda x: -x[1])[:10]


def toml_str(s):
    return '"' + str(s).replace("\\", "/").replace('"', '\\"') + '"'


def scan_import_roots(files, local_dirs):
    """Koreny importu, ktere nejsou z projektu ani ze standardni knihovny.

    Slouzi k rozpoznani stacku. Cte se z AST, nic se neimportuje.
    """
    roots = set()
    for rel in files:
        tree = parse(APP_PATH / rel)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    roots.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level:            # relativni import - vlastni kod
                    continue
                if node.module:
                    roots.add(node.module.split(".")[0])
    std = getattr(sys, "stdlib_module_names", set())
    return {r for r in roots
            if r and r not in local_dirs and r not in std and not r.startswith("_")}


def main():
    docs = HERE / "docs"
    docs.mkdir(exist_ok=True)
    (HERE / "data").mkdir(exist_ok=True)

    all_files = sorted(iter_py_files(APP_PATH))
    settings_candidates = [f for f in all_files
                           if "settings" in f.parts or f.name.startswith("settings")]
    best, best_apps = None, []
    for s in settings_candidates:
        apps = installed_apps(APP_PATH / s)
        if len(apps) > len(best_apps):
            best, best_apps = s, apps
    settings_module = module_name(best) if best else "core.settings.base"

    root_dirs = set()
    for p in all_files:
        if len(p.parts) > 1:
            root_dirs.add(p.parts[0])

    local_apps, third_party = [], []
    for entry in best_apps:
        top = entry.split(".")[0]
        if top in root_dirs and (APP_PATH / top).is_dir():
            if top not in local_apps:
                local_apps.append(top)
        else:
            third_party.append(entry)

    candidate_dirs = sorted(d for d in root_dirs
                            if (APP_PATH / d / "__init__.py").exists())
    if not local_apps:
        # Neni to Django (nebo se settings nenasly). Kazdy balicek je "app";
        # kdyz projekt balicky nema, seskup aspon podle adresaru se zdrojaky.
        local_apps = list(candidate_dirs)
        if not local_apps:
            local_apps = sorted({p.parts[0] for p in all_files if len(p.parts) > 1})
        not_installed = []
    else:
        not_installed = [d for d in candidate_dirs if d not in local_apps]

    files_by_app = defaultdict(list)
    for rel in all_files:
        top = rel.parts[0] if len(rel.parts) > 1 else "_shared"
        key = top if (top in local_apps or top in not_installed) else "_shared"
        files_by_app[key].append(rel)

    import_roots = scan_import_roots(all_files, root_dirs)
    ep = scan_entry_points(all_files)
    ep_by_app = defaultdict(lambda: defaultdict(list))
    for cat, items in ep.items():
        for it in items:
            top = Path(it["file"]).parts[0]
            key = top if (top in local_apps or top in not_installed) else "_shared"
            ep_by_app[key][cat].append(it)

    rows = []
    for app in sorted(set(local_apps) | set(not_installed) | {"_shared"}):
        fl = files_by_app.get(app, [])
        n_loc = sum(loc(APP_PATH / f) for f in fl)
        feats = app_profile(APP_PATH / app) if (APP_PATH / app).is_dir() else []
        eps = {k: v for k, v in ep_by_app.get(app, {}).items()}
        rows.append({
            "name": app,
            "path": app if app != "_shared" else ".",
            "files": len(fl),
            "loc": n_loc,
            "features": feats,
            "entry_counts": {k: len(v) for k, v in eps.items()},
            "entry_points": eps,
            "not_installed": app in not_installed,
            "file_list": [str(f) for f in fl],
        })
    rows.sort(key=lambda r: -r["loc"])

    payload = {
        "app_path": str(APP_PATH),
        "settings_module": settings_module,
        "root_urlconf": root_urlconf(APP_PATH / best) if best else "core.urls",
        "installed_local": local_apps,
        "third_party": third_party,
        "not_installed": not_installed,
        "middleware": str_list(APP_PATH / best, "MIDDLEWARE") if best else [],
        "context_processors": context_processors(APP_PATH / best) if best else [],
        "settings_candidates": [str(s) for s in settings_candidates],
        "is_django": bool(best),
        "stack": {k: v for k, v in detect_stack(APP_PATH).items()
                  if k != "dep_text"},
        "stack_libs": stack_libs(detect_stack(APP_PATH).get("dep_text"),
                                 import_roots),
        "project_name": guess_project_name(APP_PATH),
        "apps": rows,
    }
    (HERE / "data" / "orientation.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    total_loc = sum(r["loc"] for r in rows)
    stack = detect_stack(APP_PATH)
    libs = stack_libs(stack.get("dep_text"), import_roots)

    # ---------------------------------------------------------------- ORIENTATION.md
    L = []
    L.append("# ORIENTATION - " + guess_project_name(APP_PATH))
    L.append("")
    L.append("Cesta: `" + str(APP_PATH) + "`  ")
    if stack["python"]:
        L.append("Python: `" + stack["python"] + "`  ")
    if stack["manager"]:
        L.append("Sprava zavislosti: **" + stack["manager"] + "** (podle "
                 + ", ".join("`" + x + "`" for x in stack["sources"]) + ")  ")
    if libs:
        L.append("Stack: " + ", ".join(libs) + "  ")
    if best:
        L.append("Primarni settings modul: `" + settings_module + "` ("
                 + str(len(best_apps)) + " polozek v INSTALLED_APPS)  ")
        others = [module_name(x) for x in settings_candidates if x != best]
        L.append("Dalsi settings moduly: "
                 + (", ".join("`" + o + "`" for o in others) or "-") + "  ")
        L.append("ROOT_URLCONF: `" + payload["root_urlconf"] + "`  ")
    else:
        L.append("Django settings nenalezeny - kod je rozdelen podle balicku "
                 "prvni urovne.  ")
    L.append("Souboru k analyze: **" + str(len(all_files)) + "**, radku: **"
             + str(total_loc) + "**")
    L.append("")
    L.append("## Tabulka app")
    L.append("")
    L.append("| app | radky | soubory | entry pointy | vlastnosti | poznamka |")
    L.append("|---|---:|---:|---|---|---|")
    for r in rows:
        epsum = ", ".join(k + ":" + str(v) for k, v in sorted(r["entry_counts"].items())) or "-"
        note = "NENI v INSTALLED_APPS" if r["not_installed"] else (
            "sdileny kod mimo app (core, scripts, root)" if r["name"] == "_shared" else "")
        L.append("| `" + r["name"] + "` | " + str(r["loc"]) + " | " + str(r["files"])
                 + " | " + epsum + " | " + (", ".join(r["features"]) or "-") + " | " + note + " |")
    L.append("")
    L.append("| **celkem** | **" + str(total_loc) + "** | **" + str(len(all_files))
             + "** | | | |")
    L.append("")

    L.append("## Entry pointy podle typu")
    L.append("")
    order = ["url_include", "url_view", "api_endpoint", "management_command",
             "background_task", "signal", "wagtail_hook"]
    for cat in order + [c for c in sorted(ep) if c not in order]:
        if cat not in ep:
            continue
        items = sorted(ep[cat], key=lambda x: (x["file"], x["line"]))
        L.append("### " + cat + " (" + str(len(items)) + ")")
        L.append("")
        for it in items[:250]:
            L.append("- `" + it["qualname"] + "` - " + it["file"] + ":"
                     + str(it["line"]) + " - " + it["detail"])
        if len(items) > 250:
            L.append("- ... a dalsich " + str(len(items) - 250)
                     + " (uplny seznam v `data/orientation.json`)")
        L.append("")

    L.append("## MIDDLEWARE (poradi ze settings)")
    L.append("")
    for m in payload["middleware"]:
        L.append("- `" + m + "`")
    L.append("")
    L.append("## Context processors")
    L.append("")
    for c in payload["context_processors"]:
        L.append("- `" + c + "`")
    L.append("")

    L.append("## Vyloucene cesty")
    L.append("")
    L.append("Vzdy: " + ", ".join("`" + d + "/`" for d in sorted(HARD_EXCLUDE_DIRS))
             + ", `test_*.py`, `conftest.py`.")
    L.append("")
    nested = find_nested_copies(APP_PATH)
    if nested:
        L.append("Navic **velke vyloucene stromy** - vnorena prostredi, worktree "
                 "nebo kopie repa. Bez vylouceni by se soubory pocitaly vickrat:")
        L.append("")
        for rel, n in nested:
            L.append("- `" + rel + "/**` - " + str(n) + " souboru `.py`")
        L.append("")

    L.append("## Napadnosti")
    L.append("")
    if not_installed:
        L.append("- Adresare s `__init__.py`, ktere nejsou v `INSTALLED_APPS` (flag "
                 "`not_installed`, presto analyzovany): "
                 + ", ".join("`" + a + "`" for a in not_installed))
    if third_party:
        L.append("- Treti strany v INSTALLED_APPS (" + str(len(third_party)) + "): "
                 + ", ".join("`" + t + "`" for t in sorted(third_party)))
    extra = sorted(import_roots - {t.split(".")[0] for t in third_party})
    if extra:
        L.append("- Importovane knihovny mimo INSTALLED_APPS ("
                 + str(len(extra)) + "): "
                 + ", ".join("`" + t + "`" for t in extra[:40])
                 + (" ..." if len(extra) > 40 else ""))
    loose = find_loose_files(APP_PATH)
    if loose:
        L.append("- V korenu lezi soubory mimo rozsah analyzy kodu, ale stoji za "
                 "zminku: " + ", ".join("`" + x + "`" for x in loose))
    L.append("")
    (docs / "ORIENTATION.md").write_text("\n".join(L), encoding="utf-8")

    # ---------------------------------------------------------------- codemap.toml
    T = []
    T.append("# Konfigurace codemap. Generovano scripts/orient.py (faze 0).")
    T.append("")
    T.append("[targets]")
    T.append("app_path = " + toml_str(APP_PATH))
    T.append("settings_module = " + toml_str(settings_module))
    T.append("root_urlconf = " + toml_str(payload["root_urlconf"]))
    T.append("exclude = [")
    for pat in ["**/migrations/**", "**/tests/**", "**/test_*.py", "**/conftest.py",
                "**/.claude/**", "**/worktrees/**", "**/transcripts/**",
                "**/static/**", "**/staticfiles/**", "**/media/**", "**/templates/**",
                "**/locale/**", "**/node_modules/**", "**/.venv/**", "**/__pycache__/**",
                "**/.git/**", "**/.github/**", "**/nginx/**", "**/deploy/**"]:
        T.append("  " + toml_str(pat) + ",")
    T.append("]")
    T.append("")
    T.append("[budget]")
    T.append("# max_batches je limit PRO TENTO BEH, ne pro cely projekt.")
    T.append("max_batches = 40")
    T.append("max_estimated_tokens = 3000000")
    T.append("batch_target_loc = 3500")
    T.append("max_parallel_subagents = 4")
    T.append("")
    T.append("[tools]")
    T.append("graphviz = false        # `dot` neni na stroji - .dot rendery se preskakuji")
    T.append("graphify = false        # neni na PyPI - komunity pocita networkx (Louvain)")
    T.append("pyan3 = true")
    T.append("code2flow = true")
    T.append("vulture = true")
    T.append("radon = true")
    T.append("")
    for r in rows:
        eps = []
        for cat in ("url_include", "api_endpoint", "management_command",
                    "background_task", "signal"):
            for it in r["entry_points"].get(cat, [])[:40]:
                eps.append(it["qualname"])
        seen, uniq = set(), []
        for e in eps:
            if e not in seen:
                seen.add(e)
                uniq.append(e)
        T.append("[[apps]]")
        T.append("name = " + toml_str(r["name"]))
        T.append("path = " + toml_str(r["path"]))
        T.append("loc = " + str(r["loc"]))
        T.append("files = " + str(r["files"]))
        T.append("not_installed = " + ("true" if r["not_installed"] else "false"))
        T.append("entry_points = [")
        for e in uniq:
            T.append("  " + toml_str(e) + ",")
        T.append("]")
        T.append("")
    (HERE / "codemap.toml").write_text("\n".join(T), encoding="utf-8")

    print("apps=" + str(len(rows)) + " files=" + str(len(all_files)) + " loc=" + str(total_loc))
    for r in rows:
        print("  %-16s %7d loc  %4d files  %4d eps" % (
            r["name"], r["loc"], r["files"], sum(r["entry_counts"].values())))
    print("entry point kategorie: " + ", ".join(
        k + "=" + str(len(v)) for k, v in sorted(ep.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
