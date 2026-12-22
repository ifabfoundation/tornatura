# Verifica dei report dei bollettini: controlli deterministici, obblighi copiati alla lettera, esito visibile

2026-12-22 · Vito Palmisano, con Claude · stato: **adottata**

## Contesto

La revisione dell'articolo su Tornatura (JIPM, dicembre 2026) ha messo in evidenza tre debolezze
del servizio `bollettini`, tutte confermate sul codice e sui dati:

- **la verifica del report la faceva lo stesso modello che lo scrive** (gpt-4o-mini), e il suo
  esito finiva solo in una riga di log. Se falliva, il report usciva senza segnali, e la pagina
  dell'app non diceva né che il testo è generato da un modello né da dove viene;
- **la strategia di lotta obbligatoria contro lo scafoideo** (sequenza dei trattamenti, finestra,
  sostanze ammesse) mancava dai report della vite. Le cause sono due. Il modello la ometteva anche
  quando era nel testo ricevuto. La sezione generale «LOTTA OBBLIGATORIA CONTRO FLAVESCENZA
  DORATA», che sta fuori dal blocco VITE, finiva invece dentro il chunk «REVOCA», senza coltura, e
  non arrivava a nessun report;
- **Docling perde i trattini** codificati con un glifo speciale: «30-79%» diventa «3079%» ed
  «Emilia-Romagna» diventa «EmiliaRomagna». I numeri fusi finivano nei report.

Il lavoro è stato fatto e misurato in `esperimenti/rag-colture` (`docs/miglioramenti_2026-12.md`,
`test/`).

## Decisione

1. **Le misure obbligatorie le scrive il codice, non il modello.** Dopo la verifica, la sezione
   «Difesa obbligatoria e scadenze» dei report dell'Emilia-Romagna è sostituita dal testo del
   bollettino copiato alla lettera (`colture.extract_obbligatori` / `inject_obbligatori`). È lo
   stesso schema già usato per le tabelle di monitoraggio della Campania. La sezione «LOTTA
   OBBLIGATORIA CONTRO FLAVESCENZA DORATA» diventa una sezione trasversale attribuita alla VITE
   (`process_bollettini.CROSS_CUTTING_SECTIONS`).
2. **Ogni report passa controlli deterministici prima della pubblicazione** (`modules/grounding.py`).
   Il codice confronta il report con il testo che il modello ha ricevuto: numeri assenti dalla
   fonte, nomi assenti, quota dei numeri della fonte riportati, misure obbligatorie riportate per
   intero. L'esito, insieme a quello della verifica del modello (che ora riprova una volta), si
   salva in `<report>.verifica.json`: `verificato`, `con_avvisi` o `non_verificato`. L'API lo
   espone (`verification`, `source_url`, `generated_by_ai`), e la pagina del bollettino mostra
   l'etichetta «Generato con intelligenza artificiale», il link alla pagina ufficiale dei
   bollettini e lo stato. Se il report non è verificato, la pagina mostra un avviso che manda al
   bollettino.
3. **Conversione:** Docling resta il convertitore. Il testo di **anydoc** (`firecrawl-anydoc`,
   locale) serve solo come riferimento per rimettere i trattini (`modules/conversione.py`). Una
   forma fusa si corregge solo se anydoc ha la forma col trattino e non anche quella fusa.

## Alternative

- **anydoc come convertitore principale**: è 10–30 volte più veloce e conserva i trattini, ma sulle
  pagine a più colonne mescola l'ordine del testo (titoli dentro celle di tabella, colture perse:
  5 su 8 bollettini di prova). Inoltre rifiuta l'intero PDF se una sola pagina non ha testo.
  Scartato.
- **pypdfium2** come riferimento per i trattini (già nel lock, lo usa `fenologia/testo.py`):
  recupera i trattini a fine riga, ma non gli intervalli che contano («941%», «3079%», «97100%»
  restano fusi) e ha creato una forma sbagliata. Scartato (`esperimenti/rag-colture/test/conversione/prova_pdfium.py`).
- **Classificatore di entailment (NLI)**: andrebbe validato a parte su testi agronomici in
  italiano. Rimandato.
- **Citazioni obbligatorie dei passaggi**: si introducono insieme a un eventuale recupero per
  similarità (fonti meno strutturate). Rimandate.
- **Nascondere i report non verificati**: si è scelto di mostrarli con un avviso. Le misure
  obbligatorie sono comunque copiate dal codice, e un errore di rete non rende il testo sbagliato.

## Cuciture

- `src/python/bollettini`: `modules/colture.py`, `modules/process_bollettini.py`, nuovi
  `modules/grounding.py` e `modules/conversione.py`, `api.py` (tre campi in più nella risposta di
  `/culture/{culture}/location`, nessun campo tolto), `verifiche/` (test di regressione e fixture
  pubbliche).
- `3rdparty/python/bollettini-requirements.txt` + lock: `firecrawl-anydoc`, `pypdf`.
- `src/typescript/web`: `services/model-api.ts` (tipo) e `features/fields/pages/field-model-bollettini.tsx`.
- **Il core non si tocca.**

## Verifica

- `python -m bollettini.verifiche.regressione` (da `src/python`): 11/11. I test coprono la
  sezione obbligatoria attribuita alla vite, il blocco omesso nel report di giugno (bocciato prima
  e promosso dopo), la tabella inventata, i trattini, le parole sillabate da non toccare, la
  verifica fallita e un giro completo della pipeline che scrive il `.verifica.json`.
- Prima/dopo sugli ultimi bollettini delle 11 aree (74 report scritti dal modello,
  `esperimenti/rag-colture/test/rigenerazione/`):
  - report con errore grave da 9 a 2;
  - report senza segnalazioni da 45 a 65;
  - misure obbligatorie complete in 6 report della vite su 6 (prima 0).
- Web: `npm run build` in `src/typescript/web`.

## Conseguenze

- Per avere l'esito accanto a tutti i report va fatta una **rigenerazione completa** dopo il
  rilascio. I report vecchi non hanno il file e risultano `non_disponibile`, quindi la pagina non
  mostra nessuno stato.
- Due immagini da rilasciare: `bollettini` (minor: nuove dipendenze e campi API) e `web`.
- La conversione chiama anche anydoc: pochi secondi in più a bollettino.
