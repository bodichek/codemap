"""
Sdilene utility pro codemap. Ciste staticka analyza — nikdy neimportuje kod aplikace.

Dve korenove cesty, ktere se nesmi plest:

  TOOL  - repozitar nastroje (scripts/, vendor/, run.py). Jen se z nej cte.
  WS    - pracovni prostor JEDNOHO analyzovaneho projektu. Sem se zapisuje vse:
          codemap.toml, data/, docs/, output/.

`WS` se bere z promenne prostredi `CODEMAP_WS`, kterou nastavuje run.py.
Kdyz nastavena neni, WS == TOOL (chovani puvodni jednoprojektove verze).

`HERE` je alias na WS - drzi zpetnou kompatibilitu vsech skriptu, ktere pisou
do `HERE / "data"`.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

TOOL = Path(__file__).resolve().parent.parent
WS = Path(os.environ.get("CODEMAP_WS") or TOOL).resolve()
HERE = WS

# Adresare, ktere se nikdy neanalyzuji (viz Rozhodovaci pravidla v promptu).
HARD_EXCLUDE_DIRS = {
    ".git", ".github", "node_modules", ".venv", "venv", "env", "__pycache__",
    "staticfiles", "static", "media", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    "htmlcov", ".visual", "migrations", "tests", ".idea", ".vscode", "locale",
    "templates", "nginx", "deploy", "dist", "build", ".claude",
    # vlastni artefakt codemap (zrcadlo zdrojaku). Presne vylouceni celeho
    # pracovniho prostoru resi iter_py_files pres WS.
    "src_mirror",
}
# Cesty, ktere jsou kopiemi repa uvnitr repa (jinak by se vse pocitalo vicekrat).
HARD_EXCLUDE_SUBSTR = (
    os.sep + ".claude" + os.sep,
    os.sep + "worktrees" + os.sep,
    os.sep + "transcripts" + os.sep,
)


def load_config(path: Path | None = None) -> dict:
    path = path or (WS / "codemap.toml")
    if not Path(path).exists():
        raise SystemExit(
            "Chybi %s.\n"
            "Zaloz pracovni prostor:  python run.py init <cesta-k-projektu>" % path)
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def app_path() -> Path:
    """Korenovy adresar analyzovaneho projektu."""
    return Path(load_config()["targets"]["app_path"])


# --------------------------------------------------------------------------- stack
DEP_FILES = ("pyproject.toml", "requirements.txt", "requirements/base.txt",
             "Pipfile", "setup.cfg", "setup.py", "environment.yml")

# Knihovny, ktere meni tvar grafu - vyplati se je hlasit uzivateli nahoru.
NOTABLE = [
    ("django", "Django"), ("ninja", "django-ninja (REST)"),
    ("rest_framework", "Django REST Framework"), ("djangorestframework", "Django REST Framework"),
    ("django-q", "django-q2 (fronty)"), ("celery", "Celery (fronty)"),
    ("wagtail", "Wagtail CMS"), ("pgvector", "pgvector"),
    ("flask", "Flask"), ("fastapi", "FastAPI"), ("starlette", "Starlette"),
    ("sqlalchemy", "SQLAlchemy"), ("pydantic", "pydantic"),
    ("htmx", "HTMX"), ("channels", "Django Channels"),
]


def detect_stack(root: Path) -> dict:
    """Zjisti z deklaraci zavislosti, na cem projekt stoji.

    Ciste cteni souboru - nic se neinstaluje ani neimportuje. Kdyz se nic nenajde,
    vrati prazdne pole; report to pak proste neuvede.
    """
    text, found_in = "", []
    for name in DEP_FILES:
        p = root / name
        if p.exists():
            found_in.append(name)
            try:
                text += p.read_text(encoding="utf-8", errors="replace").lower() + "\n"
            except OSError:
                pass

    manager = None
    if "[tool.poetry]" in text:
        manager = "Poetry"
    elif "[tool.uv]" in text or (root / "uv.lock").exists():
        manager = "uv"
    elif "[tool.pdm]" in text:
        manager = "PDM"
    elif "[project]" in text:
        manager = "PEP 621 (pyproject)"
    elif "requirements.txt" in found_in:
        manager = "pip + requirements.txt"
    elif "Pipfile" in found_in:
        manager = "Pipenv"

    py = None
    m = re.search(r"(?:requires-python|python_requires|python)\s*=\s*[\"']([^\"']+)",
                  text)
    if m:
        py = m.group(1)

    return {"manager": manager, "python": py, "dep_text": text, "sources": found_in}


def stack_libs(dep_text, import_roots=()):
    """Knihovny, ktere meni tvar grafu - z deklarovanych zavislosti i z importu.

    Deklarace nekdy nestaci (lock soubor, extra requirements), importy nelzou.
    Proto se berou oba zdroje.
    """
    hay = "\n".join([dep_text or ""] + sorted(import_roots))
    libs, seen = [], set()
    for key, label in NOTABLE:
        # pred klicem nesmi byt znak jmena; za nim smi byt cokoliv (django-q2)
        if re.search(r"(^|[^a-z0-9_.])" + re.escape(key), hay) and label not in seen:
            seen.add(label)
            libs.append(label)
    return libs


def guess_project_name(root: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", root.name).strip("_") or "projekt"


def is_excluded(rel: Path) -> bool:
    s = os.sep + str(rel) + os.sep
    if any(x in s for x in HARD_EXCLUDE_SUBSTR):
        return True
    parts = set(rel.parts)
    if parts & HARD_EXCLUDE_DIRS:
        return True
    if rel.name.startswith("test_") or rel.name == "conftest.py":
        return True
    return False


def iter_py_files(root: Path):
    """Vrati vsechny .py soubory projektu po vyloucenich, jako relativni cesty.

    Nikdy nevraci nic z pracovniho prostoru codemap. Bez toho by analyza
    projektu, uvnitr ktereho workspace lezi (typicky analyza sebe sama),
    nasla zrcadlo zdrojaku a kazdy soubor by se zapocital dvakrat.
    """
    root = Path(root).resolve()
    try:
        ws_inside = WS.resolve().relative_to(root)
    except (ValueError, OSError):
        ws_inside = None
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        if ws_inside is not None and (rel_dir == ws_inside
                                      or ws_inside in rel_dir.parents):
            dirnames[:] = []
            continue
        dirnames[:] = [
            d for d in dirnames
            if d not in HARD_EXCLUDE_DIRS and not is_excluded(rel_dir / d)
        ]
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            rel = (rel_dir / fn) if str(rel_dir) != "." else Path(fn)
            if is_excluded(rel):
                continue
            yield rel


def read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def parse(p: Path) -> ast.Module | None:
    try:
        return ast.parse(read_text(p), filename=str(p))
    except SyntaxError:
        return None


def loc(p: Path) -> int:
    try:
        return sum(1 for _ in open(p, encoding="utf-8", errors="ignore"))
    except OSError:
        return 0


def module_name(rel: Path) -> str:
    """apps/orders/views.py -> apps.orders.views ; x/__init__.py -> x"""
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def literal(node):
    """Bezpecne vytazeni literalu; vraci None kdyz to neni konstanta."""
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def dotted(node) -> str:
    """ast.Attribute/Name -> 'a.b.c'"""
    bits = []
    while isinstance(node, ast.Attribute):
        bits.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        bits.append(node.id)
    elif isinstance(node, ast.Call):
        return dotted(node.func)
    return ".".join(reversed(bits))


def decorator_str(node) -> str:
    if isinstance(node, ast.Call):
        return dotted(node.func)
    return dotted(node) or getattr(node, "id", "")
