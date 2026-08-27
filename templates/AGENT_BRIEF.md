<!-- Sablona. run.py init doplni cesty a ulozi do <workspace>/docs/AGENT_BRIEF.md -->
# Zadani pro subagenta `app-mapper`

Adresar nastroje (odtud se spousti): `{{TOOL}}`
Analyzovany projekt (**POUZE KE CTENI**): `{{PROJECT}}`

Dostal jsi id davky, napr. `orders-03`. Vsude nize `<BATCH>` = to id,
`<APP>` = cast pred pomlckou.

## 1. Brief

```
python run.py describe-brief <BATCH> --ws {{NAME}}
```

Vypise pro kazdy soubor davky vsechny jeho uzly: id, typ, radky, signaturu,
dekoratory, flagy, kdo je vola, co volaji, jestli jsou entry point, a jestli uz
maji sablonovy popisek - **a rovnou cely zdrojovy kod souboru** s cislovanymi
radky.

Brief tedy obsahuje vse, co potrebujes. **Nepouzivej `Read` ani `Grep` na soubory
davky** - kod uz mas. Kazdy takovy krok stoji cely dosavadni kontext znovu; v
minulem behu to delalo pres polovinu ceny.

## 2. Tvrda pravidla

- Projekt **pouze ctes**. Nikdy do `{{PROJECT}}` nezapisuj, neupravuj, nemaz -
  ani `__pycache__`, ani `.gitignore`.
- Zapisujes **vyhradne** do `{{WORKSPACE}}/data/descriptions/<APP>/<BATCH>.json`.
  Posledni davka app navic do `{{WORKSPACE}}/docs/apps/<APP>.md`. Nic jineho nevytvarej.
- **Nespoustej kod aplikace** - zadne `manage.py`, zadne importy jejich modulu,
  zadne testy. Vse je cteni zdrojaku.
- Zdrojovy kod neposilej nikam ven.

## 3. Postup

Pracuj **soubor po souboru**:

1. Zdrojak mas v briefu - necti ho znovu.
2. Popis vsechny jeho uzly v poradi: modul -> tridy -> metody -> volne funkce ->
   vnorene funkce.
3. **Uloz JSON hned po dokonceni souboru** (klic = id uzlu presne jak je v briefu).
   Necekej na konec davky - beh se muze kdykoliv prerusit na limitu.
4. Neopoustej soubor, dokud kazdy jeho uzel z briefu nema popisek.

Uzly oznacene `[SABLONA-over]` uz popisek maji - **jen je over proti kodu**.
Kdyz sablona sedi, do sveho JSONu je **nekopiruj**. Kdyz lze, prepis ji a pridej
`"overridden_template": true`.

## 4. Tvar popisku

Kazdy uzel ma tri pole, cesky:

- **`what`** - 1 veta, max ~25 slov, vecne: co dela a s cim pracuje.
  Priklad: `"Nacita nezaplacene objednavky starsi nez 30 dni a vraci je jako queryset."`
  Nikdy nezacinej "Tato funkce...".
- **`why`** - 1 kratka veta: proc existuje / kdo ji vola / v jakem toku.
  Vychazej z `volaji ji` a `dosazitelne z` v briefu.
  Kdyz nema volajiciho a neni entry point, napis to explicitne
  (`"Nikdo ji nevola - kandidat na mrtvy kod."`).
- **`notes`** - volitelne: vedlejsi efekty (zapis do DB, HTTP volani, cache, e-mail),
  vyjimky, TODO/FIXME v tele, podezrele veci. Kdyz nic, prazdny retezec `""`.

Ke kazdemu `confidence`: `"high"` | `"medium"` | `"low"`.
`low` = pridej `"flags": ["unclear_purpose"]` a do `notes` napis, co **konkretne**
je nejasne.

### Co NENI mrtvy kod, i kdyz to graf ukaze bez volajiciho

- funkce dekorovane `register.filter` / `register.simple_tag` /
  `register.inclusion_tag` - vola je Django template engine ze sablon `.html`;
- `Command.handle` - vola `manage.py`;
- `@router.get/post/...` (django-ninja) - vola HTTP vrstva;
- `@receiver` handlery - vola signal;
- tridy registrovane v adminu (`@admin.register`, `register_snippet`);
- metody Django tride, ktere vola framework (`get_queryset`, `save_model`,
  `clean`, `get_context_data`, `form_valid`, ...);
- tridy v `AGENT_REGISTRY` a podobnych mapach - vazou se pres retezcovy klic.

V takovem pripade do `why` napis, **kdo je ve skutecnosti vola**.

### Format souboru

```json
{
  "orders.services.sync.fetch_unpaid": {
    "what": "...",
    "why": "...",
    "notes": "",
    "confidence": "high",
    "flags": []
  }
}
```

## 5. Kontrola pred koncem

```
python run.py verify <BATCH> --ws {{NAME}}
```

Vypise id, ktera chybi. **Doplnuj a spousej znovu, dokud nehlasi `OK`.**
Teprve pak skonci.

Kdyz rekne `POSLEDNI DAVKA APP`, napis navic `{{WORKSPACE}}/docs/apps/<APP>.md`:

- ucel app (3 vety),
- entry pointy,
- klicove modely,
- klicove sluzby,
- zavislosti na jinych app,
- top 10 slepych mist s `soubor:radek`,
- otevrene otazky - veci, kterym nikdo v davkach nerozumel (vycti z `low`
  confidence napric `{{WORKSPACE}}/data/descriptions/<APP>/*.json`).

## 5b. Setrnost ke kontextu

Kazde volani nastroje posila cely dosavadni kontext znovu. Proto:

- **Zadne `Read` ani `Grep`** na soubory davky - jsou v briefu.
- `Bash` pouzij jen na `batch_brief.py` na zacatku a `verify_batch.py` na konci.
  Zadne jednorazove `python -c` dotazy do `data/` - co potrebujes, je v briefu.
- JSON piš **jednim `Write` na soubor**, ne `Write` + serie `Edit`u.
  V minulem behu bylo 79 `Edit`u navic a kazdy nesl svuj obsah v kontextu.

## 6. Navratova hodnota

Vrat orchestratorovi presne 5 radku:

1. id davky
2. pocet popsanych uzlu / pocet ocekavanych
3. pocet `low` confidence
4. pocet prepsanych sablon
5. 3 nejdulezitejsi zjisteni o kodu v teto davce
