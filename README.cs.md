# codemap

**[English](README.md) · Čeština**

**Zadáš cestu k adresáři s Python projektem a dostaneš interaktivní mapu jeho kódu.**

Jeden HTML soubor, který se otevře dvojklikem — bez serveru, bez sítě, bez
instalace čehokoli u příjemce. Ukazuje, kde kód leží, kdo koho volá, k čemu
každá funkce slouží a kde jsou slepá místa.

```
python run.py install
python run.py init C:/cesta/k/projektu
python run.py all
python run.py serve
```

---

## K čemu to je

Přijdeš k cizímu (nebo vlastnímu půl roku starému) projektu o statisících řádků
a nevíš, kde začít. codemap ti na to odpoví třemi věcmi:

1. **Kde co je** — strom `app → modul → třída → metoda`, obarvený podle app.
2. **Co s čím souvisí** — graf volání, URL routy, signály, tasky, dědičnost, FK.
3. **K čemu to slouží** — jednovětý popisek u každé funkce, včetně toho, *proč*
   existuje a kdo ji volá. Popisky píše LLM nad kódem a kontextem z grafu.

Navrch dostaneš **seznam slepých míst**: co je nedosažitelné z žádného vstupního
bodu, co nikdo nevolá, kde je složitost přes práh a kudy vede tolik cest, že je
každá změna riskantní.

---

## Co uvidíš

### Radiální strom + provázání

Strom ukazuje, **kde** kód leží. Modré obloučky ukazují, **kdo koho volá** —
svázané přes společné předky, takže je vidět tok napříč app. Boční panel drží
popisek, signaturu, metriky a klikatelný seznam volajících a volaných.

![Radiální strom s vazbami vybraného uzlu](docs/img/01-radialni-strom.jpg)

### Provázání — okolí jednoho uzlu

Vybraná funkce je uprostřed, **vlevo ti, kdo ji volají**, **vpravo to, co volá
ona**. Šipky ukazují směr, barva druh vazby, přerušovaná čára zpětnou vazbu.
Klik na libovolný uzel graf překreslí kolem něj.

![Okolí uzlu se šipkami](docs/img/02-provazani.jpg)

### Pohled po souboru

Celý projekt jako čitelný seznam `soubor → třídy → metody` s popiskem vedle
každého názvu. Červeně jsou uzly, na které se nedá dostat z žádného vstupního bodu.

![Pohled po souboru s popisky](docs/img/03-pohled-po-souboru.jpg)

*(Snímky jsou z mapy Django projektu se 100 000 řádky a 3 646 uzly, 100 % popsáno.)*

---

## Jak to funguje

| fáze | co dělá | čím |
|---|---|---|
| 0 orientace | najde app/balíčky, vstupní body, stack, nápadnosti | `ast` + filesystem |
| 2 analýza | složitost, mrtvý kód, graf volání | radon, vulture, pyan3, code2flow |
| 3 graf | jednotný graf uzlů a hran, slepá místa, komunity | networkx |
| 4 popisky | `what` / `why` / `notes` ke každému uzlu | LLM (dvě cesty, viz níže) |
| 5 mapa | `output/codemap.html` | D3 v7, vše inline |
| 6 předání | `ARCHITECTURE.md`, `BLIND_SPOTS.md`, `COVERAGE.md` | |

**Analyzovaný projekt se pouze čte.** Nikdy se do něj nezapisuje a nikdy se
nespouští jeho kód — všechno je statická analýza přes `ast`. `run.py init` navíc
zapíše do `.claude/settings.local.json` zámek, který zápis zakáže i agentovi.

### Kontrola úplnosti

`check_coverage.py` projde projekt **nezávisle** přes `ast` a porovná počet
definic v kódu s počtem uzlů v grafu. Když se to nerovná, řekne to. Na obou
testovacích projektech vychází odchylka **0,00 %** — mapa tedy nic nevynechává.

---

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

Jeden nástroj obslouží libovolně mnoho projektů vedle sebe a **v gitu nástroje
nikdy neskončí ani řádka analyzovaného kódu**.

Výběr prostoru: `--ws <jméno>`, proměnná `CODEMAP_WS`, jinak naposledy použitý.
`python run.py list` vypíše všechny.

---

## Fáze 4 — popisky

Graf řekne, *co na co ukazuje*. Popisky říkají, *k čemu to je*. Jsou dvě cesty
a liší se o řád v ceně.

### a) Přímo přes API — doporučeno

Jeden soubor = jeden request. Kontext neroste, protože žádná konverzace není.

```
python run.py estimate                     # kolik to bude stát; nic se nevolá
python run.py describe-api --batch         # Batch API, -50 %
python run.py describe-api --batch-collect
python run.py describe-api --pass2         # druhý průchod na nejisté uzly
python run.py merge && python run.py build
```

Potřebuje `ANTHROPIC_API_KEY` (nebo přihlášený profil). Výchozí model
`claude-opus-5`, přepíná se `--model claude-sonnet-5`.

Naměřeno na Django projektu se 100 000 řádky a 3 646 uzly:

| | tokenů | Sonnet 5 | + Batch API |
|---|---:|---:|---:|
| přes agenta se sadou nástrojů | 302 534 458 | $144–165 | — |
| `describe-api` | **3 263 696** | **$17,25** | **$8,62** |

