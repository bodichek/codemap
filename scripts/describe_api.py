"""
Faze 4 primo pres API - jedno volani na soubor, bez konverzace a bez agenta.

Proc to existuje: minuly beh pres subagenty spotreboval 302,5 M tokenu, z toho
288,7 M bylo opakovane posilani tehoz kontextu. Unikatniho obsahu bylo ~3,4 M.
Zesileni ~89x melo tri priciny (vsechny zmerene v transcriptu):

  1. 36 000 tokenu rezie na KAZDE volani (systemovy prompt Claude Code +
     definice 15 nastroju). 1 953 volani = 70,3 M tokenu jen za podlahu.
  2. Kontext rostl uvnitr sezeni (36 k -> 158 k prumerne), protoze prectený
     soubor jede v kazdem dalsim requestu az do konce davky.
  3. Model musel kod objevovat sam: 516x Read, 418x Bash, 79x Edit, 39x Grep.

Tenhle skript zadnou z tech tri veci nedela. Jeden soubor = jeden request:
system prompt (cachovany) + kontext uzlu z grafu + zdrojak -> JSON s popisky.
Kontext nikdy neroste, protoze zadna konverzace neni.

Kvalitu drzi to, ze modelu davame deterministicky presne to, co minule hledal
grepem: volajici, volane, flagy, slozitost, entry-point kind - vse z grafu.
Navic popisky uz hotovych sousedu (proto topologicke poradi souboru).

Pouziti:
  describe_api.py --estimate                 odhad tokenu a ceny, NIC nevola
  describe_api.py --run [--app X] [--limit N]     primo (souběžně)
  describe_api.py --batch                    posle pres Batch API (-50 %)
  describe_api.py --batch-collect [ID]       stahne vysledky davky
  describe_api.py --pass2                    druhy pruchod na nejiste uzly
  describe_api.py --verify                   dopocita stav v data/batches.json

Spolecne prepinace:
  --model <id>       vychozi claude-opus-5 (minuly beh sel na claude-sonnet-5)
  --effort <lvl>     low|medium|high|xhigh|max
  --concurrency N    soubeznych requestu u --run (vychozi 8)
  --force            prepise i uz popsane uzly

Zapisuje do data/descriptions/<app>/f__<slug>.json - stejny tvar jako davky od
subagentu, takze merge.py, check_coverage.py i build_html.py funguji beze zmeny.
Aplikaci pouze cte; nikdy ji nespousti ani neimportuje.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, load_config  # noqa: E402

# Vystup jde do pipe subagentovi, ne do cp1250 konzole. Bez tohoto by se
# diakritika ve zdrojacich rozsypala na otazniky.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA = HERE / "data"
DESC = DATA / "descriptions"

# Ceny za 1 M tokenu (Anthropic first-party API). Zapis do cache 1,25x input
# pri 5min TTL, cteni 0,1x input.
PRICES = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
}
DEFAULT_MODEL = "claude-opus-5"

# Nad timto poctem tokenu se soubor deli po definicich prvni urovne.
CHUNK_LIMIT_TOKENS = 14_000
# Hruby prevod znaku na tokeny pro odhady bez site.
CHARS_PER_TOKEN = 4


# --------------------------------------------------------------------------- prompt
SYSTEM = """\
Jsi `app-mapper`. Popisujes uzly (moduly, tridy, metody, funkce) v Django \
aplikaci tak, aby se v ni po roce vyznal clovek, ktery ji nepsal.

Dostanes jeden soubor: jeho zdrojovy kod a ke kazdemu uzlu kontext vytazeny ze \
statickeho grafu volani - kdo uzel vola, co vola on, jestli je entry point, \
flagy slepych mist, cyklomatickou slozitost. Tomu kontextu ver: je cteny z AST \
a z deklaraci Djanga, ne odhadovany.

Popisujes VSECHNY uzly, ktere ti prijdou v seznamu, a zadne jine.

## Tvar popisku (cesky)

- `what` - 1 veta, max ~25 slov, vecne: co dela a s cim pracuje.
  Priklad: "Nacita nezaplacene objednavky starsi nez 30 dni a vraci je jako queryset."
  Nikdy nezacinej "Tato funkce...".
