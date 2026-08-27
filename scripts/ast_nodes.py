"""
Extrakce VSECH uzlu z AST - zaklad grafu a zaruka 100% pokryti.

Nastroje (pyan3, code2flow) vidi jen to, co pochopi. Tenhle modul projde kazdy
soubor pres `ast` a vyrobi uzel pro app, modul, tridu, metodu, volnou funkci,
vnorenou funkci, lambdu prirazenou do jmena, property, classmethod, staticmethod.
Zaroven vytahne hrany `contains`, `imports`, `inherits` a `calls` (rozliseni volani
podle importni tabulky souboru).

Nikdy neimportuje ani nespousti kod aplikace.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, iter_py_files, literal, load_config, module_name, parse  # noqa: E402

# --------------------------------------------------------------------------- typy uzlu
DJANGO_BASE_TYPE = [
    ("models.Model", "model"), ("Model", "model"), ("AbstractUser", "model"),
    ("AbstractBaseUser", "model"), ("Page", "model"), ("ClusterableModel", "model"),
    ("forms.Form", "form"), ("forms.ModelForm", "form"), ("Form", "form"),
    ("ModelForm", "form"), ("Schema", "schema"), ("ModelSchema", "schema"),
    ("Serializer", "serializer"), ("ModelSerializer", "serializer"),
    ("ViewSet", "viewset"), ("ModelViewSet", "viewset"),
    ("View", "view"), ("TemplateView", "view"), ("ListView", "view"),
    ("DetailView", "view"), ("CreateView", "view"), ("UpdateView", "view"),
    ("DeleteView", "view"), ("FormView", "view"), ("RedirectView", "view"),
    ("ModelAdmin", "admin"), ("admin.ModelAdmin", "admin"), ("TabularInline", "admin"),
    ("StackedInline", "admin"), ("BaseCommand", "command"),
    ("MiddlewareMixin", "middleware"),
]


def dotted_name(node):
    bits = []
    while isinstance(node, ast.Attribute):
        bits.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        bits.append(node.id)
    elif isinstance(node, ast.Call):
        inner = dotted_name(node.func)
        return inner
    elif isinstance(node, ast.Subscript):
        return dotted_name(node.value)
    return ".".join(reversed(bits))


def decorator_names(node):
    out = []
    for d in getattr(node, "decorator_list", []):
        if isinstance(d, ast.Call):
            out.append(dotted_name(d.func))
        else:
            out.append(dotted_name(d) or getattr(d, "id", ""))
    return [d for d in out if d]


def signature(node):
    try:
        a = node.args
        parts = []
        posonly = list(getattr(a, "posonlyargs", []))
        for arg in posonly + list(a.args):
            parts.append(arg.arg)
        if a.vararg:
            parts.append("*" + a.vararg.arg)
        for arg in a.kwonlyargs:
            parts.append(arg.arg)
        if a.kwarg:
            parts.append("**" + a.kwarg.arg)
        return "(" + ", ".join(parts) + ")"
    except Exception:
        return "()"


class ImportTable:
    """Mapuje lokalni jmeno -> plne kvalifikovany modul/objekt v ramci souboru."""

    def __init__(self, tree, mod):
        self.map = {}
        self.mod = mod
        pkg = mod.rsplit(".", 1)[0] if "." in mod else ""
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.map[a.asname or a.name.split(".")[0]] = a.name
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:  # relativni import
                    up = pkg.split(".")
                    up = up[:len(up) - (node.level - 1)] if node.level > 1 else up
                    base = ".".join([x for x in up if x] + ([base] if base else []))
                for a in node.names:
                    self.map[a.asname or a.name] = (base + "." + a.name) if base else a.name

    def resolve(self, name):
        if not name:
            return ""
        head, _, rest = name.partition(".")
        target = self.map.get(head)
        if target:
            return target + ("." + rest if rest else "")
        return ""


class FileWalker:
    """Projde jeden soubor a vyrobi uzly + hrany."""

    def __init__(self, rel, abs_path, app):
        self.rel = str(rel).replace("\\", "/")
        self.abs = abs_path
        self.app = app
        self.app_id = "app:" + app
        self.mod = module_name(rel)
        self.nodes = []
        self.edges = []
        self.instances = {}   # `mod.promenna` -> trida, jejiz je instanci
        self.tree = parse(abs_path)
        self.imports = ImportTable(self.tree, self.mod) if self.tree else None
        self.src_lines = 0
        try:
            self.src_lines = len(abs_path.read_text(encoding="utf-8",
                                                    errors="replace").splitlines())
        except OSError:
            pass

    # ------------------------------------------------------------------ pomocne
    def add_node(self, **kw):
        kw.setdefault("app", self.app)
        kw.setdefault("file", self.rel)
        kw.setdefault("flags", [])
        self.nodes.append(kw)
        return kw

    def add_edge(self, src, dst, kind, confidence=1.0, line=None, candidates=None):
        e = {"source": src, "target": dst, "type": kind,
             "confidence": confidence, "line": line, "file": self.rel}
        if candidates:
            # Poradi = priorita. build_graph vezme prvni, ktery v grafu existuje.
            e["candidates"] = candidates
        self.edges.append(e)

    def end_line(self, node):
        return getattr(node, "end_lineno", None) or node.lineno

    # ------------------------------------------------------------------ hlavni
    def run(self):
        if self.tree is None:
            self.add_node(id=self.mod, name=self.rel.rsplit("/", 1)[-1],
                          qualname=self.mod, type="module", parent_id=self.app_id,
                          line=1, end_line=self.src_lines, loc=self.src_lines,
                          signature="", docstring="", decorators=[],
                          flags=["parse_error"])
            return self.nodes, self.edges

        mod_doc = ast.get_docstring(self.tree) or ""
        self.add_node(id=self.mod, name=self.rel.rsplit("/", 1)[-1], qualname=self.mod,
                      type="module", parent_id=self.app_id, line=1,
                      end_line=self.src_lines, loc=self.src_lines, signature="",
                      docstring=mod_doc, decorators=[])
        self.add_edge(self.app_id, self.mod, "contains")

        for node in self.tree.body:
            self.visit(node, parent=self.mod, class_ctx=None)
        self.record_dotted_strings(self.tree)

        # importy jako hrany modul -> modul
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    self.add_edge(self.mod, a.name, "imports", 1.0, n.lineno)
            elif isinstance(n, ast.ImportFrom) and n.module:
                self.add_edge(self.mod, n.module, "imports", 1.0, n.lineno)
        return self.nodes, self.edges

    def visit(self, node, parent, class_ctx):
        if isinstance(node, ast.ClassDef):
            self.visit_class(node, parent)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.visit_func(node, parent, class_ctx)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            self.visit_assign(node, parent)
        elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
            # kod schovany v `if TYPE_CHECKING:` / `try:` na urovni modulu
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.ClassDef, ast.FunctionDef,
                                      ast.AsyncFunctionDef)):
                    self.visit(child, parent, class_ctx)

    def classify_class(self, node, decorators):
        bases = [dotted_name(b) for b in node.bases]
        for pat, typ in DJANGO_BASE_TYPE:
            for b in bases:
                if b == pat or b.endswith("." + pat) or b.split(".")[-1] == pat.split(".")[-1]:
                    return typ, bases
        if "register_snippet" in decorators:
            return "model", bases
        if node.name.endswith("Middleware"):
            return "middleware", bases
        if node.name == "Command":
            return "command", bases
        return "class", bases

    def visit_class(self, node, parent):
        qual = parent + "." + node.name
        decs = decorator_names(node)
        typ, bases = self.classify_class(node, decs)
        self.add_node(id=qual, name=node.name, qualname=qual, type=typ,
                      parent_id=parent, line=node.lineno,
                      end_line=self.end_line(node),
                      loc=self.end_line(node) - node.lineno + 1,
                      signature="(" + ", ".join(bases) + ")",
                      docstring=ast.get_docstring(node) or "",
                      decorators=decs, bases=bases)
        self.add_edge(parent, qual, "contains")
        for b in bases:
            resolved = self.imports.resolve(b) or b
            self.add_edge(qual, resolved, "inherits", 1.0, node.lineno)
        for child in node.body:
            self.visit(child, parent=qual, class_ctx=node.name)

    def func_type(self, node, decorators, class_ctx, parent):
        if "property" in decorators or "cached_property" in decorators:
            return "property"
        if "staticmethod" in decorators:
            return "staticmethod"
        if "classmethod" in decorators:
            return "classmethod"
        if any(d.endswith("receiver") for d in decorators):
            return "signal"
        if any(d.endswith("shared_task") or d.endswith("task") for d in decorators):
            return "task"
        if "." in parent and class_ctx:
            return "method"
        return "function"

    def visit_func(self, node, parent, class_ctx, nested=False):
        qual = parent + "." + node.name
        decs = decorator_names(node)
        typ = "nested_function" if nested else self.func_type(node, decs, class_ctx, parent)
        for d in node.decorator_list:
            self.record_refs(d, parent, node.lineno)
        self.add_node(id=qual, name=node.name, qualname=qual, type=typ,
                      parent_id=parent, line=node.lineno,
                      end_line=self.end_line(node),
                      loc=self.end_line(node) - node.lineno + 1,
                      signature=signature(node),
                      docstring=ast.get_docstring(node) or "",
                      decorators=decs,
                      is_async=isinstance(node, ast.AsyncFunctionDef))
        self.add_edge(parent, qual, "contains")

        # telo: volani + vnorene definice (bez sestupu do vnorenych funkci dvakrat)
        for child in node.body:
            self.walk_body(child, qual, class_ctx)

    def walk_body(self, node, owner, class_ctx):
        """Prochazi telo funkce: vnorene defs -> uzly, volani -> hrany."""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.visit_func(node, owner, class_ctx, nested=True)
            return
        if isinstance(node, ast.ClassDef):
            self.visit_class(node, owner)
            return
        for sub in ast.walk(node):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(sub, ast.Call):
                self.record_call(sub, owner)
            # dispatch tabulka UVNITR funkce: `checks = {"email": _check_email}`
            # a pak `checks[k](v)`. Bez toho vychazi `_check_email` jako mrtvy.
            if isinstance(sub, (ast.Dict, ast.List, ast.Tuple, ast.Set)):
                self.record_refs(sub, owner, getattr(sub, "lineno", None))
            if isinstance(sub, ast.Lambda):
                pass  # lambdy s vlastnim jmenem resi visit_assign
        # vnorene defs hloubeji nez prvni uroven
        for sub in ast.iter_child_nodes(node):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.visit_func(sub, owner, class_ctx, nested=True)
            elif isinstance(sub, ast.ClassDef):
                self.visit_class(sub, owner)
            elif not isinstance(sub, (ast.expr,)):
                self.walk_body(sub, owner, class_ctx)

    def record_call(self, call, owner):
        """Zaznamena volani. Cil se casto neda urcit jednoznacne staticky, proto
        se nabidne serazeny seznam kandidatu a build_graph vezme prvni existujici."""
        name = dotted_name(call.func)
        if not name:
            return
        cands = []
        conf = 0.4

        if name.startswith("self.") or name.startswith("cls."):
            # metoda vlastni tridy (nebo zdedena - to uz resolver nepozna)
            owner_class = owner.rsplit(".", 1)[0]
            rest = name.split(".", 1)[1]
            cands.append(owner_class + "." + rest)
            # vnorena funkce: hledej i o uroven vys
            up = owner_class.rsplit(".", 1)[0]
            if up:
                cands.append(up + "." + rest)
            conf = 0.85
        else:
            resolved = self.imports.resolve(name)
            if resolved:
                cands.append(resolved)
                conf = 0.9
            # vnorena funkce volana ze sveho rodice: `_form(400)` uvnitr `view()`
            cands.append(owner + "." + name)
            # volani v ramci modulu: foo() / Trida.metoda()
            cands.append(self.mod + "." + name)
            # volani sourozence uvnitr stejne tridy/funkce
            parent = owner.rsplit(".", 1)[0]
            if parent and parent != self.mod:
                cands.append(parent + "." + name)
            cands.append(name)

        target = cands[0]
        self.add_edge(owner, target, "calls", conf, call.lineno, candidates=cands)

    def record_dotted_strings(self, tree):
        """Wiring pres retezec: settings LOGGING, AUTHENTICATION_BACKENDS,
        `async_task("modul.funkce")`. Neexistujici cile resolver zahodi."""
        for sub in ast.walk(tree):
            if not isinstance(sub, ast.Constant) or not isinstance(sub.value, str):
                continue
            v = sub.value
            if v.count(".") < 2 or len(v) > 200 or " " in v or "/" in v:
                continue
            if not all(part.isidentifier() for part in v.split(".")):
                continue
            self.add_edge(self.mod, v, "ref", 0.6, getattr(sub, "lineno", None))

    def record_refs(self, value, parent, line):
        """Kazde jmeno v hodnote prirazeni, ktere ukazuje na znamy objekt."""
        for sub in ast.walk(value):
            if isinstance(sub, (ast.Name, ast.Attribute)):
                name = dotted_name(sub)
                if not name or name in ("self", "cls"):
                    continue
                resolved = self.imports.resolve(name)
                cands = [c for c in (resolved, self.mod + "." + name, name) if c]
                self.add_edge(parent, cands[0], "ref", 0.7, line, candidates=cands)

    def visit_assign(self, node, parent):
        """Lambdy prirazene do jmena + REFERENCE na tridy/funkce v hodnote.

        Registry vzory (`AGENT_REGISTRY = {"x": XAgent}`, `form_class = MyForm`,
        `urlpatterns = [...]`) vazou kod bez jedineho volani. Bez techto hran
        vychazi cely balicek jako mrtvy - viz `ai/agents/__init__.py`.
        """
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = node.value
        if value is not None:
            self.record_refs(value, parent, node.lineno)
        for t in targets:
            if not isinstance(t, ast.Name):
                continue
            # `prompt_manager = PromptManager()` na urovni modulu: zapamatuj si,
            # jake tridy je ta promenna instanci. Volani `prompt_manager.get(...)`
            # z jineho souboru se pak da namirit na `PromptManager.get`.
            # Plati i pro atributy tridy: `objects = CompanyManager()` na modelu.
            # Diky tomu se `Company.objects.for_user(u)` dopoji na
            # `CompanyManager.for_user` - nejcastejsi Django neprimost vubec.
            if isinstance(value, ast.Call):
                cls = dotted_name(value.func)
                if cls and cls.rsplit(".", 1)[-1][:1].isupper():
                    self.instances[parent + "." + t.id] = \
                        self.imports.resolve(cls) or (self.mod + "." + cls)
            if isinstance(value, ast.Lambda):
                qual = parent + "." + t.id
                self.add_node(id=qual, name=t.id, qualname=qual, type="lambda",
                              parent_id=parent, line=node.lineno,
                              end_line=self.end_line(node),
                              loc=self.end_line(node) - node.lineno + 1,
                              signature=signature(value), docstring="",
                              decorators=[])
                self.add_edge(parent, qual, "contains")


def build(cfg=None):
    cfg = cfg or load_config()
    app_path = Path(cfg["targets"]["app_path"])
    app_names = {a["name"] for a in cfg.get("apps", [])}

    all_nodes, all_edges = [], []
    # app uzly
    for a in cfg.get("apps", []):
        all_nodes.append({
            "id": "app:" + a["name"], "name": a["name"], "qualname": a["name"],
            "type": "app",
            "parent_id": None, "app": a["name"], "file": a["path"], "line": 1,
            "end_line": 1, "loc": a.get("loc", 0), "signature": "", "docstring": "",
            "decorators": [], "flags": ["not_installed"] if a.get("not_installed") else [],
        })

    per_file = {}
    instances = {}
    for rel in sorted(iter_py_files(app_path)):
        top = rel.parts[0] if len(rel.parts) > 1 else "_shared"
        app = top if top in app_names else "_shared"
        w = FileWalker(rel, app_path / rel, app)
        n, e = w.run()
        per_file[str(rel).replace("\\", "/")] = [x["id"] for x in n]
        all_nodes += n
        all_edges += e
        instances.update(w.instances)

    # Druhy pruchod: volani pres modulovy singleton. `from x import mgr` +
    # `mgr.get()` staticky nikam nevede - tady se dopoji na tridu instance.
    node_ids = {x["id"] for x in all_nodes}
    added = 0
    for e in all_edges:
        if e["type"] != "calls" or not e.get("candidates"):
            continue
        extra = []
        for cand in e["candidates"]:
            head, _, rest = cand.rpartition(".")
            cls = instances.get(head)
            if cls and (cls + "." + rest) in node_ids:
                extra.append(cls + "." + rest)
        if extra:
            e["candidates"] = extra + e["candidates"]
            added += 1
    if added:
        print("[ast] volani pres instanci rozliseno: %d hran" % added)

    return all_nodes, all_edges, per_file


def main():
    cfg = load_config()
    nodes, edges, per_file = build(cfg)
    out = HERE / "data" / "raw"
    out.mkdir(parents=True, exist_ok=True)
    (out / "ast_nodes.json").write_text(
        json.dumps({"nodes": nodes, "edges": edges, "per_file": per_file},
                   ensure_ascii=False), encoding="utf-8")
    kinds = {}
    for n in nodes:
        kinds[n["type"]] = kinds.get(n["type"], 0) + 1
    print("[ast] uzlu=%d hran=%d souboru=%d" % (len(nodes), len(edges), len(per_file)))
    for k, v in sorted(kinds.items(), key=lambda x: -x[1]):
        print("   %-18s %6d" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
