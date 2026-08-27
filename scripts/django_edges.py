"""
Django-specificke hrany, ktere staticke call-graph nastroje nevidi.
Vsechny maji confidence 1.0 (jsou ctene primo z deklarace, ne odhadovane).

Pokryto:
  urls.py path()/re_path()/include()      -> route
  @receiver / Signal.connect()            -> signal
  FK / OneToOne / M2M                     -> fk
  django-q2 async_task()/schedule()       -> task     (tento projekt)
  @shared_task / .delay() / .apply_async()-> task     (fallback pro Celery)
  django-ninja @router.<verb>()           -> route
  DRF router.register() / serializer Meta -> route/fk (fallback)
  admin.site.register() / @admin.register -> admin
  register_snippet() (Wagtail)            -> admin
  MIDDLEWARE, context_processors          -> middleware
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (HERE, decorator_str, dotted, iter_py_files,  # noqa: E402
                    literal, load_config, module_name, parse)
from ast_nodes import ImportTable, dotted_name, decorator_names  # noqa: E402

FK_FIELDS = ("ForeignKey", "OneToOneField", "ManyToManyField", "ParentalKey",
             "ParentalManyToManyField")
HTTP_VERBS = ("get", "post", "put", "patch", "delete", "api_operation")


class EdgeCollector:
    def __init__(self, app_path, cfg):
        self.app_path = app_path
        self.cfg = cfg
        self.edges = []
        self.entry_points = []
        self.notes = []

    def add(self, src, dst, kind, line, file, detail=""):
        self.edges.append({"source": src, "target": dst, "type": kind,
                           "confidence": 1.0, "line": line, "file": file,
                           "detail": detail})

    # ------------------------------------------------------------------ soubor
    # --------------------------------------------------------------- obecne
    # Dekoratory, ktere v libovolnem Python projektu znamenaji "sem se vstupuje
    # zvenci". Bez nich by u ne-Django projektu byl cely kod `unreachable`.
    CLI_DECORATORS = ("click.command", "click.group", "command", "callback",
                      "cli.command", "app.command", "task", "hookimpl")
    WEB_VERBS = ("get", "post", "put", "patch", "delete", "head", "options",
                 "route", "websocket")

    def _generic_entries(self, tree, mod, f):
        """Entry pointy, ktere nejsou vazane na Django.

        - modul s `if __name__ == "__main__":`  - spustitelny skript
        - `@click.command` / `@app.command` (typer) - CLI prikaz
        - `@app.get(...)` / `@app.route(...)` - Flask, FastAPI, Starlette
        - funkce `main` v modulu prvni urovne
        """
        for node in tree.body:
            if isinstance(node, ast.If) and self._is_main_guard(node.test):
                self.entry_points.append({
                    "id": mod, "kind": "script_main",
                    "detail": 'if __name__ == "__main__"', "file": f,
                    "line": node.lineno})
                # Vlastni vstup neni modul, ale to, co se pod guardem vola
                # (typicky `main()` nebo `raise SystemExit(main())`).
                for call in ast.walk(node):
                    if not isinstance(call, ast.Call):
                        continue
                    tgt = dotted(call.func)
                    if not tgt or "." in tgt:
                        continue
                    self.entry_points.append({
                        "id": mod + "." + tgt, "kind": "script_main",
                        "detail": "volano pod __main__", "file": f,
                        "line": call.lineno})

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            qual = mod + "." + node.name
            for dec in node.decorator_list:
                d = decorator_str(dec)
                if not d:
                    continue
                last = d.split(".")[-1]
                if d in self.CLI_DECORATORS or last in ("command", "group") \
                        and "click" in d or last == "command":
                    self.entry_points.append({
                        "id": qual, "kind": "cli_command", "detail": "@" + d,
                        "file": f, "line": node.lineno})
                    break
                if last in self.WEB_VERBS and isinstance(dec, ast.Call) \
                        and not d.startswith("router."):
                    detail = ""
                    if dec.args:
                        v = literal(dec.args[0])
                        if isinstance(v, str):
                            detail = v
                    self.entry_points.append({
                        "id": qual, "kind": "web_route",
                        "detail": ("@" + d + " " + detail).strip(),
                        "file": f, "line": node.lineno})
                    break

    @staticmethod
    def _is_main_guard(test):
        return (isinstance(test, ast.Compare)
                and isinstance(test.left, ast.Name) and test.left.id == "__name__"
                and any(isinstance(c, ast.Constant) and c.value == "__main__"
                        for c in test.comparators))

    def scan_console_scripts(self, app_path):
        """`[project.scripts]` a `[tool.poetry.scripts]` z pyproject.toml.

        Zapis `balicek.modul:funkce` je pro nastroje jako pip zavazny slib, ze
        se sem vstupuje z prikazove radky.
        """
        p = app_path / "pyproject.toml"
        if not p.exists():
            return
        try:
            import tomllib
        except ModuleNotFoundError:                      # pragma: no cover
            return
        try:
            data = tomllib.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return
        tables = [data.get("project", {}).get("scripts", {}),
                  data.get("tool", {}).get("poetry", {}).get("scripts", {})]
        for tbl in tables:
            if not isinstance(tbl, dict):
                continue
            for name, target in tbl.items():
                if not isinstance(target, str):
                    continue
                ident = target.replace(":", ".").split()[0]
                self.entry_points.append({
                    "id": ident, "kind": "console_script",
                    "detail": name + " = " + target,
                    "file": "pyproject.toml", "line": 0})

    def scan_file(self, rel):
        abs_p = self.app_path / rel
        tree = parse(abs_p)
        if tree is None:
            return
        mod = module_name(rel)
        f = str(rel).replace("\\", "/")
        imp = ImportTable(tree, mod)

        self._urls(tree, mod, f, imp)
        self._classes(tree, mod, f, imp)
        self._functions(tree, mod, f, imp)
        self._calls(tree, mod, f, imp)
        self._generic_entries(tree, mod, f)

    # ------------------------------------------------------------------ urls.py
    def _urls(self, tree, mod, f, imp):
        if "urls" not in Path(f).stem:
            return
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fname = dotted_name(node.func).split(".")[-1]
            if fname not in ("path", "re_path"):
                continue
            route = literal(node.args[0]) if node.args else None
            if len(node.args) < 2:
                continue
            a1 = node.args[1]
            if isinstance(a1, ast.Call) and dotted_name(a1.func).endswith("include"):
                inc = literal(a1.args[0]) if a1.args else None
                if isinstance(inc, str):
                    self.add(mod, inc, "route", node.lineno, f,
                             "include " + repr(route))
                continue
            # view: funkce, nebo Trida.as_view()
            target = ""
            if isinstance(a1, ast.Call) and dotted_name(a1.func).endswith(".as_view"):
                base = dotted_name(a1.func)
                target = base.rsplit(".as_view", 1)[0]
            else:
                target = dotted_name(a1)
            if not target:
                continue
            resolved = imp.resolve(target) or (mod + "." + target)
            self.add(mod, resolved, "route", node.lineno, f, "route " + repr(route))
            self.entry_points.append({"id": resolved, "kind": "url_view",
                                      "detail": str(route), "file": f,
                                      "line": node.lineno})

    # ------------------------------------------------------------------ tridy
    def _classes(self, tree, mod, f, imp):
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            qual = self._qualname(tree, node, mod)
            decs = decorator_names(node)

            # @admin.register(Model) / register_snippet
            for d in node.decorator_list:
                if isinstance(d, ast.Call):
                    dn = dotted_name(d.func)
                    if dn.endswith("register") and d.args:
                        for a in d.args:
                            tgt = dotted_name(a)
                            if tgt:
                                self.add(qual, imp.resolve(tgt) or tgt, "admin",
                                         node.lineno, f, dn)

            for item in ast.walk(node):
                # pole modelu: FK/O2O/M2M
                if isinstance(item, ast.Assign) and isinstance(item.value, ast.Call):
                    field = dotted_name(item.value.func).split(".")[-1]
                    if field in FK_FIELDS and item.value.args:
                        tgt = literal(item.value.args[0])
                        if not isinstance(tgt, str):
                            tgt = dotted_name(item.value.args[0])
                        if tgt:
                            fieldname = item.targets[0].id if isinstance(
                                item.targets[0], ast.Name) else "?"
                            self.add(qual, str(tgt), "fk", item.lineno, f,
                                     field + " " + fieldname)
                # Meta.model = X (serializer / ModelForm / ninja ModelSchema)
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        if isinstance(t, ast.Name) and t.id == "model":
                            tgt = dotted_name(item.value) or literal(item.value)
                            if isinstance(tgt, str) and tgt:
                                self.add(qual, imp.resolve(tgt) or tgt, "fk",
                                         item.lineno, f, "Meta.model")

            # BaseCommand -> entry point
            bases = [dotted_name(b) for b in node.bases]
            if any(b.split(".")[-1] == "BaseCommand" for b in bases):
                self.entry_points.append({"id": qual + ".handle", "kind": "command",
                                          "detail": Path(f).stem, "file": f,
                                          "line": node.lineno})

    def _qualname(self, tree, target, mod):
        """Najde qualname uzlu (respektuje vnoreni)."""
        found = {}

        def walk(node, prefix):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.ClassDef, ast.FunctionDef,
                                      ast.AsyncFunctionDef)):
                    q = prefix + "." + child.name
                    found[id(child)] = q
                    walk(child, q)
                else:
                    walk(child, prefix)

        walk(tree, mod)
        return found.get(id(target), mod + "." + getattr(target, "name", "?"))

    # ------------------------------------------------------------------ funkce
    def _functions(self, tree, mod, f, imp):
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            qual = self._qualname(tree, node, mod)
            for d in node.decorator_list:
                dn = dotted_name(d.func) if isinstance(d, ast.Call) else dotted_name(d)
                if not dn:
                    continue
                head, verb = dn.split(".")[0], dn.split(".")[-1]

                # django-ninja: @router.get("/x")
                if verb in HTTP_VERBS and head in ("router", "api", "public_router",
                                                   "content_router"):
                    route = literal(d.args[0]) if isinstance(d, ast.Call) and d.args \
                        else None
                    self.add(mod, qual, "route", node.lineno, f,
                             verb.upper() + " " + str(route))
                    self.entry_points.append({
                        "id": qual, "kind": "api_endpoint",
                        "detail": verb.upper() + " " + str(route), "file": f,
                        "line": node.lineno})

                # @receiver(post_save, sender=X)
                if verb == "receiver":
                    sig = kw_sender = ""
                    if isinstance(d, ast.Call):
                        if d.args:
                            sig = dotted_name(d.args[0]) or str(literal(d.args[0]))
                        for kw in d.keywords:
                            if kw.arg == "sender":
                                kw_sender = dotted_name(kw.value) or str(
                                    literal(kw.value))
                    self.add(imp.resolve(sig) or sig or "django.signal", qual,
                             "signal", node.lineno, f, "sender=" + kw_sender)
                    if kw_sender:
                        self.add(imp.resolve(kw_sender) or kw_sender, qual, "signal",
                                 node.lineno, f, "sender")
                    self.entry_points.append({"id": qual, "kind": "signal",
                                              "detail": sig, "file": f,
                                              "line": node.lineno})

                # Sablonove filtry a tagy: vola je template engine pri renderu
                # .html, ne kod. Bez tohoto vychazi cely templatetags/ jako mrtvy.
                if head == "register" and verb in ("filter", "simple_tag",
                                                   "inclusion_tag", "tag",
                                                   "simple_block_tag",
                                                   "assignment_tag"):
                    self.add(mod, qual, "route", node.lineno, f,
                             "register." + verb)
                    self.entry_points.append({
                        "id": qual, "kind": "template_tag",
                        "detail": "register." + verb + " (vola sablona)",
                        "file": f, "line": node.lineno})

                # Celery fallback
                if verb in ("shared_task", "task") and head in ("app", "celery",
                                                                "shared_task"):
                    self.entry_points.append({"id": qual, "kind": "task",
                                              "detail": dn, "file": f,
                                              "line": node.lineno})

    # ------------------------------------------------------------------ volani
    def _calls(self, tree, mod, f, imp):
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            dn = dotted_name(node.func)
            fname = dn.split(".")[-1]

            # django-q2: async_task("modul.funkce", ...) / schedule("modul.funkce")
            if fname in ("async_task", "schedule"):
                tgt = literal(node.args[0]) if node.args else None
                if isinstance(tgt, str) and "." in tgt:
                    self.add(mod, tgt, "task", node.lineno, f, fname)
                    self.entry_points.append({"id": tgt, "kind": "task",
                                              "detail": fname, "file": f,
                                              "line": node.lineno})

            # Celery fallback: neco.delay(...) / .apply_async(...)
            if fname in ("delay", "apply_async"):
                tgt = dn.rsplit("." + fname, 1)[0]
                if tgt:
                    self.add(mod, imp.resolve(tgt) or tgt, "task", node.lineno, f,
                             fname)

            # Signal.connect(handler)
            if fname == "connect" and node.args:
                handler = dotted_name(node.args[0])
                sig = dn.rsplit(".connect", 1)[0]
                if handler:
                    self.add(imp.resolve(sig) or sig, imp.resolve(handler) or handler,
                             "signal", node.lineno, f, "connect")
                    self.entry_points.append({
                        "id": imp.resolve(handler) or handler, "kind": "signal",
                        "detail": sig, "file": f, "line": node.lineno})

            # admin.site.register(Model, AdminClass) / register_snippet(Model)
            if fname in ("register", "register_snippet") and node.args:
                targets = [dotted_name(a) for a in node.args]
                targets = [t for t in targets if t]
                if len(targets) >= 2:
                    self.add(imp.resolve(targets[1]) or targets[1],
                             imp.resolve(targets[0]) or targets[0], "admin",
                             node.lineno, f, dn)
                elif targets:
                    self.add(mod, imp.resolve(targets[0]) or targets[0], "admin",
                             node.lineno, f, dn)

            # DRF fallback: router.register("x", ViewSet)
            if fname == "register" and dn.startswith("router") and len(node.args) >= 2:
                vs = dotted_name(node.args[1])
                if vs:
                    self.add(mod, imp.resolve(vs) or vs, "route", node.lineno, f,
                             "router.register")
                    self.entry_points.append({"id": imp.resolve(vs) or vs,
                                              "kind": "viewset", "detail":
                                              "router.register", "file": f,
                                              "line": node.lineno})

    # ------------------------------------------------------------------ settings
    def scan_settings(self, orientation):
        """MIDDLEWARE a context_processors ze settings -> hrany na tridy/funkce."""
        sm = orientation.get("settings_module", "core.settings.base")
        for m in orientation.get("middleware", []):
            self.add(sm, m, "middleware", 0, sm.replace(".", "/") + ".py", "MIDDLEWARE")
            self.entry_points.append({"id": m, "kind": "middleware", "detail":
                                      "MIDDLEWARE", "file": "settings", "line": 0})
        for c in orientation.get("context_processors", []):
            self.add(sm, c, "middleware", 0, sm.replace(".", "/") + ".py",
                     "context_processor")
            self.entry_points.append({"id": c, "kind": "context_processor",
                                      "detail": "TEMPLATES", "file": "settings",
                                      "line": 0})
        # ROOT_URLCONF je koreni impuls
        self.entry_points.append({"id": orientation.get("root_urlconf", "core.urls"),
                                  "kind": "root_urlconf", "detail": "ROOT_URLCONF",
                                  "file": "settings", "line": 0})


def main():
    cfg = load_config()
    app_path = Path(cfg["targets"]["app_path"])
    orientation = json.loads((HERE / "data" / "orientation.json").read_text(
        encoding="utf-8"))

    ec = EdgeCollector(app_path, cfg)
    for rel in sorted(iter_py_files(app_path)):
        ec.scan_file(rel)
    ec.scan_settings(orientation)
    ec.scan_console_scripts(app_path)

    out = HERE / "data" / "raw" / "django_edges.json"
    out.write_text(json.dumps({"edges": ec.edges, "entry_points": ec.entry_points},
                              ensure_ascii=False), encoding="utf-8")

    kinds = {}
    for e in ec.edges:
        kinds[e["type"]] = kinds.get(e["type"], 0) + 1
    ekinds = {}
    for e in ec.entry_points:
        ekinds[e["kind"]] = ekinds.get(e["kind"], 0) + 1
    print("[django_edges] hran=%d entry pointu=%d" % (len(ec.edges),
                                                      len(ec.entry_points)))
    for k, v in sorted(kinds.items(), key=lambda x: -x[1]):
        print("   hrana %-12s %5d" % (k, v))
    for k, v in sorted(ekinds.items(), key=lambda x: -x[1]):
        print("   entry %-16s %5d" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