- `why` - 1 kratka veta: proc existuje / kdo ji vola / v jakem toku.
  Vychazej z pole `volaji ji` a `dosazitelne z`. Kdyz uzel nema volajiciho a
  neni entry point, napis to explicitne: "Nikdo ji nevola - kandidat na mrtvy kod."
- `notes` - volitelne: vedlejsi efekty (zapis do DB, HTTP volani, cache, e-mail),
  vyjimky, TODO/FIXME v tele, podezrele veci. Kdyz nic, prazdny retezec "".
- `confidence` - "high" | "medium" | "low".
- `flags` - prazdne pole, nebo ["unclear_purpose"] kdyz je confidence "low".
  U "low" MUSIS do `notes` napsat, co konkretne je nejasne.

## Co NENI mrtvy kod, i kdyz graf ukaze nulu volajicich

- `register.filter` / `register.simple_tag` / `register.inclusion_tag` -
  vola je Django template engine ze sablon `.html`;
- `Command.handle` - vola `manage.py`;
- `@router.get/post/...` (django-ninja) - vola HTTP vrstva;
- `@receiver` handlery - vola signal;
- tridy registrovane v adminu (`@admin.register`, `register_snippet`);
- metody, ktere vola framework (`get_queryset`, `save_model`, `clean`,
  `get_context_data`, `form_valid`, `Meta`, ...);
- tridy v `AGENT_REGISTRY` a podobnych mapach - vazou se pres retezcovy klic.

V takovem pripade do `why` napis, kdo je ve skutecnosti vola.

## Sablony

Uzly oznacene [SABLONA] uz popisek maji. Over ho proti kodu. Kdyz sedi, vrat ho
beze zmeny s confidence "template". Kdyz nesedi nebo je chudsi nez realita,
prepis ho a dej confidence "high".

Odpovidas VYHRADNE strukturovanym JSON vystupem podle schematu. Zadny doprovodny
text.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "what": {"type": "string"},
                    "why": {"type": "string"},
                    "notes": {"type": "string"},
                    "confidence": {"type": "string",
                                   "enum": ["high", "medium", "low", "template"]},
                    "flags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "what", "why", "notes", "confidence", "flags"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["nodes"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------- data
def load_app_graphs():
    graphs = {}
    for p in sorted((DATA / "apps").glob("*.graph.json")):
        graphs[p.name.split(".")[0]] = json.loads(p.read_text(encoding="utf-8"))
    return graphs


