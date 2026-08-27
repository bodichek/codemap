# codemap

**English · [Čeština](README.cs.md)**

**Point it at a directory with a Python project and get an interactive map of its code.**

A single HTML file you open by double-clicking — no server, no network, nothing to
install on the recipient's side. It shows where the code lives, who calls whom,
what each function is for, and where the blind spots are.

```
python run.py install
python run.py init /path/to/project
python run.py all
python run.py serve
```

---

## What it's for

You arrive at someone else's project — or your own from six months ago — with
hundreds of thousands of lines and no idea where to start. codemap answers three
questions:

1. **Where things are** — an `app → module → class → method` tree, coloured by app.
2. **What connects to what** — call graph, URL routes, signals, background tasks,
   inheritance, foreign keys.
3. **What it's for** — a one-sentence description on every function, including
   *why* it exists and who calls it. Descriptions are written by an LLM from the
   source plus the graph context.

On top of that you get a **list of blind spots**: what is unreachable from any
entry point, what nobody calls, where complexity crosses the threshold, and which
nodes carry so much traffic that any change there is risky.

---

## What you get

### Radial tree with call arcs

The tree shows **where** the code lives. The blue arcs show **who calls whom** —
bundled through common ancestors, so the flow across apps stays readable. The side
panel holds the description, signature, metrics, and a clickable list of callers
and callees.

