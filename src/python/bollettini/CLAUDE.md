# RAG Colture (bollettini) — Sistema di Produzione

Componente del monorepo **tornatura** (`src/python/bollettini`) che estrae informazioni per coltura
dai bollettini fitosanitari e genera report (Markdown + HTML).
Regioni: **Emilia-Romagna** (API REST Plone) e **Campania** (scraping HTML).

Principio guida: **estrazione fedele** — riportare TUTTO il crop-specifico della fonte, senza perdere
dati e senza inventarne. Dettaglio tecnico completo: `REPORT.md`. Storico modifiche: `CHANGELOG.md`.

## Architettura (aggiornata 2026-06)
- **Storage: SQLite** (`modules/chunk_store.py`, `ChunkStore`, file `data/chunks.db`). **Niente
  ChromaDB, niente embedding**: il retrieval è **match esatto sui metadati** (una coltura = un chunk).
  `ChunkStore` ritorna la stessa forma di `ChromaDB.get()` per compatibilità coi consumatori.
- **Due system prompt dedicati per regione** (`SYSTEM_PROMPT` ER quantitativo/regolatorio,
  `SYSTEM_PROMPT_CAMPANIA` qualitativo) + **pass di verifica/revisione** indipendente (anti-perdita +
  anti-allucinazione). I due prompt **non vanno ri-unificati** (un prompt unico, su Campania, induce
  numeri inventati).
- **Campania**: tabella di monitoraggio **iniettata deterministicamente** dal codice
  (`extract_campania_monitoring`/`inject_monitoring`), non scritta dall'LLM; coda istituzionale rimossa
  (`strip_campania_appendix`). **ER**: deroghe filtrate per-voce (`filter_deroghe_per_voce`).
- Conversione PDF con **Docling, OCR disattivato** (`do_ocr=False`). Generazione `gpt-4o-mini`
  (`temperature=0`).

## Struttura del package
```
src/python/bollettini/
├── api.py            # FastAPI: report per lat/lng (geopandas + shapefiles); /v1/bollettini/...
├── scheduler.py      # APScheduler: esegue la pipeline ogni giorno (08:00 Europe/Rome)
├── run_pipeline.py   # Orchestratore: download → process → query (exit 0/1/2)
├── paths.py          # Path runtime: BOLLETTINI_RUNTIME_DIR → DATA_DIR/OUTPUT_DIR/SHAPEFILE_DIR
├── modules/
│   ├── config.py             # REGIONI + COLTURE (ER 5, Campania 17)
│   ├── chunk_store.py        # ChunkStore SQLite (no embedding)
│   ├── downloaders/base.py   # BaseDownloader (astratto)
│   ├── download_bollettini.py# Downloader Emilia-Romagna (API Plone)
│   ├── download_campania.py  # Downloader Campania (scraping HTML, usa beautifulsoup4)
│   ├── process_bollettini.py # PDF → Markdown (Docling) → chunk → SQLite
│   └── colture.py            # Retrieval + generazione LLM → report MD/HTML (+ history/)
├── shapefiles/       # province_italia.shp (usato), province_emilia_romagna.shp
├── BUILD             # target Pants (pex_binary: scheduler, api)
└── data/             # runtime, NON in git: chunks.db, input_bollettini/, cache/, output_bollettini/
```

## Dati runtime e path (`paths.py`)
Tutto deriva da `RUNTIME_DIR` (env `BOLLETTINI_RUNTIME_DIR`, default = cartella del package):
`DATA_DIR = RUNTIME_DIR/data`, `OUTPUT_DIR = DATA_DIR/output_bollettini`, `chunks.db` in `DATA_DIR`,
`SHAPEFILE_DIR = <package>/shapefiles`. In Docker il volume è `/data/bollettini`. `data/**` è
in `.gitignore` (artefatti runtime, non versionati).

## Esecuzione
**Produzione (Docker/AWS):** l'immagine `src/docker/bollettini` avvia lo **scheduler**
(`--run-now` all'avvio, poi giornaliero) e l'**API**. Build via Pants (`pex_binary` `scheduler`/`api`).

**Pipeline (CLI, per sviluppo):**
```bash
python -m bollettini.run_pipeline                 # tutte le regioni, solo bollettini nuovi
python -m bollettini.run_pipeline --regione campania
python -m bollettini.run_pipeline --force         # ignora cache, rigenera tutto
python -m bollettini.run_pipeline --query-only    # solo generazione dai chunk esistenti
```
Exit code: `0` nuovi dati · `1` niente di nuovo · `2` errore.

**API:**
```
GET /v1/bollettini/culture/{coltura}/location?lat=<lat>&lng=<lng>
GET /v1/bollettini/health
GET /v1/bollettini/fenologia?lat=<lat>&lng=<lng>&date=<AAAA-MM-GG>
```
Restituisce il report della coltura per la provincia che contiene il punto. Copre **Emilia-Romagna
e Campania** (usa `province_italia.shp`).

## Fenologia (dal 2026-09-25, `modules/fenologia/`)
Fase fenologica di ogni coltura ER dai bollettini, **senza LLM**, con intervallo BBCH:
`GET /v1/bollettini/fenologia?lat&lng&date`. Archivio `data/fenologia.sqlite`, costruito dal passo
2b di `run_pipeline.py` (a mano: `python -m bollettini.modules.fenologia.archivio [--forza]`).
Prima di toccare regole, dizionario o docling: `python -m bollettini.modules.fenologia.verifica
<cartella PDF>` deve dire 630/630 e 5142/5142. Trappole:
- **pypdfium2 arriva con docling**, non e' un requisito diretto (import con `# pants: no-infer-dep`,
  motivo nel `BUILD` del modulo): non rigenerare il lock solo per dichiararlo.
