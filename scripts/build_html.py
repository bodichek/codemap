"""
Faze 5 - jeden samostatny HTML (output/codemap.html), data inline, D3 v7 inline.
Otevre se dvojklikem, bez serveru a bez site.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HERE, TOOL  # noqa: E402

DATA = HERE / "data"
OUT = HERE / "output"
VENDOR = TOOL / "vendor"      # D3 je aktivum nastroje, ne pracovniho prostoru
D3_URL = "https://cdn.jsdelivr.net/npm/d3@7/dist/d3.min.js"


def d3_source():
    """D3 se stahne JEDNOU do vendor/ a pak uz se jen vklada inline."""
    VENDOR.mkdir(exist_ok=True)
    local = VENDOR / "d3.v7.min.js"
    if local.exists() and local.stat().st_size > 100_000:
        return local.read_text(encoding="utf-8")
    try:
        with urllib.request.urlopen(D3_URL, timeout=60) as r:
            src = r.read().decode("utf-8")
        local.write_text(src, encoding="utf-8")
        print("[html] D3 stazeno do vendor/d3.v7.min.js (%d kB)" % (len(src) // 1024))
        return src
    except Exception as exc:
        print("[html] D3 se nepodarilo stahnout (%s) - HTML pouzije CDN odkaz, "
              "coz vyzaduje sit pri otevreni." % exc)
        return None


def slim(graph, descriptions):
    """Zmensi payload - HTML nepotrebuje vsechna pole."""
    nodes = []
    for n in graph["nodes"]:
        d = descriptions.get(n["id"], {})
        nodes.append({
            "i": n["id"], "n": n["name"], "t": n["type"], "p": n.get("parent_id"),
            "a": n["app"], "f": n["file"], "l": n["line"], "e": n.get("end_line"),
            "loc": n.get("loc", 0), "s": n.get("signature", ""),
            "dec": n.get("decorators", []),
            "doc": (n.get("docstring") or "")[:400],
            "cx": n.get("complexity", 0), "c": n.get("community", -1),
            "id_": n.get("in_degree", 0), "od": n.get("out_degree", 0),
            "fl": n.get("flags", []), "ep": bool(n.get("is_entry_point")),
            "dep": n.get("depth_from_entry"),
            "w": d.get("what"), "y": d.get("why"), "no": d.get("notes"),
            "cf": d.get("confidence"),
        })
    edges = [{"s": e["source"], "t": e["target"], "k": e["type"],
              "c": round(e.get("confidence", 0.5), 2)} for e in graph["edges"]]
    entries = graph["entry_points"]
    return {"nodes": nodes, "edges": edges, "entries": entries,
            "primary": graph.get("primary_entries", []),
            "meta": graph["meta"]}


HTML = r"""<!doctype html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Codemap - __APPNAME__</title>
<style>
:root{
  --bg:#0f1117; --panel:#171a23; --panel2:#1e222d; --line:#2a2f3d;
  --fg:#e6e8ee; --dim:#9aa1b1; --accent:#5aa9ff;
  --f-unreach:#e05252; --f-orphan:#c9722e; --f-dead:#8c4bd6;
  --f-god:#3ba7c4; --ok:#3ecf8e;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);
  font:13px/1.45 "Segoe UI",system-ui,sans-serif}
#app{display:grid;grid-template-columns:250px 1fr 340px;height:100vh}
.col{overflow:auto;border-right:1px solid var(--line)}
#left{background:var(--panel);padding:10px}
#right{background:var(--panel);border-right:0;border-left:1px solid var(--line);
  padding:12px}
#center{position:relative;background:var(--bg)}
h2{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);
  margin:14px 0 6px}
h2:first-child{margin-top:0}
select,input,button{background:var(--panel2);color:var(--fg);border:1px solid var(--line);
  border-radius:6px;padding:6px 8px;font:inherit;width:100%}
button{cursor:pointer}
button:hover{border-color:var(--accent)}
label{display:flex;gap:6px;align-items:center;padding:2px 0;cursor:pointer;
  color:var(--dim)}
label:hover{color:var(--fg)}
label input{width:auto}
.count{margin-left:auto;font-variant-numeric:tabular-nums;font-size:11px;
  color:var(--dim)}
#legend div{display:flex;align-items:center;gap:6px;padding:1px 0;color:var(--dim)}
#legend svg{flex:0 0 16px}
#svgwrap{width:100%;height:100%}
#tip{position:absolute;pointer-events:none;background:#000d;border:1px solid var(--line);
  padding:6px 8px;border-radius:6px;max-width:380px;font-size:12px;display:none;
  z-index:9}
.node text{font-size:11px;fill:var(--fg);paint-order:stroke;stroke:var(--bg);
  stroke-width:3px;stroke-linejoin:round}
.node.dim{opacity:.22}
.node.sel text{fill:var(--accent);font-weight:600}
.link{fill:none;stroke:var(--line);stroke-width:1.1}
.link.dim{opacity:.15}
#panel h3{margin:0 0 2px;font-size:15px;word-break:break-all}
#panel .sub{color:var(--dim);font-size:11px;margin-bottom:10px;word-break:break-all}
#panel section{border-top:1px solid var(--line);padding:9px 0}
#panel .k{color:var(--dim);font-size:11px;text-transform:uppercase;
  letter-spacing:.06em;margin-bottom:3px}
.badge{display:inline-block;padding:1px 6px;border-radius:99px;font-size:10px;
  border:1px solid var(--line);margin:0 4px 4px 0}