def load_templates():
    p = DATA / "descriptions_template.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_existing():
    """Vsechny uz hotove popisky napric davkami i API behy."""
    out = {}
    if DESC.exists():
        for f in sorted(DESC.rglob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(d, dict):
                for k, v in d.items():
                    if isinstance(v, dict) and "what" in v:
                        out[k] = v
    return out


def slug(rel_file):
    return re.sub(r"[^A-Za-z0-9]+", "_", rel_file).strip("_")


# --------------------------------------------------------------------------- poradi
def file_order(graphs):
    """Topologicke poradi souboru - nejdriv ty, na kterych ostatni zavisi.

    Diky tomu ma model pri popisu volajiciho uz k dispozici popisky volanych.
    Cykly (a Django jich ma dost) resi kondenzace na komponenty silne souvislosti.
    """
    import networkx as nx

    node_file = {}
    for g in graphs.values():
        for f, nodes in g["nodes_by_file"].items():
            for n in nodes:
                node_file[n["id"]] = f

    G = nx.DiGraph()
    for g in graphs.values():
        G.add_nodes_from(g["nodes_by_file"].keys())
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    for e in graph["edges"]:
        if e["type"] == "contains":
            continue
        a, b = node_file.get(e["source"]), node_file.get(e["target"])
        if a and b and a != b:
            G.add_edge(a, b)

    cond = nx.condensation(G)
    order = []
    for comp in reversed(list(nx.topological_sort(cond))):
        order.extend(sorted(cond.nodes[comp]["members"]))
    seen, out = set(), []
    for f in order:
        if f not in seen:
            seen.add(f); out.append(f)
    for f in G.nodes:                       # jistota, kdyby neco vypadlo
        if f not in seen:
            out.append(f)
    return out


# --------------------------------------------------------------------------- units
def split_source(src, nodes):
    """Rozdeli velky soubor po definicich prvni urovne.

    Vraci [(hlavicka+telo, [uzly])]. Hlavicka (importy, konstanty) jde do kazdeho
    kusu, aby model videl kontext. Deli se az nad CHUNK_LIMIT_TOKENS.
    """
    if len(src) // CHARS_PER_TOKEN <= CHUNK_LIMIT_TOKENS:
        return [(src, nodes)]
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [(src, nodes)]

    lines = src.splitlines(keepends=True)
    tops = [n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if not tops:
        return [(src, nodes)]

    header = "".join(lines[: tops[0].lineno - 1])
    budget = CHUNK_LIMIT_TOKENS * CHARS_PER_TOKEN - len(header)
    chunks, cur, cur_len, cur_span = [], [], 0, []
    for t in tops:
        a, b = t.lineno, (getattr(t, "end_lineno", t.lineno) or t.lineno)
        body = "".join(lines[a - 1:b])
        if cur and cur_len + len(body) > budget:
            chunks.append((cur, cur_span)); cur, cur_len, cur_span = [], 0, []
        cur.append(body); cur_len += len(body); cur_span.append((a, b))
    if cur:
        chunks.append((cur, cur_span))

    out = []
    for bodies, spans in chunks:
        lo = min(s[0] for s in spans); hi = max(s[1] for s in spans)
        # modul sam patri do prvniho kusu, ostatni uzly podle radku
        mine = [n for n in nodes
                if (n["type"] == "module" and out == []) or (lo <= n["line"] <= hi)]
        out.append((header + "".join(bodies), mine))
    placed = {n["id"] for _, ns in out for n in ns}
    leftovers = [n for n in nodes if n["id"] not in placed]
    if leftovers and out:
        out[0] = (out[0][0], out[0][1] + leftovers)
    return out


def build_units(graphs, existing, templates, force=False, only_app=None):
    """Jednotka prace = (app, soubor, cislo kusu, uzly, zdrojak)."""
    cfg = load_config()
    app_root = Path(cfg["targets"]["app_path"])
    order = file_order(graphs)
    by_file = {}
    for app, g in graphs.items():
        for f, nodes in g["nodes_by_file"].items():
            by_file[f] = (app, nodes)

    units = []
    for f in order:
        if f not in by_file:
            continue
        app, nodes = by_file[f]
        if only_app and app != only_app:
            continue
        todo = nodes if force else [n for n in nodes if n["id"] not in existing]
        if not todo:
            continue
        p = app_root / f
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print("[api] soubor nelze precist, preskakuji: %s (%s)" % (f, exc))
            continue
        for i, (chunk_src, chunk_nodes) in enumerate(split_source(src, todo)):
            if chunk_nodes:
                units.append(dict(app=app, file=f, part=i, nodes=chunk_nodes,
                                  src=chunk_src))
    return units


# --------------------------------------------------------------------------- zprava
def node_block(n, g, existing, templates):
    """Kontext jednoho uzlu - presne to, co minule model hledal grepem."""
    out = ["- id: %s" % n["id"],
           "  typ: %s | radky %s-%s | slozitost %s"
           % (n["type"], n["line"], n.get("end_line"), n.get("complexity", 0))]
    if n.get("signature"):
        out.append("  signatura: %s%s" % (n["name"], n["signature"][:160]))
    if n.get("decorators"):
        out.append("  dekoratory: %s" % ", ".join(n["decorators"]))
    if n.get("flags"):
        out.append("  flagy: %s" % ", ".join(n["flags"]))

    ek = {e["id"]: e for e in g.get("entry_points", [])}
    if n["id"] in ek:
        e = ek[n["id"]]
        out.append("  ENTRY POINT (%s%s) - vstupuje se sem zvenci, ne volanim"
                   % (e["kind"], ", " + e["detail"] if e.get("detail") else ""))

    callers = g.get("callers", {}).get(n["id"], [])
    callees = g.get("callees", {}).get(n["id"], [])
    if callers:
        out.append("  volaji ji (%d): %s" % (len(callers), ", ".join(callers[:8])))
    elif n["id"] not in ek and n["type"] not in ("module", "app"):
        out.append("  volaji ji: NIKDO (v grafu neni zadny volajici)")
    if callees:
        out.append("  vola (%d): %s" % (len(callees), ", ".join(callees[:8])))
        # popisky uz hotovych sousedu - kvuli tomu jedeme topologicky
        known = [(c, existing[c]["what"]) for c in callees[:6] if c in existing]
        for cid, what in known[:4]:
            out.append("    %s -> %s" % (cid, what[:120]))
    if n.get("reachable_from"):
        out.append("  dosazitelne z: %s" % ", ".join(n["reachable_from"][:4]))
    if n["id"] in templates:
        t = templates[n["id"]]
        out.append("  [SABLONA] what: %s" % t.get("what", ""))
        out.append("  [SABLONA] why : %s" % t.get("why", ""))
    return "\n".join(out)


def user_message(unit, g, existing, templates):
    head = ("SOUBOR: %s (app %s)%s\nUZLU K POPISU: %d\n"
            % (unit["file"], unit["app"],
               "  [cast %d]" % (unit["part"] + 1) if unit["part"] else "",
               len(unit["nodes"])))
    ctx = "\n\n".join(node_block(n, g, existing, templates)
                      for n in unit["nodes"])
    return ("%s\n## Uzly a jejich kontext z grafu\n\n%s\n\n"
            "## Zdrojovy kod\n\n```python\n%s\n```\n\n"
            "Popis vsech %d uzlu vyse. Vrat je ve stejnem poradi."
            % (head, ctx, unit["src"], len(unit["nodes"])))


def max_tokens_for(unit):
    return min(32_000, 1_000 + len(unit["nodes"]) * 500)


# --------------------------------------------------------------------------- odhad
def estimate(units, graphs, existing, templates):
    sys_tok = len(SYSTEM) // CHARS_PER_TOKEN
    fresh = 0
    for u in units:
        fresh += len(user_message(u, graphs[u["app"]], existing, templates)) \
                 // CHARS_PER_TOKEN
    n_nodes = sum(len(u["nodes"]) for u in units)
    out_tok = int(n_nodes * 390)          # zmereno na minulem behu: 387/uzel
    cache_read = sys_tok * len(units)
    cache_write = sys_tok * 20            # obcasna expirace TTL

    print("=" * 74)
    print("ODHAD - nic se nevola, jen se pocita")
    print("=" * 74)
    print("jednotek prace (soubor/kus): %d" % len(units))
    print("uzlu k popisu:               %d" % n_nodes)
    print("system prompt:               %d tokenu (cachovany)" % sys_tok)
    print()
    print("%-24s %14s" % ("cerstvy input", "{:,}".format(fresh)))
    print("%-24s %14s" % ("cteni z cache", "{:,}".format(cache_read)))
    print("%-24s %14s" % ("zapis do cache", "{:,}".format(cache_write)))
    print("%-24s %14s" % ("output (odhad)", "{:,}".format(out_tok)))
    print("%-24s %14s" % ("CELKEM", "{:,}".format(
        fresh + cache_read + cache_write + out_tok)))
    print()
    print("%-18s %10s %14s" % ("model", "primo", "s Batch API"))
    for m, (pin, pout) in PRICES.items():
        c = (fresh / 1e6 * pin + cache_read / 1e6 * pin * 0.1
             + cache_write / 1e6 * pin * 1.25 + out_tok / 1e6 * pout)
        print("%-18s %9.2f $ %13.2f $" % (m, c, c / 2))
    print()
    print("Pro srovnani: minuly beh pres subagenty = 302 534 458 tokenu, "
          "144-165 $.")
    return 0


# --------------------------------------------------------------------------- API
def get_client():
    try:
        import anthropic
    except ImportError:
        raise SystemExit(
            "Chybi balicek `anthropic`. Nainstaluj:\n"
            "  .venv/Scripts/python.exe -m pip install anthropic")
    if not (os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print("[api] ANTHROPIC_API_KEY neni nastaveny - zkousim ulozeny profil "
              "(`ant auth login`).")
    return anthropic.Anthropic()


def request_params(unit, g, existing, templates, model, effort):
    oc = {"format": {"type": "json_schema", "schema": SCHEMA}}
    if effort:
        oc["effort"] = effort
    return dict(
        model=model,
        max_tokens=max_tokens_for(unit),
        system=[{"type": "text", "text": SYSTEM,
                 "cache_control": {"type": "ephemeral"}}],
        output_config=oc,
        messages=[{"role": "user",
                   "content": user_message(unit, g, existing, templates)}],
    )


def parse_answer(text, unit):
    """JSON -> dict id: zaznam. Uzly mimo davku zahazuje, chybejici hlasi."""
    data = json.loads(text)
    want = {n["id"] for n in unit["nodes"]}
    out, extra = {}, []
    for rec in data.get("nodes", []):
        nid = rec.pop("id", None)
        if nid in want:
            rec.setdefault("notes", "")
            rec.setdefault("flags", [])
            out[nid] = rec
        elif nid:
            extra.append(nid)
    missing = sorted(want - set(out))
    return out, missing, extra


def write_unit(unit, recs):
    d = DESC / unit["app"]
    d.mkdir(parents=True, exist_ok=True)
    p = d / ("f__%s%s.json" % (slug(unit["file"]),
                               "__%d" % unit["part"] if unit["part"] else ""))
    old = {}
    if p.exists():
        try:
            old = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
    old.update(recs)
    p.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def run_direct(units, graphs, existing, templates, model, effort, concurrency):
    client = get_client()
    totals = {"in": 0, "out": 0, "cw": 0, "cr": 0}
    done = {"n": 0, "nodes": 0, "missing": 0, "err": 0}

    def one(unit):
        try:
            r = client.messages.create(
                **request_params(unit, graphs[unit["app"]], existing, templates,
                                 model, effort))
        except Exception as exc:                       # sit, rate limit, 5xx
            done["err"] += 1
            print("[api] CHYBA %s: %s" % (unit["file"], exc))
            return
        u = r.usage
        totals["in"] += u.input_tokens or 0
        totals["out"] += u.output_tokens or 0
        totals["cw"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        totals["cr"] += getattr(u, "cache_read_input_tokens", 0) or 0
        text = next((b.text for b in r.content if b.type == "text"), "")
        try:
            recs, missing, extra = parse_answer(text, unit)
        except ValueError as exc:
            done["err"] += 1
            print("[api] NEPLATNY JSON %s: %s" % (unit["file"], exc))
            return
        write_unit(unit, recs)
        done["n"] += 1
        done["nodes"] += len(recs)
        done["missing"] += len(missing)
        print("[api] %-58s %3d uzlu%s"
              % (unit["file"][:58], len(recs),
                 "  CHYBI %d" % len(missing) if missing else ""))

    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        list(ex.map(one, units))

    pin, pout = PRICES.get(model, (5.0, 25.0))
    cost = (totals["in"] / 1e6 * pin + totals["cr"] / 1e6 * pin * 0.1
            + totals["cw"] / 1e6 * pin * 1.25 + totals["out"] / 1e6 * pout)
    print()
    print("hotovo %d/%d jednotek, %d uzlu, chybi %d, chyb %d"
          % (done["n"], len(units), done["nodes"], done["missing"], done["err"]))
    print("tokeny: input %s | cache_write %s | cache_read %s | output %s"
          % tuple("{:,}".format(totals[k]) for k in ("in", "cw", "cr", "out")))
    print("cena podle ceniku: %.2f $ (%s)" % (cost, model))
    return 0 if not done["err"] else 1


# --------------------------------------------------------------------------- batch
BATCH_STATE = DATA / "api_batch.json"


def run_batch(units, graphs, existing, templates, model, effort):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    client = get_client()

    index, requests = {}, []
    for i, u in enumerate(units):
        cid = "u%04d" % i
        index[cid] = {k: u[k] for k in ("app", "file", "part")}
        index[cid]["ids"] = [n["id"] for n in u["nodes"]]
        requests.append(Request(
            custom_id=cid,
            params=MessageCreateParamsNonStreaming(
                **request_params(u, graphs[u["app"]], existing, templates,
                                 model, effort))))
    batch = client.messages.batches.create(requests=requests)
    BATCH_STATE.write_text(json.dumps(
        {"id": batch.id, "model": model, "index": index},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("[api] davka vytvorena: %s (%d requestu)" % (batch.id, len(requests)))
    print("[api] stav ulozen do data/api_batch.json")
    print("[api] vysledky pak: describe_api.py --batch-collect")
    return 0


def collect_batch(batch_id, graphs):
    client = get_client()
    state = {}
    if BATCH_STATE.exists():
        state = json.loads(BATCH_STATE.read_text(encoding="utf-8"))
    batch_id = batch_id or state.get("id")
    if not batch_id:
        raise SystemExit("Neznam id davky - spust nejdriv --batch.")

    b = client.messages.batches.retrieve(batch_id)
    if b.processing_status != "ended":
        print("[api] davka jeste bezi (%s). Zpracovano: %s"
              % (b.processing_status, b.request_counts))
        return 1

    node_by_id = {}
    for g in graphs.values():
        for nodes in g["nodes_by_file"].values():
            for n in nodes:
                node_by_id[n["id"]] = n

    ok = err = nodes_n = 0
    for res in client.messages.batches.results(batch_id):
        meta = state.get("index", {}).get(res.custom_id)
        if meta is None:
            continue
        if res.result.type != "succeeded":
            err += 1
            print("[api] %s: %s" % (res.custom_id, res.result.type))
            continue
        text = next((x.text for x in res.result.message.content
                     if x.type == "text"), "")
        unit = dict(app=meta["app"], file=meta["file"], part=meta["part"],
                    nodes=[node_by_id[i] for i in meta["ids"] if i in node_by_id])
        try:
            recs, missing, _ = parse_answer(text, unit)
        except ValueError:
            err += 1
            continue
        write_unit(unit, recs)
        ok += 1; nodes_n += len(recs)
    print("[api] prevzato %d jednotek (%d uzlu), chyb %d" % (ok, nodes_n, err))
    return 0


# --------------------------------------------------------------------------- pass 2
def pass2_targets(existing):
    """Uzly, kde si model nebyl jisty - stoji za druhy, drazsi pruchod."""
    out = []
    for nid, rec in existing.items():
        if rec.get("confidence") in ("low", "medium") \
                or "unclear_purpose" in (rec.get("flags") or []):
            out.append(nid)
    return out


def verify(graphs, existing, templates):
    """Dopocita stav davek v data/batches.json podle skutecneho pokryti."""
    payload = json.loads((DATA / "batches.json").read_text(encoding="utf-8"))
    covered_total = expected_total = 0
    for b in payload["batches"]:
        g = graphs.get(b["app"])
        if not g:
            continue
        expected = [n["id"] for f in b["files"]
                    for n in g["nodes_by_file"].get(f, [])]
        covered = [i for i in expected if i in existing or i in templates]
        b["described"] = len(covered)
        b["status"] = ("done" if len(covered) == len(expected)
                       else ("partial" if covered else "pending"))
        expected_total += len(expected); covered_total += len(covered)
    (DATA / "batches.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[api] pokryti %d/%d uzlu (%.1f %%)"
          % (covered_total, expected_total,
             100.0 * covered_total / max(expected_total, 1)))
    miss = expected_total - covered_total
    print("[api] chybi %d" % miss)
    return 0 if miss == 0 else 1


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--batch", action="store_true")
    ap.add_argument("--batch-collect", nargs="?", const="", default=None)
    ap.add_argument("--pass2", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--app")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    graphs = load_app_graphs()
    templates = load_templates()
    existing = load_existing()

    if args.verify:
        return verify(graphs, existing, templates)
    if args.batch_collect is not None:
        return collect_batch(args.batch_collect or None, graphs)

    if args.pass2:
        targets = set(pass2_targets(existing))
        print("[api] druhy pruchod na %d nejistych uzlech" % len(targets))
        if not targets:
            return 0
        units = build_units(graphs, {}, templates, force=True, only_app=args.app)
        units = [dict(u, nodes=[n for n in u["nodes"] if n["id"] in targets])
                 for u in units]
        units = [u for u in units if u["nodes"]]
    else:
        units = build_units(graphs, existing, templates,
                            force=args.force, only_app=args.app)

    if args.limit:
        units = units[: args.limit]
    if not units:
        print("[api] neni co popisovat - vsechny uzly uz popisek maji.")
        return 0

    if args.estimate or not (args.run or args.batch):
        return estimate(units, graphs, existing, templates)
    if args.batch:
        return run_batch(units, graphs, existing, templates, args.model, args.effort)
    return run_direct(units, graphs, existing, templates, args.model, args.effort,
                      args.concurrency)


if __name__ == "__main__":
    raise SystemExit(main())
