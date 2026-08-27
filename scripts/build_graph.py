"""
Faze 3 - jednotny networkx graf ze vsech zdroju -> data/graph.json.

Zdroje: data/raw/ast_nodes.json (uzly, zaruka 100% pokryti), django_edges.json,
radon_cc.json, radon_raw.json, vulture.txt, pyan3_*.dot.
Pocita flagy slepych mist, dosazitelnost z entry pointu a komunity (Louvain).
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

import networkx as nx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config  # noqa: E402

RAW = HERE / "data" / "raw"
DATA = HERE / "data"

# Hrany, po kterych se siri "impuls" z entry pointu.
FLOW_EDGES = {"calls", "route", "signal", "task", "middleware", "admin",
              "inherits", "ref"}


# --------------------------------------------------------------------------- resolver
class Resolver:
    """Mapuje textovy cil hrany na id uzlu v grafu."""

    def __init__(self, nodes):
        self.by_id = {n["id"]: n for n in nodes}
        self.by_suffix = defaultdict(list)
        for n in nodes:
            if n["type"] == "app":
                continue
            parts = n["id"].split(".")
            # posledni 2 a 3 komponenty jako klic (Trida.metoda, modul.Trida.metoda)
            for k in (2, 3):
                if len(parts) >= k:
                    self.by_suffix[".".join(parts[-k:])].append(n["id"])
        # Posledni zachrana: nazev metody, ktery je v celem projektu unikatni.
        # `obj.recompute_program_tier()` staticky nikam nevede (typ `obj` neznamy),
        # ale kdyz `recompute_program_tier` existuje v projektu prave jednou,
        # je to skoro jiste ona. Bezna jmena (`get`, `save`, `run`) unikatni
        # nejsou, takze se timto nespoji - presne jak chceme.
        by_name = defaultdict(list)
        for n in nodes:
            if n["type"] in ("method", "function", "property", "classmethod",
                             "staticmethod", "task", "signal"):
                by_name[n["name"]].append(n["id"])
        self.unique_name = {k: v[0] for k, v in by_name.items()
                            if len(v) == 1 and len(k) > 6 and not k.startswith("__")}
        self.cache = {}
        self.unresolved = defaultdict(int)
        self.by_unique_name = 0

    def resolve_any(self, edge):
        """Zkusi kandidaty v poradi priority, jinak spadne na `target`."""
        for cand in edge.get("candidates") or []:
            got = self.resolve(cand)
            if got:
                return got
        return self.resolve(edge["target"])

    def resolve(self, target):
        if target in self.cache:
            return self.cache[target]
        out = None
        if target in self.by_id:
            out = target
        else:
            # cil je modul bez pripony (import na balicek) nebo tridy ve stejnem modulu
            parts = target.split(".")
            for k in (3, 2):
                if len(parts) >= k:
                    cands = self.by_suffix.get(".".join(parts[-k:]))
                    if cands and len(cands) == 1:
                        out = cands[0]
                        break
                    if cands:
                        # vic kandidatu - vezmi ten s nejdelsim spolecnym prefixem
                        best = max(cands, key=lambda c: _common_prefix(c, target))
                        if _common_prefix(best, target) > 0:
                            out = best
                            break
        if out is None and "." in target:
            last = target.rsplit(".", 1)[1]
            got = self.unique_name.get(last)
            if got:
                out = got
                self.by_unique_name += 1
        if out is None:
            self.unresolved[target] += 1
        self.cache[target] = out
        return out


def _common_prefix(a, b):
    pa, pb = a.split("."), b.split(".")
    n = 0
    for x, y in zip(pa, pb):
        if x != y:
            break
        n += 1
    return n


# --------------------------------------------------------------------------- metriky
def load_radon_cc(mirror_root):
    """soubor -> {(name, line): complexity}"""
    p = RAW / "radon_cc.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return {}
    out = {}
    for fpath, items in data.items():
        rel = _rel_to_mirror(fpath, mirror_root)
        if not isinstance(items, list):
            continue
        for it in items:
            key = (rel, it.get("lineno"))
            out[key] = it.get("complexity", 0)
            for m in it.get("methods", []) or []:
                out[(rel, m.get("lineno"))] = m.get("complexity", 0)
            for m in it.get("closures", []) or []:
                out[(rel, m.get("lineno"))] = m.get("complexity", 0)
    return out


def load_radon_raw(mirror_root):
    p = RAW / "radon_raw.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return {}
    return {_rel_to_mirror(f, mirror_root): v for f, v in data.items()
            if isinstance(v, dict)}


def _rel_to_mirror(fpath, mirror_root):
    """Normalizuje cestu z nastroje na cestu relativni k aplikaci.
    Nastroje ji tisknou ruzne: radon absolutne, vulture relativne k cwd."""
    s = str(fpath).replace("\\", "/")
    root = str(mirror_root).replace("\\", "/")
    if s.startswith(root):
        s = s[len(root):]
    marker = "data/src_mirror/"
    if marker in s:
        s = s.split(marker, 1)[1]
    return s.lstrip("/")


def load_vulture(mirror_root):
    """[(file, line, kind, name, confidence)]"""
    p = RAW / "vulture.txt"
    if not p.exists():
        return []
    out = []
    pat = re.compile(r"^(.*?):(\d+): unused (\w+) '([^']+)' \((\d+)% confidence\)")
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pat.match(line.strip())
        if m:
            out.append((_rel_to_mirror(m.group(1), mirror_root), int(m.group(2)),
                        m.group(3), m.group(4), int(m.group(5))))
    return out


def load_pyan_edges():
    """Naparsuje pyan3 .dot na hrany. pyan3 pojmenovava uzly `app__modul__Trida`,
    tedy `__` misto tecky. Dunder metody (`__init__`) tim padaji pod stul -
    ty uz v grafu jsou z AST, takze o nic neprijdeme."""
    edges = []
    edge_re = re.compile(r'^\s*"([^"]+)"\s*->\s*"([^"]+)"')
    for dot in sorted(RAW.glob("pyan3*.dot")):
        try:
            text = dot.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            m = edge_re.match(line)
            if not m:
                continue
            a, b = m.group(1), m.group(2)
            if "____" in a or "____" in b:
                continue
            edges.append((a.replace("__", "."), b.replace("__", ".")))
    return edges


# --------------------------------------------------------------------------- hlavni
def main():
    cfg = load_config()
    mirror_root = DATA / "src_mirror"
    T0 = time.time()

    ast_data = json.loads((RAW / "ast_nodes.json").read_text(encoding="utf-8"))
    nodes = ast_data["nodes"]
    edges = list(ast_data["edges"])
    per_file = ast_data["per_file"]

    dj = json.loads((RAW / "django_edges.json").read_text(encoding="utf-8"))
    edges += dj["edges"]
    entry_raw = dj["entry_points"]

    print("[t] resolver %.1fs" % (time.time()-T0), flush=True)
    resolver = Resolver(nodes)

    # ---------------------------------------------------------------- hrany
    clean_edges = []
    external = defaultdict(int)
    seen = set()
    for e in edges:
        src = resolver.resolve(e["source"])
        dst = resolver.resolve_any(e)
        if src is None:
            continue
        if dst is None:
            external[e["target"]] += 1
            continue
        if src == dst:
            continue
        key = (src, dst, e["type"])
        if key in seen:
            continue
        seen.add(key)
        clean_edges.append({"source": src, "target": dst, "type": e["type"],
                            "confidence": e.get("confidence", 0.5),
                            "line": e.get("line"), "detail": e.get("detail", "")})

    print("[t] hrany %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- entry pointy
    entries = []
    eseen = set()
    for ep in entry_raw:
        rid = resolver.resolve(ep["id"])
        if rid and rid not in eseen:
            eseen.add(rid)
            entries.append({"id": rid, "kind": ep["kind"], "detail": ep["detail"],
                            "file": ep.get("file", ""), "line": ep.get("line", 0)})
    # Nejasne = zahrn (pravidlo z promptu: vic vstupnich bodu nevadi, chybejici ano).
    for n in nodes:
        if n["type"] in ("command", "signal", "task", "middleware") and \
                n["id"] not in eseen:
            eseen.add(n["id"])
            entries.append({"id": n["id"], "kind": n["type"], "detail": "z typu uzlu",
                            "file": n["file"], "line": n["line"]})

    # Django si nektere moduly nacita SAM pri startu (autodiscovery). Nikdo je
    # "nevola", presto bezi - bez nich by 400 modulu vyslo jako mrtvy kod.
    AUTOLOAD = {"models.py", "admin.py", "apps.py", "signals.py", "urls.py",
                "api.py", "tasks.py", "middleware.py", "forms.py", "views.py",
                "schemas.py", "wagtail_hooks.py", "__init__.py", "settings.py",
                "wsgi.py", "asgi.py", "manage.py"}
    for n in nodes:
        if n["type"] != "module" or n["id"] in eseen:
            continue
        fname = n["file"].rsplit("/", 1)[-1]
        parts = n["file"].split("/")
        auto = (fname in AUTOLOAD or "templatetags" in parts
                or "commands" in parts or "migrations" in parts
                or fname.startswith("models") or fname.startswith("admin"))
        if auto:
            eseen.add(n["id"])
            entries.append({"id": n["id"], "kind": "django_autoload",
                            "detail": "Django nacita pri startu", "file": n["file"],
                            "line": 1})

    _by_id_early = {n["id"]: n for n in nodes}
    # Admin tridy a Wagtail snippety registruje admin site - vstupuje se do nich
    # pres /admin, ne volanim z kodu.
    for e in clean_edges:
        if e["type"] == "admin":
            for side in (e["source"], e["target"]):
                node = _by_id_early.get(side)
                if node and node["type"] in ("admin", "class") and side not in eseen:
                    eseen.add(side)
                    entries.append({"id": side, "kind": "admin",
                                    "detail": "registrovano v adminu",
                                    "file": node["file"], "line": node["line"]})

    print("[t] entry %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- networkx
    G = nx.MultiDiGraph()
    for n in nodes:
        G.add_node(n["id"])
    for e in clean_edges:
        G.add_edge(e["source"], e["target"], type=e["type"],
                   confidence=e["confidence"])

    by_id = {n["id"]: n for n in nodes}
    children = defaultdict(list)
    for n in nodes:
        if n.get("parent_id"):
            children[n["parent_id"]].append(n["id"])

    print("[t] networkx %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- dosazitelnost
    flow = defaultdict(list)
    for e in clean_edges:
        if e["type"] in FLOW_EDGES:
            flow[e["source"]].append(e["target"])

    def bfs(start):
        """Dosazitelne z jednoho entry pointu."""
        seen_l, q = {start: 0}, deque([start])
        while q:
            cur = q.popleft()
            d = seen_l[cur]
            for t in _successors(cur, flow, by_id, children):
                if t not in seen_l:
                    seen_l[t] = d + 1
                    q.append(t)
        return seen_l

    # 1) Je uzel dosazitelny z NECEHO? Jeden pruchod z virtualniho super-zdroje.
    #    (Per-entry BFS x 1000 entry pointu by trvalo minuty a odpoved je stejna.)
    all_reached = {}
    queue = deque()
    for ep in entries:
        if ep["id"] not in all_reached:
            all_reached[ep["id"]] = 0
            queue.append(ep["id"])
    while queue:
        cur = queue.popleft()
        d = all_reached[cur]
        for t in _successors(cur, flow, by_id, children):
            if t not in all_reached:
                all_reached[t] = d + 1
                queue.append(t)

    # 2) Ktere konkretni entry pointy uzel zasahnou - jen pro kuratorovanou sadu,
    #    kterou nabizi prepinac v UI. Presnou mnozinu pro libovolny entry point
    #    si HTML dopocita samo z hran.
    primary = _pick_primary_entries(entries, by_id)
    reach_from = defaultdict(set)
    min_depth = dict(all_reached)
    for ep in primary:
        for nid, d in bfs(ep["id"]).items():
            reach_from[nid].add(ep["id"])

    # 3) Propagace nahoru pres `contains`: modul/trida je dosazitelna, kdyz je
    #    dosazitelne cokoliv v ni. Bez toho vyjde kazdy soubor jako mrtvy kod,
    #    protoze modul samotny nikdo "nevola".
    for nid in sorted(by_id, key=lambda x: -x.count(".")):
        parent = by_id[nid].get("parent_id")
        d = min_depth.get(nid)
        rf = reach_from.get(nid)
        while parent and parent in by_id:
            if rf:
                reach_from[parent] |= rf
            if d is not None and (parent not in min_depth or d < min_depth[parent]):
                min_depth[parent] = d
            if nid in all_reached and parent not in all_reached:
                all_reached[parent] = all_reached[nid]
            parent = by_id[parent].get("parent_id")

    reach_from = {k: sorted(v) for k, v in reach_from.items()}
    primary_ids = [e["id"] for e in primary]

    print("[t] dosazitelnost %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- komunity
    UG = nx.Graph()
    UG.add_nodes_from(G.nodes())
    for e in clean_edges:
        if e["type"] in ("contains",):
            continue
        UG.add_edge(e["source"], e["target"])
    try:
        comms = nx.community.louvain_communities(UG, seed=42)
    except Exception:
        comms = [set(UG.nodes())]
    community_of = {}
    for i, c in enumerate(comms):
        for nid in c:
            community_of[nid] = i
    community_size = defaultdict(int)
    for nid, c in community_of.items():
        community_size[c] += 1
    comm_external_edges = defaultdict(int)
    for e in clean_edges:
        a, b = community_of.get(e["source"]), community_of.get(e["target"])
        if a is not None and b is not None and a != b:
            comm_external_edges[a] += 1
            comm_external_edges[b] += 1

    print("[t] komunity %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- metriky
    cc = load_radon_cc(mirror_root)
    raw_metrics = load_radon_raw(mirror_root)
    vult = load_vulture(mirror_root)
    vult_hits = {(f, ln) for f, ln, _k, _n, conf in vult if conf >= 60}
    vult_names = defaultdict(list)
    for f, ln, k, nm, conf in vult:
        vult_names[f].append((ln, k, nm, conf))

    pyan_pairs = load_pyan_edges()
    pyan_added = 0
    for a, b in pyan_pairs:
        ra, rb = resolver.resolve(a), resolver.resolve(b)
        if ra and rb and ra != rb and (ra, rb, "calls") not in seen:
            seen.add((ra, rb, "calls"))
            clean_edges.append({"source": ra, "target": rb, "type": "calls",
                                "confidence": 0.5, "line": None, "detail": "pyan3"})
            pyan_added += 1
            flow[ra].append(rb)

    indeg = defaultdict(int)
    outdeg = defaultdict(int)
    low_conf = defaultdict(lambda: [0, 0])
    for e in clean_edges:
        if e["type"] == "contains":
            continue
        outdeg[e["source"]] += 1
        indeg[e["target"]] += 1
        low_conf[e["source"]][1] += 1
        if e.get("confidence", 1.0) < 0.5:
            low_conf[e["source"]][0] += 1

    # cross-app tangle
    app_links = defaultdict(set)
    for e in clean_edges:
        if e["type"] == "contains":
            continue
        sa = by_id.get(e["source"], {}).get("app")
        ta = by_id.get(e["target"], {}).get("app")
        if sa and ta and sa != ta:
            src_mod = _module_of(by_id, e["source"])
            if src_mod:
                app_links[src_mod].add(ta)

    # modely pouzite ve view/serializeru
    model_used = set()
    for e in clean_edges:
        if e["type"] in ("fk", "admin", "route"):
            model_used.add(e["target"])
        if e["type"] == "calls":
            model_used.add(e["target"])
    routed = {e["target"] for e in clean_edges if e["type"] == "route"}

    degs = sorted([indeg[n["id"]] + outdeg[n["id"]] for n in nodes], reverse=True)
    god_threshold = degs[max(0, int(len(degs) * 0.02) - 1)] if degs else 999

    entry_ids = {e["id"] for e in entries}

    print("[t] metriky %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- flagy
    for n in nodes:
        nid = n["id"]
        flags = list(n.get("flags", []))
        rel = n["file"]

        n["complexity"] = cc.get((rel, n.get("line")), 0)
        n["community"] = community_of.get(nid, -1)
        n["in_degree"] = indeg[nid]
        n["out_degree"] = outdeg[nid]
        rf = reach_from.get(nid, [])
        n["reachable_count"] = len(rf)
        n["reachable_from"] = rf[:12]
        n["depth_from_entry"] = min_depth.get(nid)
        n["reached"] = nid in all_reached
        n["is_entry_point"] = nid in entry_ids

        if n["type"] not in ("app",):
            if nid not in all_reached:
                flags.append("unreachable")
            if indeg[nid] == 0 and outdeg[nid] == 0 and nid not in entry_ids:
                flags.append("orphan")
        if (rel, n.get("line")) in vult_hits:
            flags.append("dead_vulture")
        if indeg[nid] + outdeg[nid] >= god_threshold and n["type"] != "app":
            flags.append("god_node")
        if not n.get("docstring") and n["type"] not in ("app",):
            flags.append("undocumented")
        if n["complexity"] >= 15:
            flags.append("high_complexity")
        c = n["community"]
        if c >= 0 and community_size.get(c, 0) >= 3 and                 comm_external_edges.get(c, 0) <= 2:
            flags.append("isolated_community")
        lc = low_conf.get(nid)
        if lc and lc[1] >= 4 and lc[0] / lc[1] > 0.5:
            flags.append("low_confidence_edges")
        if n["type"] == "module" and len(app_links.get(nid, ())) >= 4:
            flags.append("cross_app_tangle")
        if n["type"] == "model":
            has_fk = any(e["type"] == "fk" and (e["source"] == nid or
                                                e["target"] == nid)
                         for e in clean_edges)
            if not has_fk and nid not in model_used:
                flags.append("orphan_model")
        if n["type"] in ("view", "viewset") and nid not in routed:
            flags.append("unrouted_view")

        n["flags"] = sorted(set(flags))
        rm = raw_metrics.get(rel)
        if rm and n["type"] == "module":
            n["raw"] = {"sloc": rm.get("sloc"), "comments": rm.get("comments"),
                        "blank": rm.get("blank")}

    print("[t] flagy %.1fs" % (time.time()-T0), flush=True)
    # ---------------------------------------------------------------- vystup
    out = {
        "meta": {
            "app_path": cfg["targets"]["app_path"],
            "settings_module": cfg["targets"]["settings_module"],
            "nodes": len(nodes), "edges": len(clean_edges),
            "entry_points": len(entries), "communities": len(comms),
            "god_threshold": god_threshold,
            "pyan_edges_added": pyan_added,
            "unresolved_targets": len(resolver.unresolved),
            "resolved_by_unique_name": resolver.by_unique_name,
            "reached_nodes": len(all_reached),
            "primary_entries": len(primary_ids),
            "external_targets_top": sorted(external.items(), key=lambda x: -x[1])[:40],
        },
        "nodes": nodes,
        "edges": clean_edges,
        "entry_points": entries,
        "primary_entries": primary_ids,
        "per_file": per_file,
    }
    (DATA / "graph.json").write_text(json.dumps(out, ensure_ascii=False),
                                     encoding="utf-8")

    fl = defaultdict(int)
    for n in nodes:
        for f in n["flags"]:
            fl[f] += 1
    print("[graph] uzlu=%d hran=%d entry=%d komunit=%d (pyan3 pridal %d hran)"
          % (len(nodes), len(clean_edges), len(entries), len(comms), pyan_added))
    for k, v in sorted(fl.items(), key=lambda x: -x[1]):
        print("   flag %-22s %5d" % (k, v))
    return 0


# Typy, u kterych plati: dosahnout na tridu = dosahnout na jeji metody.
# Framework je instancuje a vola sam (view.get(), Command.handle(), admin akce).
FRAMEWORK_CALLED = ("class", "view", "viewset", "model", "command", "admin",
                    "middleware", "form", "serializer", "schema")
MODULE_ENTRY_CHILDREN = ("view", "viewset", "command", "middleware", "admin",
                         "signal", "task", "model", "class", "schema", "form",
                         "serializer")


def _successors(cur, flow, by_id, children):
    """Nasledovnici uzlu pri sireni impulsu z entry pointu."""
    out = list(flow.get(cur, ()))
    node = by_id.get(cur)
    if not node:
        return out
    t = node["type"]
    if t in FRAMEWORK_CALLED:
        out += children.get(cur, ())
    elif t == "module":
        out += [c for c in children.get(cur, ())
                if by_id.get(c, {}).get("type") in MODULE_ENTRY_CHILDREN]
    return out


def _pick_primary_entries(entries, by_id, limit=120):
    """Kuratorovana sada entry pointu pro prepinac v UI a pro `reachable_from`.
    Prednost maji "impulsy zvenci": URL koren, prikazy, tasky, signaly."""
    rank = {"root_urlconf": 0, "url_include": 1, "command": 2, "task": 3,
            "signal": 4, "middleware": 5, "api_endpoint": 6, "url_view": 7,
            "admin": 8, "viewset": 8, "context_processor": 9, "django_autoload": 10}
    ordered = sorted(entries, key=lambda e: (rank.get(e["kind"], 11), e["id"]))
    out, seen_k = [], defaultdict(int)
    for e in ordered:
        if e["id"] not in by_id:
            continue
        # z masovych kategorii nech vzorek, aby prepinac nemel 300 polozek
        cap = 40 if e["kind"] in ("api_endpoint", "url_view") else 999
        if seen_k[e["kind"]] >= cap:
            continue
        seen_k[e["kind"]] += 1
        out.append(e)
        if len(out) >= limit:
            break
    return out


def _module_of(by_id, nid):
    cur = by_id.get(nid)
    while cur:
        if cur["type"] == "module":
            return cur["id"]
        cur = by_id.get(cur.get("parent_id"))
    return None


if __name__ == "__main__":
    raise SystemExit(main())