- **Revisioni di Word visibili nei PDF** (testo cancellato ancora stampato e barrato): Docling e
  Poppler lo leggono insieme al nuovo. `testo.py` lo toglie dalla geometria (linea sottile dello
  stesso colore a meta' riga). Vale anche per i chunk dei report: il bollettino 6 del 18/03/2026
  di Bologna e Ferrara ne e' pieno.
- **Trattino a fine riga**: Docling e Poppler lo tolgono ("pre-seminasemina"); pdfium lo segna con
  `\x02` e unisce le righe: va rimesso il trattino e la riga va spezzata.
- Le regole sono verificate sul 2026: `fasi_al` usa solo i bollettini dell'anno richiesto.
- Le finestre di suscettibilita' di un organismo NON stanno qui: stanno in `landscape`
  (`data/pests/<codice>/meta.json`). Qui solo lo stadio della coltura.

## Regioni e colture
- **Emilia-Romagna (6):** VITE, PERO, PESCO, MELO, MAIS, BARBABIETOLA.
  MELO aggiunto il 2026-08-25: i chunk erano gia' nello store (`parent_coltura='MELO'`, header
  `## MELO` negli ultimi bollettini delle 6 province), quindi non serve ri-processare i PDF.
- **Campania (17):** VITE, OLIVO, PESCO, AGRUMI, ACTINIDIA, NOCCIOLO, NOCE, CIPOLLA, POMODORO,
  FRAGOLA, CASTAGNO, CILIEGIO, MELO, PERO, PATATA, SUSINO, ALBICOCCO.

## Dipendenze (Pants)
Dichiarate in `3rdparty/python/bollettini-requirements.txt` (resolve `bollettini`, lockfile
`bollettini.lock`). Principali: `docling`, `openai`, `markdown`, `requests`, `fastapi`, `uvicorn`,
`geopandas`, `shapely`, `APScheduler`, `python-dotenv`, `firecrawl-anydoc` e `pypdf` (dal 12/2026, ripristino dei trattini). **Rimossi** `chromadb` e `sentence-transformers`.
Dopo modifiche alle dipendenze: `pants generate-lockfiles --resolve=bollettini` (Linux/CI).
> Nota: `download_campania.py` usa `beautifulsoup4`, dichiarata in `3rdparty/python/bollettini-requirements.txt` e nel `BUILD` (vedi CHANGELOG).

## Note operative
1. Solo l'**ultimo bollettino per provincia** viene rigenerato; i precedenti vanno in `history/`.
2. Le colture fuori stagione producono report statici "Nessuna informazione…" (nessuna chiamata LLM).
3. Per prompt completi, validazione, integrazione e costi: `REPORT.md`. Modifiche recenti: `CHANGELOG.md`.
4. **Verifica dei report (dal 12/2026)**: accanto a ogni report c'è `<report>.verifica.json`
   (stato `verificato` | `con_avvisi` | `non_verificato` | `nessuna_informazione`). Lo legge l'API
   e lo mostra la pagina del bollettino. `move_to_history` lo sposta insieme a `.md` e `.html`.
   Decisione: `docs/decisioni/2026-12_verifica-report-bollettini.md`.
5. **Test di regressione** senza LLM né rete: `python -m bollettini.verifiche.regressione` da
   `src/python`. Vanno rilanciati dopo ogni modifica a segmentazione, prompt o controlli.

## Trappole
- **Docling perde i trattini** codificati con un glifo speciale: «30-79%» diventa «3079%» ed
  «Emilia-Romagna» diventa «EmiliaRomagna». Li rimette `modules/conversione.py` con il testo di
  anydoc. Non usare anydoc come convertitore: sulle pagine a più colonne mescola l'ordine del
  testo. Non basta nemmeno pypdfium2, che recupera solo i trattini a fine riga.
- **Le sezioni normative fuori dai blocchi coltura** («LOTTA OBBLIGATORIA CONTRO FLAVESCENZA
  DORATA», fra REVOCA e COLTURE ARBOREE) vanno dichiarate in `CROSS_CUTTING_SECTIONS`, altrimenti
  finiscono nel chunk precedente e non arrivano a nessun report. I controlli in `grounding.py`
  **non** lo rilevano, perché confrontano il report col testo che il modello ha ricevuto: se
  compare una sezione nuova di questo tipo, aggiungerla lì e scrivere un test.
- **Le misure obbligatorie non le scrive l'LLM**: `inject_obbligatori` sostituisce la sezione
  «Difesa obbligatoria e scadenze» col testo del bollettino. Un prompt che chieda al modello di
  «riportarle meglio» non serve, e il testo copiato verrebbe comunque sovrascritto.
