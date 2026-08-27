# codemap

Zadáš cestu k adresáři s Python projektem a dostaneš **interaktivní mapu kódu**:
graf volání, popisky ke každé funkci a vyznačená slepá místa (mrtvý kód,
nedosažitelné uzly, uzly, přes které vede všechno).

Výstup je **jeden HTML soubor**, který se otevře dvojklikem — bez serveru,
bez sítě, bez instalace čehokoli u příjemce.

```
python run.py init C:/cesta/k/projektu
python run.py all
python run.py serve
```

## Co to dělá

| fáze | co vznikne |
|---|---|
| 0 orientace | `docs/ORIENTATION.md` — apps/balíčky, entry pointy, stack, nápadnosti |
| 2 analýza | radon (složitost), vulture (mrtvý kód), pyan3 a code2flow (graf volání) |
| 3 graf | jednotný graf uzlů a hran + rozdělení na dávky + šablonové popisky |
| 4 popisky | `what` / `why` / `notes` ke každému uzlu — dvě cesty, viz níže |
| 5 mapa | `output/codemap.html` |
| 6 předání | `ARCHITECTURE.md`, `BLIND_SPOTS.md`, `COVERAGE.md`, `MORNING_REPORT.md` |

**Analyzovaný projekt se pouze čte.** Nikdy se do něj nezapisuje a nikdy se
nespouští jeho kód — všechno je statická analýza přes `ast`. `run.py init`
navíc zapíše do `.claude/settings.local.json` zámek, který zápis do projektu
zakáže i agentovi.

## Nástroj a analýza jsou oddělené

```
codemap/                     ← tenhle repozitář, jen se z něj čte
├── run.py
├── scripts/
├── templates/
├── vendor/d3.v7.min.js
└── workspaces/              ← v .gitignore
    ├── muj-projekt/
    │   ├── codemap.toml
    │   ├── data/            zrcadlo zdrojáků, graf, popisky
    │   ├── docs/
    │   └── output/codemap.html
    └── jiny-projekt/
```

Jeden nástroj tedy zvládne libovolně mnoho projektů vedle sebe a **v gitu
nástroje nikdy neskončí ani řádka cizího kódu**.

Výběr pracovního prostoru: `--ws <jméno>`, proměnná `CODEMAP_WS`, jinak naposledy
použitý. `python run.py list` vypíše všechny.

## Instalace

```
git clone <repo> codemap && cd codemap
python run.py install
```

Potřebuje Python 3.11+. Nic dalšího — `install` si založí vlastní `.venv`
a nikdy nesáhne do prostředí analyzovaného projektu.

## Fáze 4 — popisky

Graf sám o sobě řekne, *co na co ukazuje*. Popisky říkají, *k čemu to je*.
Jsou dvě cesty a liší se o řád v ceně.

### a) Přímo přes API — levné (doporučeno)

Jeden soubor = jeden request. Kontext neroste, protože žádná konverzace není.

```
python run.py estimate                 # kolik to bude stát; nic se nevolá
python run.py describe-api --batch     # Batch API, -50 %
python run.py describe-api --batch-collect
python run.py describe-api --pass2     # druhý průchod na nejisté uzly
python run.py merge && python run.py build
```

Potřebuje `ANTHROPIC_API_KEY` (nebo přihlášený profil `ant auth login`).
Výchozí model je `claude-opus-5`, přepíná se `--model claude-sonnet-5`.

Naměřeno na Django projektu se 100 000 řádky a 3 646 uzly:

| | tokenů | Sonnet 5 | + Batch API |
|---|---:|---:|---:|
| přes subagenty | 302 534 458 | $144–165 | — |
| `describe-api` | **3 263 696** | **$17,25** | **$8,62** |

Rozdíl nedělá úloha, ale režie: agentní harness posílá ~36 000 tokenů systémového
promptu při **každém** volání a kontext sezení roste s každým přečteným souborem.

**Jak se drží kvalita, když model nemůže grepovat**

1. Dostane deterministicky to, co by hledal — volající, volané, flagy,
   složitost, druh entry pointu. Vše z grafu, ne z odhadu.
2. Soubory jdou v **topologickém pořadí**, takže při popisu volajícího už
   existují popisky volaných a vkládají se do promptu.
3. **Strukturovaný výstup** — JSON je platný vždy.
4. `--pass2` pustí druhý průchod jen na uzly s `medium`/`low` confidence.
5. Soubory nad ~14 k tokenů se dělí po definicích první úrovně, ne po řádcích.

### b) Subagentem v Claude Code

```
python run.py describe                     # co zbývá
python run.py describe-brief <BATCH>       # zadání pro agenta (uzly + zdroják)
python run.py verify <BATCH>               # kontrola
```

Zadání pro agenta se vygeneruje do `workspaces/<jméno>/docs/AGENT_BRIEF.md`.
Brief obsahuje i zdrojáky, takže agent nemusí soubory číst zvlášť.

## Ovládání mapy

- **Pohledy**: radiální strom od entry pointu / force-directed po app /
  **provázání — okolí uzlu** / pohled po souboru.
- **Provázání**: vybraný uzel uprostřed, vlevo kdo ho volá, vpravo co volá on.
  Šipky ukazují směr, barva druh vazby. Klik na uzel graf překreslí kolem něj.
- **Obloučky v radiálním pohledu**: strom ukazuje, *kde* kód leží; svázané
  obloučky *kdo koho volá*.
- **Slepá místa**: `unreachable`, `orphan`, `dead_vulture`, `god_node`,
  `high_complexity`, `cross_app_tangle`, `orphan_model`, `undocumented`.
- **Export** aktuálního pohledu do SVG.

## Na čem to funguje

Testováno na dvou koncích spektra:

| projekt | výsledek |
|---|---|
| Django, 398 souborů, 98 746 řádků, 15 app | 3 646 uzlů, 12 907 hran, odchylka 0,00 % |
| plain Python, 20 souborů, 6 540 řádků, bez balíčků | 196 uzlů, odchylka 0,00 % |

Django rozpozná podle `INSTALLED_APPS` a rozdělí kód po app. Když settings
nenajde, bere balíčky první úrovně; když projekt balíčky nemá, seskupí podle
adresářů. Django-specifické hrany (`route`, `signal`, `task`, `admin`, `fk`)
se u ne-Django projektů prostě nenajdou a graf stojí na importech a voláních.

Stack se **detekuje**, nepředpokládá — z `pyproject.toml` / `requirements.txt` /
`Pipfile` a z reálných importů v AST.

## Kontrola úplnosti

`check_coverage.py` projde projekt nezávisle přes `ast` a porovná počet definic
v kódu s počtem uzlů v grafu. Když se to nerovná, řekne to. Na obou testovacích
projektech vychází odchylka **0,00 %**.

## Známá omezení

- `code2flow` na některém kódu padá (`AssertionError` v jeho parseru) — pak se
  přeskočí a graf stojí na vlastním AST extraktoru a pyan3.
- Bez `graphviz` (`dot`) se přeskočí rendery `.dot` souborů; mapa to nepotřebuje.
- Hrany `calls` rozlišené podle jména jsou heuristika. Uzly, kde si tím extraktor
  není jistý, dostanou flag `low_confidence_edges`.
- Popisky jsou interpretace, ne fakt. Každý nese `confidence` a nejasné případy
  jsou označené `unclear_purpose`.