.badge.high{border-color:var(--ok);color:var(--ok)}
.badge.medium{border-color:#d8b45a;color:#d8b45a}
.badge.low{border-color:var(--f-unreach);color:var(--f-unreach)}
.badge.template{border-color:#7d8496;color:#7d8496;font-style:italic}
.badge.flag{border-color:var(--f-orphan);color:var(--f-orphan)}
.jump{color:var(--accent);cursor:pointer;text-decoration:none;display:block;
  padding:1px 0;word-break:break-all}
.jump:hover{text-decoration:underline}
#results{max-height:230px;overflow:auto;margin-top:6px}
#results div{padding:3px 4px;cursor:pointer;border-radius:4px;word-break:break-all}
#results div:hover{background:var(--panel2)}
#status{position:absolute;left:10px;bottom:8px;color:var(--dim);font-size:11px;
  background:#0f1117cc;padding:3px 8px;border-radius:6px}
#filetree{font-family:ui-monospace,Consolas,monospace;font-size:12px;padding:14px 18px}
#filetree .f{color:var(--accent);margin:14px 0 4px;font-weight:600}
#filetree .r{display:flex;gap:10px;padding:1px 0;border-bottom:1px solid #ffffff08}
#filetree .r .nm{min-width:330px;color:var(--fg)}
#filetree .r .ds{color:var(--dim)}
#filetree .r.u .nm{color:var(--f-unreach)}

/* --- pohled Provazani (ego graf) ------------------------------------- */
#egoctl{display:none}
#egoctl.on{display:block}
.ego-node rect{stroke-width:1.5}
.ego-node text{font-size:11px;fill:var(--fg)}
.ego-node .ty{font-size:9px;fill:var(--dim)}
.ego-node.center rect{stroke:var(--accent);stroke-width:2.6}
.ego-node.dimx{opacity:.16}
.ego-link{fill:none;stroke-width:1.4;opacity:.72}
.ego-link.dimx{opacity:.06}
.ego-link.hot{stroke-width:2.6;opacity:1}
.ego-col{font-size:10px;fill:var(--dim);text-transform:uppercase;letter-spacing:.08em}
.ego-more{font-size:10px;fill:var(--f-orphan)}
.ego-lbl{font-size:9px;paint-order:stroke;stroke:var(--bg);stroke-width:3px;
  stroke-linejoin:round}
#hist{display:flex;flex-wrap:wrap;gap:4px;margin:6px 0 2px}
#hist span{font-size:10px;color:var(--accent);cursor:pointer;border:1px solid var(--line);
  border-radius:99px;padding:1px 6px;max-width:100%;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
#hist span:hover{border-color:var(--accent)}
#egocenter{color:var(--fg);word-break:break-all;margin-bottom:2px}
#kinds label{font-size:11px}
#kinds svg{flex:0 0 18px}
/* vazby jako obloucky v radialnim pohledu */
.arc{fill:none;stroke-width:1.1;opacity:.26}
.arc.hot{opacity:.95;stroke-width:2.2}
.link.hot{stroke:var(--accent);opacity:1;stroke-width:2}
.node.dimx{opacity:.16}
.pbtn{width:100%;margin-top:8px}
.hidden{display:none}
</style>
</head>
<body>
<div id="app">
  <div id="left" class="col">
    <h2>Pohled</h2>
    <select id="view">
      <option value="radial">Radialni strom (od entry pointu)</option>
      <option value="force">Force-directed (app a komunity)</option>
      <option value="neigh">Provazani - okoli uzlu (kdo vola koho)</option>
      <option value="file">Pohled po souboru</option>
    </select>

    <div id="egoctl">
      <h2>Stred</h2>
      <div id="egocenter"></div>
      <div id="hist"></div>
      <h2>Kroky proti smeru (kdo ho vola)</h2>
      <input type="range" id="egoup" min="0" max="4" value="1">
      <div class="count" id="egoupval">1</div>
      <h2>Kroky po smeru (co vola on)</h2>
      <input type="range" id="egodown" min="0" max="4" value="1">
      <div class="count" id="egodownval">1</div>
      <h2>Max uzlu na urovni</h2>
      <input type="range" id="egocap" min="4" max="60" value="18">
      <div class="count" id="egocapval">18</div>
    </div>

    <h2>Vazby v radialnim pohledu</h2>
    <select id="arcs">
      <option value="sel">jen vazby vybraneho uzlu</option>
      <option value="all">vsechny vazby mezi zobrazenymi</option>
      <option value="off">nezobrazovat</option>
    </select>

    <h2>Druhy vazeb</h2>
    <div id="kinds"></div>

    <h2>Entry point</h2>
    <select id="entry"></select>

    <h2>Hloubka</h2>
    <input type="range" id="depth" min="1" max="12" value="3">
    <div class="count" id="depthval">3</div>

    <h2>Hledani</h2>
    <input id="q" placeholder="nazev uzlu...">
    <div id="results"></div>

    <h2>Slepa mista</h2>
    <div id="flags"></div>

    <h2>App</h2>
    <div id="apps"></div>

    <h2>Legenda</h2>
    <div id="legend"></div>

    <h2>Export</h2>
    <button id="svgexp">Ulozit aktualni pohled jako SVG</button>
  </div>

  <div id="center">
    <div id="svgwrap"></div>
    <div id="filetree" class="hidden col"></div>
    <div id="tip"></div>
    <div id="status"></div>
  </div>

  <div id="right" class="col"><div id="panel"><h3>Codemap</h3>
    <div class="sub">Klikni na uzel v grafu.</div></div></div>
</div>

<script>__D3__</script>
<script>
const DATA = __DATA__;
</script>
<script>
/* ------------------------------------------------------------------ model */
const N = new Map(DATA.nodes.map(n => [n.i, n]));
const children = new Map();
for (const n of DATA.nodes) {
  if (!n.p) continue;
  if (!children.has(n.p)) children.set(n.p, []);
  children.get(n.p).push(n.i);
}
for (const [k, v] of children) v.sort((a, b) => (N.get(a).l - N.get(b).l));

const FLOW = new Set(["calls", "route", "signal", "task", "middleware", "admin",
                      "inherits", "ref"]);
const out = new Map(), inn = new Map();
for (const e of DATA.edges) {
  if (e.k === "contains") continue;
  if (!out.has(e.s)) out.set(e.s, []);
  out.get(e.s).push(e);
  if (!inn.has(e.t)) inn.set(e.t, []);
  inn.get(e.t).push(e);
}

const FRAMEWORK = new Set(["class","view","viewset","model","command","admin",
                           "middleware","form","serializer","schema"]);
const MODCHILD = new Set(["view","viewset","command","middleware","admin","signal",
                          "task","model","class","schema","form","serializer"]);

/** Dosazitelnost z jednoho entry pointu - pocita se v prohlizeci, aby prepinac
    fungoval pro libovolny entry point, ne jen pro predpocitanou sadu. */
function reachFrom(startId) {
  const seen = new Map([[startId, 0]]);
  const q = [startId];
  while (q.length) {
    const cur = q.shift(), d = seen.get(cur), node = N.get(cur);
    const next = [];
    for (const e of (out.get(cur) || [])) if (FLOW.has(e.k)) next.push(e.t);
    if (node) {
      const ch = children.get(cur) || [];
      if (FRAMEWORK.has(node.t)) next.push(...ch);
      else if (node.t === "module")
        next.push(...ch.filter(c => MODCHILD.has(N.get(c).t)));
    }
    for (const t of next) if (!seen.has(t)) { seen.set(t, d + 1); q.push(t); }
  }
  // propagace nahoru pres contains
  for (const id of [...seen.keys()]) {
    let p = N.get(id) && N.get(id).p;
    while (p && N.has(p)) {
      if (!seen.has(p)) seen.set(p, seen.get(id));
      p = N.get(p).p;
    }
  }
  return seen;
}

const ALL_FLAGS = [...new Set(DATA.nodes.flatMap(n => n.fl))].sort();
const APPS = [...new Set(DATA.nodes.map(n => n.a))].sort();
const APP_COLOR = d3.scaleOrdinal(APPS, d3.quantize(
  t => d3.interpolateTurbo(0.08 + t * 0.84), Math.max(APPS.length, 3)));

const FILL = {
  unreachable: "#e05252", orphan: "#c9722e", dead_vulture: "#8c4bd6",
  high_complexity: "#d8b45a", god_node: "#3ba7c4", orphan_model: "#e05252",
  unrouted_view: "#e05252", cross_app_tangle: "#c9722e",
  isolated_community: "#8c4bd6", low_confidence_edges: "#7d8496",
};
const FLAG_ORDER = ["unreachable","orphan","dead_vulture","orphan_model",
  "unrouted_view","high_complexity","god_node","cross_app_tangle",
  "isolated_community","low_confidence_edges","undocumented","not_installed",
  "parse_error"];

/* tvar podle typu uzlu */
const SHAPE = {
  app: d3.symbolStar, module: d3.symbolSquare, model: d3.symbolDiamond,
  view: d3.symbolTriangle, viewset: d3.symbolTriangle, task: d3.symbolWye,
  signal: d3.symbolCross, command: d3.symbolSquare, admin: d3.symbolDiamond,
  middleware: d3.symbolCross, schema: d3.symbolDiamond, form: d3.symbolDiamond,
  serializer: d3.symbolDiamond,
};
const symbolOf = t => SHAPE[t] || d3.symbolCircle;

/* ------------------------------------------------------- druhy vazeb (barvy) */
const EDGE_KIND = {
  calls:      { c: "#5aa9ff", l: "vola" },
  route:      { c: "#3ecf8e", l: "URL route" },
  ref:        { c: "#9aa1b1", l: "odkazuje" },
  imports:    { c: "#55607a", l: "importuje" },
  inherits:   { c: "#d8b45a", l: "dedi" },
  admin:      { c: "#c9722e", l: "admin" },
  fk:         { c: "#8c4bd6", l: "FK" },
  task:       { c: "#3ba7c4", l: "task" },
  signal:     { c: "#e05252", l: "signal" },
  middleware: { c: "#c94b8c", l: "middleware" },
};
const KIND_ORDER = Object.keys(EDGE_KIND);
const kindRank = k => (KIND_ORDER.indexOf(k) < 0 ? 99 : KIND_ORDER.indexOf(k));
const KIND_LIST = [...new Set(DATA.edges.map(e => e.k))]
  .filter(k => k !== "contains")
  .sort((a, b) => kindRank(a) - kindRank(b) || a.localeCompare(b));
const kindColor = k => (EDGE_KIND[k] || {}).c || "#7d8496";
const kindLabel = k => (EDGE_KIND[k] || {}).l || k;
const escHtml = s => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const trunc = (s, n) => (s && s.length > n ? s.slice(0, n - 1) + "…" : s || "");

/* ------------------------------------------------------------------ stav */
const S = {
  view: "radial",
  entry: null,
  depth: 3,
  flags: new Set(),
  apps: new Set(APPS),
  onlyUndescribed: false,
  expanded: new Set(),
  selected: null,
  reach: new Map(),
  arcs: "sel",
  ego: { up: 1, down: 1, cap: 18, kinds: null, hist: [] },
};
S.ego.kinds = new Set(KIND_LIST);

/* ------------------------------------------------------------------ UI */
const $ = s => document.querySelector(s);

function initEntry() {
  const sel = $("#entry");
  const byKind = new Map();
  for (const e of DATA.entries) {
    if (!N.has(e.id)) continue;
    if (!byKind.has(e.kind)) byKind.set(e.kind, []);
    byKind.get(e.kind).push(e);
  }
  const KIND_LABEL = {
    root_urlconf: "URL koren", url_include: "URL include",
    command: "Management command", task: "Task (django-q2)", signal: "Signal",
    middleware: "Middleware", api_endpoint: "API endpoint (ninja)",
    url_view: "URL view", admin: "Admin", django_autoload: "Modul (autoload)",
    context_processor: "Context processor", viewset: "ViewSet",
  };
  const order = ["root_urlconf","url_include","command","task","signal",
    "middleware","api_endpoint","url_view","admin","context_processor",
    "django_autoload"];
  for (const kind of order.concat([...byKind.keys()].filter(k => !order.includes(k)))) {
    const items = byKind.get(kind);
    if (!items) continue;
    const g = document.createElement("optgroup");
    g.label = (KIND_LABEL[kind] || kind) + " (" + items.length + ")";
    for (const e of items.slice(0, 300)) {
      const o = document.createElement("option");
      o.value = e.id;
      o.textContent = (e.detail ? e.detail + "  -  " : "") + e.id;
      g.appendChild(o);
    }
    sel.appendChild(g);
    byKind.delete(kind);
  }
  const root = DATA.entries.find(e => e.kind === "root_urlconf" && N.has(e.id));
  S.entry = root ? root.id : (sel.options[0] && sel.options[0].value);
  sel.value = S.entry;
  sel.onchange = () => { S.entry = sel.value; S.expanded = new Set();
                         recomputeReach(); render(); };
}

function initFlags() {
  const box = $("#flags");
  const counts = new Map();
  for (const n of DATA.nodes) for (const f of n.fl)
    counts.set(f, (counts.get(f) || 0) + 1);
  const mk = (key, label, cnt, onch) => {
    const l = document.createElement("label");
    l.innerHTML = '<input type="checkbox"><span></span><span class="count"></span>';
    l.querySelector("span").textContent = label;
    l.querySelector(".count").textContent = cnt;
    l.querySelector("input").onchange = ev => onch(ev.target.checked);
    box.appendChild(l);
  };
  for (const f of FLAG_ORDER.filter(f => counts.has(f))
                            .concat(ALL_FLAGS.filter(f => !FLAG_ORDER.includes(f))))
    mk(f, f, counts.get(f) || 0, on => {
      on ? S.flags.add(f) : S.flags.delete(f); render();
    });
  const undesc = DATA.nodes.filter(n => !n.w).length;
  mk("__undesc", "jen nepopsane", undesc, on => {
    S.onlyUndescribed = on; render();
  });
}

function initApps() {
  const box = $("#apps");
  const counts = new Map();
  for (const n of DATA.nodes) counts.set(n.a, (counts.get(n.a) || 0) + 1);
  for (const a of APPS) {
    const l = document.createElement("label");
    l.innerHTML = '<input type="checkbox" checked><span class="sw"></span>' +
                  '<span class="nm"></span><span class="count"></span>';
    l.querySelector(".nm").textContent = a;
    l.querySelector(".count").textContent = counts.get(a);
    const sw = l.querySelector(".sw");
    sw.style.cssText = "width:10px;height:10px;border-radius:2px;background:" +
                       APP_COLOR(a);
    l.querySelector("input").onchange = ev => {
      ev.target.checked ? S.apps.add(a) : S.apps.delete(a); render();
    };
    box.appendChild(l);
  }
}

function initLegend() {
  const box = $("#legend");
  const add = (svg, text) => {
    const d = document.createElement("div");
    d.innerHTML = svg + "<span></span>";
    d.querySelector("span").textContent = text;
    box.appendChild(d);
  };
  const sym = (type) => '<svg width="16" height="16"><path transform="translate(8,8)"' +
    ' d="' + d3.symbol(symbolOf(type), 60)() + '" fill="#9aa1b1"/></svg>';
  for (const [t, label] of [["module","modul (soubor)"],["model","model / schema"],
      ["view","view / viewset"],["task","task"],["signal","signal / middleware"],
      ["function","funkce / metoda"]]) add(sym(t), label);
  for (const [f, label] of [["unreachable","nedosazitelne"],["orphan","osamocene"],
      ["dead_vulture","vulture: nepouzite"],["high_complexity","slozitost >= 15"],
      ["god_node","god node"]])
    add('<svg width="16" height="16"><circle cx="8" cy="8" r="5" fill="' +
        FILL[f] + '"/></svg>', label);
  add('<svg width="16" height="16"><circle cx="8" cy="8" r="5" fill="none" ' +
      'stroke="#9aa1b1" stroke-dasharray="2 2"/></svg>', "zatim bez popisku");
}

/** Prepinace druhu vazeb - plati pro ego graf i pro obloucky v radialnim. */
function initKinds() {
  const box = $("#kinds");
  const counts = new Map();
  for (const e of DATA.edges) if (e.k !== "contains")
    counts.set(e.k, (counts.get(e.k) || 0) + 1);
  for (const k of KIND_LIST) {
    const l = document.createElement("label");
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = true;
    const sv = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    sv.setAttribute("width", "18"); sv.setAttribute("height", "8");
    const ln = document.createElementNS("http://www.w3.org/2000/svg", "line");
    ln.setAttribute("x1", 1); ln.setAttribute("y1", 4);
    ln.setAttribute("x2", 17); ln.setAttribute("y2", 4);
    ln.setAttribute("stroke", kindColor(k)); ln.setAttribute("stroke-width", 2);
    sv.appendChild(ln);
    const nm = document.createElement("span"); nm.textContent = kindLabel(k);
    const c = document.createElement("span");
    c.className = "count"; c.textContent = counts.get(k) || 0;
    l.append(cb, sv, nm, c);
    cb.onchange = () => {
      cb.checked ? S.ego.kinds.add(k) : S.ego.kinds.delete(k);
      if (S.view !== "file") render();
    };
    box.appendChild(l);
  }
}

function initSearch() {
  const q = $("#q"), res = $("#results");
  q.oninput = () => {
    const v = q.value.trim().toLowerCase();
    res.innerHTML = "";
    if (v.length < 2) return;
    const hits = DATA.nodes.filter(n => n.i.toLowerCase().includes(v)).slice(0, 60);
    for (const n of hits) {
      const d = document.createElement("div");
      d.textContent = n.i + "  (" + n.t + ")";
      d.onclick = () => focusNode(n.i);
      res.appendChild(d);
    }
    if (!hits.length) res.textContent = "nic nenalezeno";
  };
}

/** Rozbali cestu k uzlu a vybere ho. */
function focusNode(id) {
  if (S.view === "neigh") { egoGoto(id); return; }
  let p = N.get(id) && N.get(id).p;
  while (p) { S.expanded.add(p); p = N.get(p) && N.get(p).p; }
  S.expanded.add(id);
  S.selected = id;
  if (S.view === "file") { renderFileView(N.get(id).f); showPanel(id); return; }
  render();
  showPanel(id);
}

/* ------------------------------------------------------------------ filtr */
function visible(n) {
  if (!S.apps.has(n.a)) return false;
  if (S.onlyUndescribed && n.w) return false;
  if (S.flags.size && !n.fl.some(f => S.flags.has(f))) return false;
  return true;
}
function fillOf(n) {
  for (const f of FLAG_ORDER) if (n.fl.includes(f) && FILL[f]) return FILL[f];
  return "#39404f";
}

/* ------------------------------------------------------------------ hierarchie */
/** Postavi strom jen z ROZBALENYCH uzlu - nikdy se nerenderuje vse najednou. */
function buildTree() {
  const rootId = "__root__";
  const mk = (id, depth) => {
    const n = N.get(id);
    const node = { id, name: n ? n.n : id, node: n, children: [] };
    const ch = children.get(id) || [];
    if (S.expanded.has(id) && depth < S.depth + 6) {
      for (const c of ch) {
        if (!visible(N.get(c)) && !S.expanded.has(c)) continue;
        node.children.push(mk(c, depth + 1));
      }
    }
    node._hasHidden = ch.length > node.children.length;
    return node;
  };
  const apps = DATA.nodes.filter(n => n.t === "app" && S.apps.has(n.a));
  return { id: rootId, name: "app", node: null,
           children: apps.map(a => mk(a.i, 0)) };
}

/* ------------------------------------------------------------------ render */
const svgwrap = $("#svgwrap");
let svg, g, zoom;

function ensureSvg() {
  if (svg) return;
  svg = d3.select(svgwrap).append("svg")
    .attr("width", "100%").attr("height", "100%");
  g = svg.append("g");
  zoom = d3.zoom().scaleExtent([0.05, 6]).on("zoom", ev =>
    g.attr("transform", ev.transform));
  svg.call(zoom);
}

function render() {
  $("#filetree").classList.add("hidden");
  svgwrap.classList.remove("hidden");
  ensureSvg();
  $("#egoctl").classList.toggle("on", S.view === "neigh");
  if (S.view === "force") renderForce();
  else if (S.view === "neigh") renderNeighborhood();
  else renderRadial();
}

/* ------------------------------------------------- spolecne: sipky a fit */
/** Sipky (marker-end) pro kazdy druh vazby. Definuji se jednou. */
function ensureArrows() {
  let defs = svg.select("defs");
  if (defs.empty()) defs = svg.append("defs");
  if (!defs.select("marker").empty()) return;
  for (const k of KIND_LIST) {
    defs.append("marker")
      .attr("id", "ar-" + k).attr("viewBox", "0 -5 10 10")
      .attr("refX", 9).attr("refY", 0)
      .attr("markerWidth", 6).attr("markerHeight", 6)
      .attr("orient", "auto").attr("markerUnits", "strokeWidth")
      .append("path").attr("d", "M0,-4L9,0L0,4").attr("fill", kindColor(k));
  }
}

/** Prizoomuje tak, aby byl videt cely nakres. */
function fitView() {
  const el = g.node();
  if (!el) return;
  let b;
  try { b = el.getBBox(); } catch (e) { return; }
  if (!b.width || !b.height) return;
  const W = svgwrap.clientWidth, H = svgwrap.clientHeight;
  const k = Math.min(1.6, 0.9 * Math.min(W / b.width, H / b.height));
  svg.transition().duration(320).call(zoom.transform, d3.zoomIdentity
    .translate(W / 2 - k * (b.x + b.width / 2), H / 2 - k * (b.y + b.height / 2))
    .scale(k));
}

function tipEdge(ev, e) {
  const t = $("#tip");
  t.style.display = "block";
  t.style.left = Math.min(ev.offsetX + 14, svgwrap.clientWidth - 390) + "px";
  t.style.top = (ev.offsetY + 14) + "px";
  t.innerHTML = "<b>" + escHtml(kindLabel(e.k)) + "</b>  " +
    "<span style='color:#9aa1b1'>jistota " + e.c + "</span><br>" +
    escHtml(e.s) + "<br>&rarr; " + escHtml(e.t);
}

/** Rozbali cesty k primym protejskum uzlu, aby sly obloucky vubec nakreslit. */
function expandNeighbors(id, cap) {
  const nb = new Set();
  for (const e of (out.get(id) || [])) if (S.ego.kinds.has(e.k)) nb.add(e.t);
  for (const e of (inn.get(id) || [])) if (S.ego.kinds.has(e.k)) nb.add(e.s);
  let i = 0;
  for (const t of nb) {
    if (++i > cap) break;
    if (!N.has(t) || !S.apps.has(N.get(t).a)) continue;
    S.expanded.add(t);
    let p = N.get(t).p;
    while (p && N.has(p)) { S.expanded.add(p); p = N.get(p).p; }
  }
  return Math.min(nb.size, cap);
}

function renderRadial() {
  const W = svgwrap.clientWidth, H = svgwrap.clientHeight;
  if (S.arcs === "sel" && S.selected && N.has(S.selected))
    expandNeighbors(S.selected, 150);
  const root = d3.hierarchy(buildTree());
  const radius = Math.max(260, Math.min(W, H) / 2 - 60);
  d3.tree().size([2 * Math.PI, radius])
    .separation((a, b) => (a.parent === b.parent ? 1 : 2) / a.depth)(root);

  g.selectAll("*").remove();
  ensureArrows();
  const gg = g.append("g").attr("transform", `translate(${W / 2},${H / 2})`);

  gg.append("g").selectAll("path").data(root.links()).join("path")
    .attr("class", d => "link" + (isDim(d.target.data.node) ? " dim" : ""))
    .attr("d", d3.linkRadial().angle(d => d.x).radius(d => d.y));

  /* --- skutecne vazby (volani, route, dedicnost...) jako svazane obloucky.
     Strom ukazuje, KDE kod lezi; tyhle obloucky ukazuji, KDO koho vola. --- */
  const byId = new Map(root.descendants().map(d => [d.data.id, d]));
  if (S.arcs !== "off") {
    let arcs = DATA.edges.filter(e => e.k !== "contains" && S.ego.kinds.has(e.k) &&
                                      e.s !== e.t && byId.has(e.s) && byId.has(e.t));
    if (S.arcs === "sel") {
      arcs = S.selected
        ? arcs.filter(e => e.s === S.selected || e.t === S.selected) : [];
    }
    const total = arcs.length;
    if (total > 1500) arcs = arcs.slice(0, 1500);
    const lineR = d3.lineRadial().curve(d3.curveBundle.beta(0.82))
      .radius(d => d.y).angle(d => d.x);
    gg.append("g").selectAll("path").data(arcs).join("path")
      .attr("class", d => "arc" +
        ((S.selected && (d.s === S.selected || d.t === S.selected)) ? " hot" : ""))
      .attr("stroke", d => kindColor(d.k))
      .attr("marker-end", d => arcs.length <= 400 ? "url(#ar-" + d.k + ")" : null)
      .attr("d", d => lineR(byId.get(d.s).path(byId.get(d.t))))
      .style("cursor", "crosshair")
      .on("mousemove", (ev, d) => tipEdge(ev, d))
      .on("mouseleave", hideTip);
    if (total > 1500) console.warn("[codemap] v radialnim pohledu zobrazeno jen " +
      "prvnich 1500 vazeb z " + total + " - zuz filtr druhu vazeb nebo app.");
  }

  const node = gg.append("g").selectAll("g").data(root.descendants().slice(1))
    .join("g")
    .attr("class", d => "node" + (isDim(d.data.node) ? " dim" : "") +
                        (d.data.id === S.selected ? " sel" : ""))
    .attr("transform", d =>
      `rotate(${d.x * 180 / Math.PI - 90}) translate(${d.y},0)`)
    .style("cursor", "pointer")
    .on("click", (ev, d) => {
      ev.stopPropagation();
      S.expanded.has(d.data.id) ? S.expanded.delete(d.data.id)
                                : S.expanded.add(d.data.id);
      S.selected = d.data.id;
      render(); showPanel(d.data.id);
    })
    .on("mousemove", (ev, d) => tip(ev, d.data.node))
    .on("mouseleave", hideTip);

  node.append("path")
    .attr("d", d => d3.symbol(symbolOf(d.data.node ? d.data.node.t : "function"),
                              d.data.node && d.data.node.t === "app" ? 200 : 78)())
    .attr("fill", d => d.data.node ? fillOf(d.data.node) : "#39404f")
    .attr("stroke", d => d.data.node ? APP_COLOR(d.data.node.a) : "#555")
    .attr("stroke-width", 1.8)
    .attr("stroke-dasharray", d => (d.data.node && !d.data.node.w) ? "2 2" : null);

  node.append("text")
    .attr("dy", "0.32em")
    .attr("x", d => d.x < Math.PI === !d.children ? 8 : -8)
    .attr("text-anchor", d => d.x < Math.PI === !d.children ? "start" : "end")
    .attr("transform", d => d.x >= Math.PI ? "rotate(180)" : null)
    .text(d => (d.data._hasHidden ? "+ " : "") + d.data.name);

  status(root.descendants().length - 1);
}

function renderForce() {
  const W = svgwrap.clientWidth, H = svgwrap.clientHeight;
  // ve force pohledu jen moduly a app - jinak by to bylo neprehledne i pomale
  const nodes = DATA.nodes.filter(n => (n.t === "module" || n.t === "app") &&
                                       visible(n)).map(n => ({ ...n }));
  const ids = new Set(nodes.map(n => n.i));
  const links = DATA.edges
    .filter(e => ids.has(e.s) && ids.has(e.t) && e.k !== "contains")
    .map(e => ({ source: e.s, target: e.t, k: e.k }));

  g.selectAll("*").remove();
  ensureArrows();
  const link = g.append("g").selectAll("line").data(links).join("line")
    .attr("class", "link")
    .style("stroke", d => kindColor(d.k))
    .style("stroke-opacity", 0.3)
    .attr("marker-end", d => links.length <= 400 ? "url(#ar-" + d.k + ")" : null)
    .style("cursor", "crosshair")
    .on("mousemove", (ev, d) => tipEdge(ev,
        { s: d.source.i || d.source, t: d.target.i || d.target, k: d.k, c: "-" }))
    .on("mouseleave", hideTip);
  const node = g.append("g").selectAll("g").data(nodes).join("g")
    .style("cursor", "pointer")
    .attr("class", d => "node" + (isDim(d) ? " dim" : ""))
    .on("click", (ev, d) => { S.selected = d.i; showPanel(d.i); markForce(); })
    .on("mousemove", (ev, d) => tip(ev, d))
    .on("mouseleave", hideTip);

  /** Zvyrazni vazby vybraneho modulu, aniz by se prepocitavala simulace. */
  function markForce() {
    const id = S.selected;
    const eid = l => [l.source.i || l.source, l.target.i || l.target];
    if (!id || !ids.has(id)) {
      link.style("stroke-opacity", 0.3).style("stroke-width", null);
      node.classed("dimx", false); return;
    }
    const keep = new Set([id]);
    for (const l of links) {
      const [s, t] = eid(l);
      if (s === id) keep.add(t);
      if (t === id) keep.add(s);
    }
    link.style("stroke-opacity", l => {
      const [s, t] = eid(l); return (s === id || t === id) ? 0.95 : 0.05;
    }).style("stroke-width", l => {
      const [s, t] = eid(l); return (s === id || t === id) ? 2 : 1.1;
    });
    node.classed("dimx", d => !keep.has(d.i));
  }
  setTimeout(markForce, 0);
  node.append("path")
    .attr("d", d => d3.symbol(symbolOf(d.t), d.t === "app" ? 220 : 60)())
    .attr("fill", d => fillOf(d))
    .attr("stroke", d => APP_COLOR(d.a)).attr("stroke-width", 1.6);
  node.append("text").attr("dy", "0.32em").attr("x", 7)
    .text(d => d.n).style("font-size", d => d.t === "app" ? "13px" : "10px");

  d3.forceSimulation(nodes)
    .force("link", d3.forceLink(links).id(d => d.i).distance(42).strength(.25))
    .force("charge", d3.forceManyBody().strength(-120))
    .force("center", d3.forceCenter(W / 2, H / 2))
    .force("collide", d3.forceCollide(14))
    .on("tick", () => {
      link.attr("x1", d => d.source.x).attr("y1", d => d.source.y)
          .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
      node.attr("transform", d => `translate(${d.x},${d.y})`);
    });
  status(nodes.length);
}

/* ================================================================= PROVAZANI
   Ego graf: vlevo ti, kdo uzel volaji, vpravo to, co vola on. Sipky ukazuji
   smer, barva druh vazby. Kliknuti na libovolny uzel prekresli graf kolem nej.
   ========================================================================= */
const EGO_W = 244, EGO_H = 32, EGO_COL = 330, EGO_ROW = 42;

const nodeWeight = id => { const n = N.get(id); return n ? (n.id_ + n.od) : 0; };

/** Vybere okoli stredu do zadane hloubky, s limitem na uroven. */
function buildEgo(centerId) {
  const kinds = S.ego.kinds;
  const level = new Map([[centerId, 0]]);
  const more = new Map();

  const grow = (dir, steps) => {
    let frontier = [centerId];
    for (let d = 1; d <= steps; d++) {
      const cand = new Map();          // id -> nejvyssi jistota hrany
      for (const id of frontier) {
        for (const e of ((dir < 0 ? inn : out).get(id) || [])) {
          if (!kinds.has(e.k)) continue;
          const other = dir < 0 ? e.s : e.t;
          if (level.has(other) || !N.has(other)) continue;
          if (!S.apps.has(N.get(other).a)) continue;   // respektuje filtr app
          if ((cand.get(other) || 0) < e.c) cand.set(other, e.c);
        }
      }
      if (!cand.size) break;
      const ranked = [...cand.entries()].sort((a, b) =>
        (b[1] - a[1]) || (nodeWeight(b[0]) - nodeWeight(a[0])));
      const take = ranked.slice(0, S.ego.cap);
      if (ranked.length > take.length) more.set(dir * d, ranked.length - take.length);
      frontier = take.map(x => x[0]);
      for (const id of frontier) level.set(id, dir * d);
    }
  };
  grow(-1, S.ego.up);
  grow(1, S.ego.down);

  const edges = DATA.edges.filter(e => e.k !== "contains" && kinds.has(e.k) &&
                                       level.has(e.s) && level.has(e.t));
  return { level, edges, more };
}

/** Poradi uzlu ve sloupci - barycentr proti uz umistene sousedni urovni,
    aby se hrany co nejmene krizily. */
function layoutEgo(ego) {
  const byLevel = new Map();
  for (const [id, lv] of ego.level) {
    if (!byLevel.has(lv)) byLevel.set(lv, []);
    byLevel.get(lv).push(id);
  }
  const levels = [...byLevel.keys()].sort((a, b) => Math.abs(a) - Math.abs(b) || a - b);
  const order = new Map();
  for (const lv of levels) {
    const ids = byLevel.get(lv);
    const prev = lv === 0 ? null : order.get(lv < 0 ? lv + 1 : lv - 1);
    if (prev && prev.length) {
      const idx = new Map(prev.map((id, i) => [id, i]));
      const bary = id => {
        const acc = [];
        for (const e of (out.get(id) || [])) if (idx.has(e.t)) acc.push(idx.get(e.t));
        for (const e of (inn.get(id) || [])) if (idx.has(e.s)) acc.push(idx.get(e.s));
        return acc.length ? d3.mean(acc) : 1e6;
      };
      const b = new Map(ids.map(id => [id, bary(id)]));
      ids.sort((x, y) => b.get(x) - b.get(y) ||
                         N.get(x).n.localeCompare(N.get(y).n));
    } else {
      ids.sort((x, y) => N.get(x).n.localeCompare(N.get(y).n));
    }
    order.set(lv, ids);
  }
  return order;
}

function egoPath(a, b) {
  if (!a || !b) return "";
  if (Math.abs(a.x - b.x) < 1) {                       // stejna uroven
    const dx = 54 + Math.abs(a.y - b.y) * 0.16;
    return "M" + (a.x + EGO_W / 2) + "," + a.y +
           "C" + (a.x + EGO_W / 2 + dx) + "," + a.y + " " +
           (b.x + EGO_W / 2 + dx) + "," + b.y + " " +
           (b.x + EGO_W / 2 + 4) + "," + b.y;
  }
  const fwd = b.x > a.x;
  const sx = a.x + (fwd ? EGO_W / 2 : -EGO_W / 2);
  const tx = b.x + (fwd ? -EGO_W / 2 - 4 : EGO_W / 2 + 4);
  const dx = Math.max(46, Math.abs(tx - sx) * 0.45) * (fwd ? 1 : -1);
  return "M" + sx + "," + a.y + "C" + (sx + dx) + "," + a.y + " " +
         (tx - dx) + "," + b.y + " " + tx + "," + b.y;
}

function egoBoxFill(n) {
  for (const f of ["unreachable", "orphan", "dead_vulture"])
    if (n.fl.includes(f)) return String(d3.color(FILL[f]).copy({ opacity: 0.17 }));
  return "#1e222d";
}

/** Presune stred ego grafu (a zapamatuje si predchozi). */
function egoGoto(id) {
  if (!N.has(id)) return;
  if (id === S.selected) { showPanel(id); return; }
  if (S.selected) {
    S.ego.hist = S.ego.hist.filter(x => x !== S.selected);
    S.ego.hist.push(S.selected);
    if (S.ego.hist.length > 10) S.ego.hist.shift();
  }
  S.selected = id;
  renderHist();
  if (S.view === "neigh") { render(); showPanel(id); } else focusNode(id);
}

function renderHist() {
  const box = $("#hist");
  if (!box) return;
  box.innerHTML = "";
  for (const id of [...S.ego.hist].reverse().slice(0, 6)) {
    const s = document.createElement("span");
    s.textContent = "\u2190 " + (N.get(id) ? N.get(id).n : id);
    s.title = id;
    s.onclick = () => egoGoto(id);
    box.appendChild(s);
  }
}

function renderNeighborhood() {
  const centerId = (S.selected && N.has(S.selected)) ? S.selected : S.entry;
  g.selectAll("*").remove();
  ensureArrows();
  $("#egocenter").textContent = centerId || "-";
  if (!centerId || !N.has(centerId)) {
    g.append("text").attr("class", "ego-col").attr("x", 20).attr("y", 30)
      .text("Vyber uzel - hledanim vlevo nebo kliknutim v jinem pohledu.");
    status(0); return;
  }

  const ego = buildEgo(centerId);
  const order = layoutEgo(ego);
  const levels = [...order.keys()].sort((a, b) => a - b);
  const maxRows = Math.max.apply(null, levels.map(lv => order.get(lv).length).concat([1]));

  const xy = new Map();
  for (const lv of levels) {
    const ids = order.get(lv);
    ids.forEach((id, i) => xy.set(id, {
      x: lv * EGO_COL, y: (i - (ids.length - 1) / 2) * EGO_ROW,
    }));
  }

  // zahlavi sloupcu
  const topY = -(maxRows / 2) * EGO_ROW - 26;
  const head = g.append("g");
  for (const lv of levels) {
    head.append("text").attr("class", "ego-col").attr("text-anchor", "middle")
      .attr("x", lv * EGO_COL).attr("y", topY)
      .text(lv === 0 ? "STRED"
            : lv < 0 ? Math.abs(lv) + ". uroven \u2192 volaji ho"
                     : lv + ". uroven \u2192 vola je");
    const hid = ego.more.get(lv);
    if (hid) head.append("text").attr("class", "ego-more").attr("text-anchor", "middle")
      .attr("x", lv * EGO_COL).attr("y", topY + 13)
      .text("+ " + hid + " dalsich skryto (zvys limit)");
  }

  const linkSel = g.append("g").selectAll("path").data(ego.edges).join("path")
    .attr("class", "ego-link")
    .attr("stroke", d => kindColor(d.k))
    .attr("stroke-dasharray", d =>
      ego.level.get(d.t) <= ego.level.get(d.s) ? "5 4" : null)
    .attr("marker-end", d => "url(#ar-" + d.k + ")")
    .attr("d", d => egoPath(xy.get(d.s), xy.get(d.t)))
    .style("cursor", "crosshair")
    .on("mousemove", (ev, d) => tipEdge(ev, d))
    .on("mouseleave", hideTip);

  const nodeSel = g.append("g").selectAll("g").data([...ego.level.keys()]).join("g")
    .attr("class", d => "ego-node" + (d === centerId ? " center" : ""))
    .attr("transform", d => "translate(" + xy.get(d).x + "," + xy.get(d).y + ")")
    .style("cursor", "pointer")
    .on("click", (ev, d) => { ev.stopPropagation(); egoGoto(d); })
    .on("mousemove", (ev, d) => { tip(ev, N.get(d)); mark(d); })
    .on("mouseleave", () => { hideTip(); mark(null); });

  nodeSel.append("rect")
    .attr("x", -EGO_W / 2).attr("y", -EGO_H / 2)
    .attr("width", EGO_W).attr("height", EGO_H).attr("rx", 6)
    .attr("fill", d => egoBoxFill(N.get(d)))
    .attr("stroke", d => d === centerId ? "#5aa9ff" : APP_COLOR(N.get(d).a));

  nodeSel.append("path")
    .attr("transform", "translate(" + (-EGO_W / 2 + 14) + ",0)")
    .attr("d", d => d3.symbol(symbolOf(N.get(d).t), 52)())
    .attr("fill", d => fillOf(N.get(d)));

  nodeSel.append("text").attr("x", -EGO_W / 2 + 26).attr("dy", "-0.15em")
    .text(d => trunc(N.get(d).n, 28));
  nodeSel.append("text").attr("class", "ty").attr("x", -EGO_W / 2 + 26)
    .attr("dy", "1.05em")
    .text(d => N.get(d).t + " \u00b7 " + N.get(d).a +
               (N.get(d).w ? "" : " \u00b7 bez popisku"));

  function mark(id) {
    if (!id) {
      linkSel.classed("dimx", false).classed("hot", false);
      nodeSel.classed("dimx", false);
      return;
    }
    const keep = new Set([id]);
    for (const e of ego.edges) {
      if (e.s === id) keep.add(e.t);
      if (e.t === id) keep.add(e.s);
    }
    linkSel.classed("hot", e => e.s === id || e.t === id)
           .classed("dimx", e => !(e.s === id || e.t === id));
    nodeSel.classed("dimx", d => !keep.has(d));
  }

  // popisky druhu vazeb (krome bezneho "vola") - az nad uzly, aby nemizely
  if (ego.edges.length <= 90) {
    g.append("g").selectAll("text").data(ego.edges.filter(e => e.k !== "calls"))
      .join("text")
      .attr("class", "ego-lbl").attr("text-anchor", "middle")
      .attr("fill", d => kindColor(d.k))
      .style("pointer-events", "none")
      .attr("x", d => {
        const a = xy.get(d.s), b = xy.get(d.t);
        return Math.abs(a.x - b.x) < 1 ? a.x + EGO_W / 2 + 34 : (a.x + b.x) / 2;
      })
      .attr("y", d => {
        const a = xy.get(d.s), b = xy.get(d.t);
        return (a.y + b.y) / 2 - 4;
      })
      .text(d => kindLabel(d.k));
  }

  status(ego.level.size);
  $("#status").textContent += "  |  vazeb v okoli: " + ego.edges.length;
  fitView();
}

/** Pohled po souboru: strom modul -> tridy -> metody s popisky vedle nazvu. */
function renderFileView(onlyFile) {
  svgwrap.classList.add("hidden");
  const box = $("#filetree");
  box.classList.remove("hidden");
  box.innerHTML = "";
  const files = onlyFile ? [onlyFile] :
    [...new Set(DATA.nodes.filter(n => visible(n) && n.t !== "app")
                          .map(n => n.f))].sort();
  let shown = 0;
  for (const f of files.slice(0, 60)) {
    const nodes = DATA.nodes.filter(n => n.f === f && n.t !== "app")
                            .sort((a, b) => a.l - b.l);
    if (!nodes.length) continue;
    const h = document.createElement("div");
    h.className = "f"; h.textContent = f;
    box.appendChild(h);
    for (const n of nodes) {
      if (!visible(n)) continue;
      const depth = (n.i.match(/\./g) || []).length -
                    ((N.get(n.p) || { i: "" }).i.match(/\./g) || []).length;
      const r = document.createElement("div");
      r.className = "r" + (n.fl.includes("unreachable") ? " u" : "");
      const nm = document.createElement("span");
      nm.className = "nm";
      nm.textContent = "  ".repeat(Math.max(0, depth)) + n.n +
                       (n.s ? n.s : "") + "   r." + n.l;
      const ds = document.createElement("span");
      ds.className = "ds";
      ds.textContent = n.w || "-- zatim bez popisku --";
      r.append(nm, ds);
      r.onclick = () => { S.selected = n.i; showPanel(n.i); };
      box.appendChild(r);
      shown++;
    }
  }
  if (files.length > 60)
    box.append(Object.assign(document.createElement("div"),
      { textContent: "... zobrazeno 60 z " + files.length +
        " souboru; zuz filtr nebo pouzij hledani." }));
  status(shown);
}

function isDim(n) {
  if (!n) return false;
  return S.reach.size > 0 && !S.reach.has(n.i);
}
function recomputeReach() {
  S.reach = S.entry ? reachFrom(S.entry) : new Map();
  if (S.entry) {
    S.expanded = new Set();
    let p = S.entry;
    while (p) { S.expanded.add(p); p = N.get(p) && N.get(p).p; }
    for (const n of DATA.nodes) if (n.t === "app") S.expanded.add(n.i);
  }
}

function status(count) {
  const reached = S.reach.size;
  $("#status").textContent =
    "zobrazeno " + count + " uzlu | dosazitelnych z entry pointu: " + reached +
    " / " + DATA.nodes.length + " | popsano " +
    DATA.nodes.filter(n => n.w).length + " (" +
    Math.round(100 * DATA.nodes.filter(n => n.w).length / DATA.nodes.length) + " %)";
}

/* ------------------------------------------------------------------ tooltip */
function tip(ev, n) {
  if (!n) return;
  const t = $("#tip");
  t.style.display = "block";
  t.style.left = Math.min(ev.offsetX + 14, svgwrap.clientWidth - 390) + "px";
  t.style.top = (ev.offsetY + 14) + "px";
  t.innerHTML = "<b></b><br><i></i><br><span></span>";
  t.querySelector("b").textContent = n.i;
  t.querySelector("i").textContent = n.t + " | " + n.f + ":" + n.l;
  t.querySelector("span").textContent = n.w || "zatim bez popisku";
}
function hideTip() { $("#tip").style.display = "none"; }

/* ------------------------------------------------------------------ panel */
function showPanel(id) {
  const n = N.get(id);
  const p = $("#panel");
  if (!n) { p.innerHTML = "<h3>?</h3>"; return; }
  const esc = s => (s == null ? "" : String(s));
  p.innerHTML = "";
  const h = document.createElement("h3"); h.textContent = n.n; p.appendChild(h);
  const sub = document.createElement("div"); sub.className = "sub";
  sub.textContent = n.t + "  |  app " + n.a + "  |  " + n.f + ":" + n.l +
                    (n.e ? "-" + n.e : "");
  p.appendChild(sub);

  const btn = document.createElement("button");
  btn.className = "pbtn";
  btn.textContent = "\u25C9  Zobrazit provazani graficky";
  btn.onclick = () => {
    if (S.view !== "neigh") { S.view = "neigh"; $("#view").value = "neigh"; }
    egoGoto(id);
    if (S.selected === id) { render(); }
  };
  p.appendChild(btn);

  const sec = (title, build) => {
    const s = document.createElement("section");
    const k = document.createElement("div"); k.className = "k";
    k.textContent = title; s.appendChild(k);
    build(s); p.appendChild(s);
  };

  sec("popisek", s => {
    if (!n.w) {
      const d = document.createElement("div");
      d.textContent = "zatim bez popisku - `python run.py resume`";
      d.style.color = "var(--dim)";
      s.appendChild(d);
      return;
    }
    const w = document.createElement("div"); w.textContent = n.w; s.appendChild(w);
    if (n.y) {
      const y = document.createElement("div");
      y.style.cssText = "margin-top:6px;color:var(--dim)";
      y.textContent = n.y; s.appendChild(y);
    }
    if (n.no) {
      const o = document.createElement("div");
      o.style.cssText = "margin-top:6px;color:#d8b45a";
      o.textContent = n.no; s.appendChild(o);
    }
    const b = document.createElement("span");
    b.className = "badge " + (n.cf || "");
    b.textContent = n.cf === "template" ? "sablona" : "confidence: " + n.cf;
    b.style.marginTop = "8px";
    s.appendChild(document.createElement("br")); s.appendChild(b);
  });

  if (n.s || (n.dec && n.dec.length)) sec("signatura", s => {
    const d = document.createElement("div");
    d.style.fontFamily = "ui-monospace,Consolas,monospace";
    d.textContent = n.n + esc(n.s);
    s.appendChild(d);
    for (const dec of (n.dec || [])) {
      const b = document.createElement("span");
      b.className = "badge"; b.textContent = "@" + dec; s.appendChild(b);
    }
  });

  if (n.fl.length) sec("slepa mista", s => {
    for (const f of n.fl) {
      const b = document.createElement("span");
      b.className = "badge flag"; b.textContent = f; s.appendChild(b);
    }
  });

  sec("metriky", s => {
    const rows = [["slozitost (radon CC)", n.cx], ["radku", n.loc],
                  ["hran dovnitr", n.id_], ["hran ven", n.od],
                  ["komunita", n.c],
                  ["hloubka od entry pointu", n.dep == null ? "-" : n.dep],
                  ["entry point", n.ep ? "ano" : "ne"]];
    for (const [k, v] of rows) {
      const d = document.createElement("div");
      d.style.cssText = "display:flex;justify-content:space-between";
      d.innerHTML = "<span></span><b></b>";
      d.querySelector("span").textContent = k;
      d.querySelector("b").textContent = v;
      s.appendChild(d);
    }
  });

  if (n.doc) sec("docstring", s => {
    const d = document.createElement("pre");
    d.style.cssText = "white-space:pre-wrap;color:var(--dim);margin:0;font-size:11px";
    d.textContent = n.doc; s.appendChild(d);
  });

  const cl = (inn.get(id) || []).filter(e => FLOW.has(e.k));
  const ce = (out.get(id) || []).filter(e => FLOW.has(e.k));
  if (cl.length) sec("volaji ji (" + cl.length + ")", s => {
    for (const e of cl.slice(0, 40)) s.appendChild(jump(e.s, e.k));
  });
  if (ce.length) sec("vola (" + ce.length + ")", s => {
    for (const e of ce.slice(0, 40)) s.appendChild(jump(e.t, e.k));
  });
}

function jump(id, kind) {
  const a = document.createElement("a");
  a.className = "jump"; a.textContent = id + "  [" + kind + "]";
  a.onclick = () => focusNode(id);
  return a;
}

/* ------------------------------------------------------------------ export */
$("#svgexp").onclick = () => {
  const el = svgwrap.querySelector("svg");
  if (!el) return alert("Pohled po souboru neni SVG - prepni na graf.");
  const clone = el.cloneNode(true);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("style", "background:#0f1117");
  const s = new XMLSerializer().serializeToString(clone);
  const url = URL.createObjectURL(new Blob([s], { type: "image/svg+xml" }));
  const a = document.createElement("a");
  a.href = url; a.download = "codemap.svg"; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};

/* ------------------------------------------------------------------ start */
$("#view").onchange = e => {
  S.view = e.target.value;
  $("#egoctl").classList.toggle("on", S.view === "neigh");
  if (S.view === "file") renderFileView(null); else render();
};
$("#arcs").onchange = e => {
  S.arcs = e.target.value;
  if (S.view === "radial") render();
};
const egoSlider = (sel, key) => {
  $(sel).oninput = e => {
    S.ego[key] = +e.target.value;
    $(sel + "val").textContent = S.ego[key];
    if (S.view === "neigh") render();
  };
};
egoSlider("#egoup", "up");
egoSlider("#egodown", "down");
egoSlider("#egocap", "cap");
$("#depth").oninput = e => {
  S.depth = +e.target.value; $("#depthval").textContent = S.depth;
  if (S.entry) {
    S.expanded = new Set();
    let p = S.entry;
    while (p) { S.expanded.add(p); p = N.get(p) && N.get(p).p; }
    for (const n of DATA.nodes) if (n.t === "app") S.expanded.add(n.i);
    // rozbal do zvolene hloubky od entry pointu
    for (const [id, d] of S.reach) if (d < S.depth) S.expanded.add(id);
  }
  render();
};
initEntry(); initFlags(); initApps(); initLegend(); initSearch(); initKinds();
recomputeReach();
render();
showPanel(S.entry);
window.addEventListener("resize", () => { if (S.view !== "file") render(); });
</script>
</body>
</html>
"""


def main():
    OUT.mkdir(exist_ok=True)
    graph = json.loads((DATA / "graph.json").read_text(encoding="utf-8"))
    dpath = DATA / "descriptions.json"
    desc = json.loads(dpath.read_text(encoding="utf-8")) if dpath.exists() else {}

    payload = slim(graph, desc)
    d3src = d3_source()
    html = HTML
    html = html.replace("__APPNAME__", Path(graph["meta"]["app_path"]).name)
    html = html.replace("__DATA__", json.dumps(payload, ensure_ascii=False,
                                               separators=(",", ":")))
    if d3src:
        html = html.replace("__D3__", d3src)
    else:
        html = html.replace("<script>__D3__</script>",
                            '<script src="%s"></script>' % D3_URL)

    target = OUT / "codemap.html"
    target.write_text(html, encoding="utf-8")
    described = sum(1 for n in payload["nodes"] if n["w"])
    print("[html] %s (%.1f MB), %d uzlu, %d hran, popsano %d (%.1f %%)"
          % (target, target.stat().st_size / 1e6, len(payload["nodes"]),
             len(payload["edges"]), described,
             100.0 * described / max(len(payload["nodes"]), 1)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
