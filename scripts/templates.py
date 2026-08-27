"""
Sablonove popisky pro mechanicke vzory (uspora bez ztraty pokryti).

Popise automaticky jen to, kde by model jen opakoval totez. Dosazuje konkretni
nazvy trid a poli z AST - popisek musi byt konkretni, ne "vraci string".
Vysledky dostanou `confidence: "template"`; subagent je JEN ZKONTROLUJE.

Tvrde pravidlo: kdyz telo obsahuje cokoliv navic (podminku, volani, vyjimku),
sablona se NEPOUZIJE a popisek pise subagent.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config, parse  # noqa: E402

DATA = HERE / "data"


# --------------------------------------------------------------------------- pomocne
def body_without_docstring(fn):
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and \
            isinstance(body[0].value, ast.Constant) and \
            isinstance(body[0].value.value, str):
        body = body[1:]
    return body


def is_trivial_init(fn):
    """__init__, ktery jen priradi parametry do self (+ pripadne super().__init__)."""
    for st in body_without_docstring(fn):
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
            f = st.value.func
            if isinstance(f, ast.Attribute) and f.attr == "__init__" and \
                    isinstance(f.value, ast.Call) and \
                    getattr(f.value.func, "id", "") == "super":
                continue
            return False
        if not isinstance(st, (ast.Assign, ast.AnnAssign)):
            return False
        targets = st.targets if isinstance(st, ast.Assign) else [st.target]
        for t in targets:
            if not (isinstance(t, ast.Attribute) and
                    getattr(t.value, "id", "") == "self"):
                return False
        val = st.value
        if val is not None and not isinstance(val, (ast.Name, ast.Constant,
                                                    ast.Attribute)):
            return False
    return True


def only_super_call(fn, name):
    """save()/delete(), ktere jen volaji super()."""
    body = body_without_docstring(fn)
    if len(body) != 1:
        return False
    st = body[0]
    val = st.value if isinstance(st, (ast.Expr, ast.Return)) else None
    if not isinstance(val, ast.Call):
        return False
    f = val.func
    return isinstance(f, ast.Attribute) and f.attr == name and \
        isinstance(f.value, ast.Call) and getattr(f.value.func, "id", "") == "super"


def single_return_expr(fn):
    """Vraci vyraz jedineho `return`, kdyz je telo prave jeden return."""
    body = body_without_docstring(fn)
    if len(body) == 1 and isinstance(body[0], ast.Return):
        return body[0].value
    return None


def attr_chain(node):
    bits = []
    while isinstance(node, ast.Attribute):
        bits.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        bits.append(node.id)
    return ".".join(reversed(bits))


def fstring_fields(node):
    """Pole pouzita v f-stringu / formatovani - pro popis __str__."""
    out = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute):
            chain = attr_chain(sub)
            if chain.startswith("self."):
                out.append(chain[5:])
    seen, uniq = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def is_empty(fn):
    body = body_without_docstring(fn)
    return len(body) == 0 or (len(body) == 1 and isinstance(body[0], ast.Pass))


def has_control_flow(fn):
    """Cokoliv navic nez prime prirazeni/return -> sablona se nepouzije."""
    for sub in ast.walk(fn):
        if isinstance(sub, (ast.If, ast.For, ast.While, ast.Try, ast.Raise,
                            ast.With, ast.Assert, ast.IfExp, ast.comprehension)):
            return True
    return False


# --------------------------------------------------------------------------- sablony
def describe(fn, node_meta, class_meta, parent_type):
    """Vraci (what, why, notes) nebo None, kdyz sablona neplati."""
    name = fn.name
    cls = class_meta["name"] if class_meta else None
    cls_h = cls or node_meta["file"]

    if name == "__str__" and not has_control_flow(fn):
        expr = single_return_expr(fn)
        if expr is not None:
            fields = fstring_fields(expr)
            popis = ("z pole " + ", ".join("`%s`" % f for f in fields)) \
                if fields else "z konstantniho textu"
            return ("Vraci textovou reprezentaci objektu `%s` %s - zobrazuje se "
                    "v adminu, logach a selectech." % (cls_h, popis),
                    "Vola ji Django vsude, kde se instance `%s` tiskne jako text "
                    "(admin, formulare, `str()`)." % cls_h,
                    "")

    if name == "__repr__" and not has_control_flow(fn):
        if single_return_expr(fn) is not None:
            return ("Vraci ladici reprezentaci objektu `%s` pro vypis v konzoli "
                    "a v logach." % cls_h,
                    "Vola ji `repr()` a debugger, ne aplikacni kod.", "")

    if name == "__init__" and is_trivial_init(fn) and not has_control_flow(fn):
        args = [a.arg for a in fn.args.args if a.arg not in ("self",)]
        popis = ", ".join("`%s`" % a for a in args) or "zadne parametry"
        return ("Ulozi parametry %s do instance `%s` bez dalsi logiky."
                % (popis, cls_h),
                "Vola se pri kazdem vytvoreni instance `%s`." % cls_h, "")

    if cls == "Meta":
        outer = class_meta.get("outer")
        return ("Konfigurace Django tridy `%s` - poradi, nazvy a databazova "
                "nastaveni, ne chovani." % (outer or "nadrazene tridy"),
                "Cte ji Django pri sestaveni modelu/formulare/serializeru, "
                "nikdo ji nevola primo.", "")

    if name == "get_absolute_url" and not has_control_flow(fn):
        return ("Vraci kanonickou URL instance `%s`." % cls_h,
                "Pouziva ji Django admin (tlacitko \"Zobrazit na webu\"), "
                "sablony a presmerovani po ulozeni.", "")

    if name in ("save", "delete") and only_super_call(fn, name):
        cz = "ulozeni" if name == "save" else "smazani"
        return ("Prepis `%s()` bez vlastni logiky - deleguje %s rovnou na "
                "Django." % (name, cz),
                "Existuje jako misto pro budouci rozsireni; chovani je zatim "
                "shodne s rodicem.",
                "Kandidat na odstraneni - metoda nic nemeni.")

    if name == "get_queryset" and not has_control_flow(fn):
        expr = single_return_expr(fn)
        if expr is not None and isinstance(expr, ast.Call) and \
                not any(isinstance(s, ast.keyword) for s in expr.keywords):
            return ("Vraci zakladni queryset pro `%s` bez vlastnich filtru."
                    % cls_h,
                    "Vola ji framework pri kazdem vypisu; filtrovani resi az "
                    "volajici vrstva.", "")

    if name == "clean" and is_empty(fn):
        return ("Prazdna validace `clean()` na `%s` - nic nekontroluje." % cls_h,
                "Django ji vola pri validaci formulare/modelu, aktualne bez "
                "efektu.",
                "Prazdna metoda - bud chybi validace, nebo je metoda zbytecna.")

    if parent_type == "property" and not has_control_flow(fn):
        expr = single_return_expr(fn)
        if isinstance(expr, ast.Attribute):
            chain = attr_chain(expr)
            if chain.startswith("self."):
                return ("Zpristupnuje hodnotu `%s` objektu `%s` jako "
                        "vlastnost." % (chain[5:], cls_h),
                        "Cte se ze sablon a z kodu jako atribut, bez volani "
                        "metody.", "")

    return None


def main():
    cfg = load_config()
    app_path = Path(cfg["targets"]["app_path"])
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    by_id = {n["id"]: n for n in graph["nodes"]}

    # index: (soubor, radek) -> uzel
    at_line = {}
    for n in graph["nodes"]:
        at_line[(n["file"], n["line"])] = n

    out = {}
    per_file_count = {}
    for rel in sorted({n["file"] for n in graph["nodes"] if n["type"] == "module"}):
        tree = parse(app_path / rel)
        if tree is None:
            continue

        # mapa: uzel AST -> obalujici trida
        enclosing = {}

        def walk(node, cls_meta):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    meta = {"name": child.name,
                            "outer": cls_meta["name"] if cls_meta else None}
                    walk(child, meta)
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    enclosing[id(child)] = cls_meta
                    walk(child, cls_meta)
                else:
                    walk(child, cls_meta)

        walk(tree, None)

        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                continue
            meta = at_line.get((rel, fn.lineno))
            if meta is None or meta["id"] in out:
                continue
            if isinstance(fn, ast.ClassDef):
                if fn.name != "Meta":
                    continue
                cls_meta = {"name": "Meta", "outer": None}
                for other in ast.walk(tree):
                    if isinstance(other, ast.ClassDef) and fn in other.body:
                        cls_meta["outer"] = other.name
                res = describe(fn, meta, cls_meta, meta["type"])
            else:
                res = describe(fn, meta, enclosing.get(id(fn)), meta["type"])
            if res is None:
                continue
            what, why, notes = res
            out[meta["id"]] = {"what": what, "why": why, "notes": notes,
                               "confidence": "template", "source": "templates.py"}
            per_file_count[rel] = per_file_count.get(rel, 0) + 1

    (DATA / "descriptions_template.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    total = len([n for n in graph["nodes"]])
    print("[templates] popsano sablonou: %d uzlu z %d (%.1f %%)"
          % (len(out), total, 100.0 * len(out) / max(total, 1)))
    kinds = {}
    for nid in out:
        kinds[by_id[nid]["name"]] = kinds.get(by_id[nid]["name"], 0) + 1
    for k, v in sorted(kinds.items(), key=lambda x: -x[1])[:12]:
        print("   %-24s %4d" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