![Radial tree with the selected node's connections](docs/img/01-radialni-strom.jpg)

### Neighbourhood of a single node

The selected function sits in the middle, **callers on the left**, **callees on
the right**. Arrows show direction, colour shows the kind of relation, a dashed
line means a back edge. Clicking any node re-centres the graph on it.

![Node neighbourhood with directed arrows](docs/img/02-provazani.jpg)

### File view

The whole project as a readable `file → classes → methods` list with the
description next to each name. Red marks nodes unreachable from any entry point.

![File view with descriptions](docs/img/03-pohled-po-souboru.jpg)

*(Screenshots come from a Django project of 100,000 lines and 3,646 nodes,
100% described. The interface is in Czech — see Known limitations.)*

---

## How it works

| phase | what it does | using |
|---|---|---|
| 0 orient | finds apps/packages, entry points, stack, oddities | `ast` + filesystem |
| 2 analyse | complexity, dead code, call graph | radon, vulture, pyan3, code2flow |
| 3 graph | one unified graph, blind spots, communities | networkx |
| 4 describe | `what` / `why` / `notes` per node | LLM (two routes, see below) |
| 5 map | `output/codemap.html` | D3 v7, everything inlined |
| 6 handover | `ARCHITECTURE.md`, `BLIND_SPOTS.md`, `COVERAGE.md` | |

**The analysed project is only ever read.** Nothing is written to it and its code
is never executed — everything is static analysis through `ast`. `run.py init`
additionally writes a lock into `.claude/settings.local.json` that forbids writes
even to an agent.

### Completeness check

`check_coverage.py` walks the project **independently** through `ast` and compares
the number of definitions in the code against the number of nodes in the graph.
If they differ, it says so. On both test projects the deviation is **0.00%** — the
map leaves nothing out.

---

## Tool and analysis are separate

```
codemap/                     ← this repository, only ever read from
├── run.py
├── scripts/
├── templates/
├── vendor/d3.v7.min.js
└── workspaces/              ← gitignored
    ├── my-project/
    │   ├── codemap.toml
    │   ├── data/            source mirror, graph, descriptions
    │   ├── docs/
    │   └── output/codemap.html
    └── other-project/
```

One installation handles any number of projects side by side, and **not a single
line of analysed code ever ends up in the tool's git history**.

Choosing a workspace: `--ws <name>`, the `CODEMAP_WS` variable, or the last one
used. `python run.py list` shows them all.

---

## Phase 4 — descriptions

The graph tells you *what points at what*. Descriptions tell you *what it's for*.
There are two routes and they differ by an order of magnitude in cost.

### a) Straight through the API — recommended

One file, one request. Context never grows, because there is no conversation.

```
python run.py estimate                     # what it will cost; calls nothing
python run.py describe-api --batch         # Batch API, -50%
python run.py describe-api --batch-collect
python run.py describe-api --pass2         # second pass over uncertain nodes
python run.py merge && python run.py build
```

Needs `ANTHROPIC_API_KEY` (or a logged-in profile). Default model is
`claude-opus-5`; switch with `--model claude-sonnet-5`.

Measured on a Django project of 100,000 lines and 3,646 nodes:

| | tokens | Sonnet 5 | + Batch API |
|---|---:|---:|---:|
| through an agent with a tool set | 302,534,458 | $144–165 | — |
| `describe-api` | **3,263,696** | **$17.25** | **$8.62** |

The difference is not the task, it's the overhead. An agent harness re-sends
~36,000 tokens of system prompt on **every** call, and the session context grows
with every file read — on the most expensive batch, from 36k to 226k tokens across
77 steps. But describing code is not an agentic task; it is a bulk
`file → JSON` transformation that the graph already fully specifies.

**How quality holds up without the model being able to grep**

1. It is handed deterministically what it would have gone looking for — callers,
   callees, flags, complexity, entry-point kind. All from the graph, not guessed.
2. Files are processed in **topological order** (condensation of strongly
   connected components), so when describing a caller the callees are already
   described and their descriptions go into the prompt.
3. **Structured output** — the JSON is always valid, which removes the
   write-then-fix loop.
4. `--pass2` runs a second pass over `medium`/`low` confidence nodes only.
5. Files over ~14k tokens are split along top-level definitions, not by line count.

### b) Through a subagent in Claude Code

```
python run.py describe                # what is left
python run.py describe-brief <BATCH>  # brief for the agent (nodes + source)
python run.py verify <BATCH>          # check
```

The brief is generated into `workspaces/<name>/docs/AGENT_BRIEF.md` and includes
the source, so the agent doesn't have to read files separately.

---

## Using the map

- **Views**: radial tree from an entry point / force-directed by app /
  node neighbourhood / file view.
- **Entry point**: a picker grouped by category. Reachability is computed in the
  browser, so it works for any node.
- **Filters**: by app, by blind spot, undescribed only.
- **Relation kinds**: `calls`, `route`, `ref`, `imports`, `inherits`, `admin`,
  `fk`, `task`, `signal`, `middleware` — each can be toggled off.
- **Shape** = node type, **border colour** = app, **fill colour** = blind spot,
  **dashed border** = not described yet.
- **Export** the current view to SVG.

### Blind spots

| flag | meaning |
|---|---|
| `unreachable` | not reachable from any entry point |
| `orphan` | no edge in or out |
| `dead_vulture` | vulture flagged it as unused |
| `god_node` | degree in the top 2% — everything flows through it |
| `high_complexity` | cyclomatic complexity ≥ 15 |
| `cross_app_tangle` | module has edges into ≥ 4 other apps |
| `orphan_model` | Django model with no FK and no use in a view |
| `low_confidence_edges` | static analysis is unsure about the edges |

---

## What it runs on

Tested at both ends of the spectrum:

| project | result | completeness |
|---|---|---|
| Django, 398 files, 98,746 lines, 15 apps | 3,588 nodes, 12,506 edges, 817 entry points | 0.00% |
| plain Python, no packages, 20 files, 6,540 lines | 199 nodes, 568 edges, 38 entry points | 0.00% |

Django is recognised through `INSTALLED_APPS` and the code is split per app. If no
settings are found, top-level packages are used; if the project has no packages,
grouping falls back to directories.

Outside Django, entry points are found generically: `if __name__ == "__main__"`
(and, more importantly, **whatever it calls**), `[project.scripts]` and
`[tool.poetry.scripts]`, `@click.command` / `@app.command`, `@app.get` /
`@app.route` (Flask, FastAPI). Without those, a non-Django project would have all
of its code marked unreachable.

The stack is **detected, not assumed** — from `pyproject.toml` /
`requirements.txt` / `Pipfile` and from the actual imports in the AST.

## Requirements

Python 3.11+. Nothing else — `run.py install` creates its own `.venv` and never
touches the analysed project's environment.

## Known limitations

- `code2flow` crashes on some code (`AssertionError` in its parser) — it is then
  skipped and the graph rests on the built-in AST extractor and pyan3.
- Without `graphviz` (`dot`), `.dot` rendering is skipped; the map doesn't need it.
- `calls` edges resolved by name are a heuristic. Nodes where the extractor is
  unsure get the `low_confidence_edges` flag.
- Descriptions are interpretation, not fact. Each carries a `confidence` and
  unclear cases are tagged `unclear_purpose`.
- **The interface and the generated documents are in Czech.** The code, CLI flags
  and this README are in English; the map's labels and the LLM-written
  descriptions are not.

## License

MIT — see [LICENSE](LICENSE).