Rozdíl nedělá úloha, ale režie. Agentní harness posílá ~36 000 tokenů systémového
promptu při **každém** volání a kontext sezení roste s každým přečteným souborem —
u nejdražší dávky z 36 k na 226 k tokenů napříč 77 kroky. Popisování ale není
agentická úloha; je to hromadná transformace `soubor → JSON`, kterou graf plně
specifikuje.

**Jak se drží kvalita, když model nemůže grepovat**

1. Dostane deterministicky to, co by hledal — volající, volané, flagy, složitost,
   druh vstupního bodu. Vše z grafu, ne z odhadu.
2. Soubory jdou v **topologickém pořadí** (kondenzace komponent silné souvislosti),
   takže při popisu volajícího už existují popisky volaných a vkládají se do promptu.
3. **Strukturovaný výstup** — JSON je platný vždy, odpadá kolečko zápis + opravy.
4. `--pass2` pustí druhý průchod jen na uzly s `medium`/`low` confidence.
5. Soubory nad ~14 k tokenů se dělí po definicích první úrovně, ne po řádcích.

### b) Subagentem v Claude Code

```
python run.py describe                # co zbývá
python run.py describe-brief <BATCH>  # zadání pro agenta (uzly + zdroják)
python run.py verify <BATCH>          # kontrola
```

Zadání se vygeneruje do `workspaces/<jméno>/docs/AGENT_BRIEF.md`. Brief obsahuje
i zdrojáky, takže agent nemusí soubory číst zvlášť.

---

## Ovládání mapy

- **Pohledy**: radiální strom od vstupního bodu / force-directed po app /
  provázání — okolí uzlu / pohled po souboru.
- **Vstupní bod**: přepínač se seskupenými kategoriemi. Dosažitelnost se počítá
  v prohlížeči, takže funguje pro libovolný uzel.
- **Filtry**: podle app, podle slepých míst, jen nepopsané.
- **Druhy vazeb**: `volá`, `URL route`, `odkazuje`, `importuje`, `dědí`, `admin`,
  `FK`, `task`, `signal`, `middleware` — dají se vypínat.
- **Tvar** = typ uzlu, **barva okraje** = app, **barva výplně** = slepé místo,
  **čárkovaný okraj** = zatím bez popisku.
- **Export** aktuálního pohledu do SVG.

### Slepá místa

| flag | co znamená |
|---|---|
| `unreachable` | nedosažitelné z žádného vstupního bodu |
| `orphan` | žádná hrana dovnitř ani ven |
| `dead_vulture` | vulture to označil za nepoužité |
| `god_node` | stupeň v horních 2 % — tudy vede všechno |
| `high_complexity` | cyklomatická složitost ≥ 15 |
| `cross_app_tangle` | modul má hrany do ≥ 4 jiných app |
| `orphan_model` | Django model bez FK a bez použití ve view |
| `low_confidence_edges` | statická analýza si u vazeb není jistá |

---

## Na čem to funguje

Testováno na dvou koncích spektra:

| projekt | výsledek | úplnost |
|---|---|---|
| Django, 398 souborů, 98 746 řádků, 15 app | 3 588 uzlů, 12 506 hran, 817 vstupních bodů | 0,00 % |
| plain Python bez balíčků, 20 souborů, 6 540 řádků | 199 uzlů, 568 hran, 38 vstupních bodů | 0,00 % |

Django pozná podle `INSTALLED_APPS` a rozdělí kód po app. Když settings nenajde,
bere balíčky první úrovně; když projekt balíčky nemá, seskupí podle adresářů.

Mimo Django se vstupní body hledají obecně: `if __name__ == "__main__"` (a hlavně
to, **co se pod ním volá**), `[project.scripts]` a `[tool.poetry.scripts]`,
`@click.command` / `@app.command`, `@app.get` / `@app.route` (Flask, FastAPI).
Bez toho by byl u ne-Django projektu celý kód označený jako nedosažitelný.

Stack se **detekuje**, nepředpokládá — z `pyproject.toml` / `requirements.txt` /
`Pipfile` a z reálných importů v AST.

## Požadavky

Python 3.11+. Nic dalšího — `run.py install` si založí vlastní `.venv` a nikdy
nesáhne do prostředí analyzovaného projektu.

## Známá omezení

- `code2flow` na některém kódu padá (`AssertionError` v jeho parseru) — pak se
  přeskočí a graf stojí na vlastním AST extraktoru a pyan3.
- Bez `graphviz` (`dot`) se přeskočí rendery `.dot`; mapa to nepotřebuje.
- Hrany `calls` rozlišené podle jména jsou heuristika. Uzly, kde si tím extraktor
  není jistý, dostanou flag `low_confidence_edges`.
- Popisky jsou interpretace, ne fakt. Každý nese `confidence` a nejasné případy
  jsou označené `unclear_purpose`.
- **Rozhraní a generované dokumenty jsou česky.** Kód, přepínače CLI
  a anglický README jsou anglicky; popisky v mapě nikoliv.

## Licence

MIT — viz [LICENSE](LICENSE).
