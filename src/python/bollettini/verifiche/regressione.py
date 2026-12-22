#!/usr/bin/env python3
"""
Test di regressione della pipeline dei bollettini: niente LLM, niente rete.

Ogni test fissa un errore trovato davvero (dicembre 2026, revisione JIPM) perche' non torni.
Le fixture sono bollettini pubblici convertiti (fixtures/):
  ER_B18_BOFE.docling.md   n. 18 del 10/06/2026 di Bologna e Ferrara (Docling)
  ER_B18_BOFE.anydoc.md    lo stesso convertito con anydoc (riferimento per i trattini)
  ER_B23_MO.docling.md     n. 23 del 14/07/2026 di Modena (Docling)
  ER_B18_BOFE.report_VITE_giugno.md  report vite generato a giugno, PRIMA delle correzioni

USO   python -m bollettini.verifiche.regressione        (da src/python, con le dipendenze del
      servizio; o pytest, se installato). Nessuna chiamata di rete, nessuna scrittura in data/.
"""
import sys
import traceback
from pathlib import Path

from bollettini.modules.colture import (ColtureQueryProcessor,
                                        extract_obbligatori,
                                        inject_obbligatori)
from bollettini.modules.conversione import ripara_trattini
from bollettini.modules.grounding import controlla, esito_complessivo
from bollettini.modules.process_bollettini import create_chunks_from_markdown

QUI = Path(__file__).resolve().parent

FIX = QUI / "fixtures"
_PROC = ColtureQueryProcessor("emilia_romagna")


def _chunks(nome_fixture, doc_name):
    return create_chunks_from_markdown(
        (FIX / nome_fixture).read_text(encoding="utf-8"), doc_name
    )


def _recupero(chunks, coltura):
    res = {
        "documents": [c["content"] for c in chunks],
        "metadatas": [c["metadata"] for c in chunks],
    }
    return _PROC._retrieve_coltura_chunks(res, coltura)


def _fonte(chunks):
    return "".join(
        f"\n--- [{c['metadata']['section_title']}] ---\n{c['content']}" for c in chunks
    )


BOFE = (
    "ER_B18_BOFE.docling.md",
    "Bollettino 18 del 10 giugno 2026 di Bologna e Ferrara.pdf",
)
MO = ("ER_B23_MO.docling.md", "Bollettino 23 del 14 luglio 2026 Modena.pdf")


# --------------------------------------------------------------------------- segmentazione


def test_lotta_obbligatoria_e_una_sezione_della_vite():
    """Prima: la sezione finiva nel chunk REVOCA, senza coltura (referee 2, commento 1)."""
    for fx in (BOFE, MO):
        ch = _chunks(*fx)
        lotta = [
            c
            for c in ch
            if c["metadata"]["section_title"].upper().startswith("LOTTA OBBLIGATORIA")
        ]
        assert len(lotta) == 1, fx
        assert lotta[0]["metadata"]["applies_to"] == "VITE", fx
        revoca = [
            c for c in ch if c["metadata"]["section_title"].upper().startswith("REVOCA")
        ]
        assert not any("LOTTA OBBLIGATORIA" in c["content"].upper() for c in revoca), fx


def test_recupero_vite_riceve_la_lotta_obbligatoria_e_il_pero_no():
    ch = _chunks(*BOFE)
    titoli_vite = [
        c["metadata"]["section_title"].upper() for c in _recupero(ch, "VITE")
    ]
    titoli_pero = [
        c["metadata"]["section_title"].upper() for c in _recupero(ch, "PERO")
    ]
    assert any(t.startswith("LOTTA OBBLIGATORIA") for t in titoli_vite)
    assert not any(t.startswith("LOTTA OBBLIGATORIA") for t in titoli_pero)


# --------------------------------------------------------------------------- misure obbligatorie


def test_estrazione_contiene_sequenza_finestra_e_sostanze():
    """Il blocco che il report di giugno ometteva: sequenza, finestra, sostanze ammesse."""
    testo = "\n".join(extract_obbligatori(_recupero(_chunks(*BOFE), "VITE")))
    for atteso in (
        "dal 3 al 13 giugno 2026",
        "acetamiprid",
        "flupiradifurone",
        "piretroidi",
        "equivalenti ad 1 solo trattamento obbligatorio",
        "Determinazione n. 9818",
    ):
        assert atteso in testo, atteso


def test_report_di_giugno_bocciato_e_report_corretto_promosso():
    vite = _recupero(_chunks(*BOFE), "VITE")
    fonte, blocchi = _fonte(vite), extract_obbligatori(vite)
    prima = (FIX / "ER_B18_BOFE.report_VITE_giugno.md").read_text(encoding="utf-8")
    c_prima = controlla(fonte, prima, blocchi)
    assert c_prima["paragrafi_obbligo_omessi"] and c_prima["obblighi_non_integrali"]
    dopo = inject_obbligatori(prima, blocchi)
    c_dopo = controlla(fonte, dopo, blocchi)
    assert (
        not c_dopo["paragrafi_obbligo_omessi"] and not c_dopo["obblighi_non_integrali"]
    )
    assert "Testo del bollettino riportato integralmente" in dopo


def test_iniezione_crea_la_sezione_se_manca():
    rep = "## Stato della coltura\nFioritura.\n\n## Pratiche agronomiche\nSfalciare."
    out = inject_obbligatori(
        rep, ["## Tempistica\nPrimo trattamento entro il 18 giugno."]
    )
    assert out.index("## Difesa obbligatoria") < out.index("## Pratiche agronomiche")
    assert "entro il 18 giugno" in out


# --------------------------------------------------------------------------- controlli

FONTE = """## VITE
Peronospora: Zoxamide (Max 4) o Cyazofamide. Tra Folpet e Dithianon Max 12 interventi.
## Tempistica dei trattamenti obbligatori
Primo trattamento obbligatorio tra il 10 e il 20 giugno con Acetamiprid.
"""
GIUSTO = """## Avversita' e difesa
**Peronospora:** Zoxamide (Max 4) o Cyazofamide. Tra Folpet e Dithianon Max 12 interventi.
## Difesa obbligatoria e scadenze
Primo trattamento obbligatorio tra il 10 e il 20 giugno con Acetamiprid.
"""


def test_controlli_trovano_gli_errori_inseriti():
    assert (
        esito_complessivo(controlla(FONTE, GIUSTO), {"esito": "nessuna_discrepanza"})
        == "verificato"
    )
    assert controlla(FONTE, GIUSTO.replace("Max 4", "Max 6"))["numeri_non_supportati"]
    assert controlla(FONTE, GIUSTO.replace("o Cyazofamide", "o Mandipropamid"))[
        "nomi_non_supportati"
    ]
    assert controlla(FONTE, GIUSTO.split("## Difesa obbligatoria")[0])[
        "paragrafi_obbligo_omessi"
    ]
    assert controlla(FONTE, GIUSTO.replace("tra il 10 e il 20", "entro il 1020"))[
        "numeri_non_supportati"
    ]


def test_tabella_inventata_viene_segnalata():
    """Il report del pomodoro di Salerno (10/06/2026) conteneva una tabella d'esempio inventata."""
    rep = (
        GIUSTO
        + "\n| N | Codice | Varieta |\n|---|---|---|\n| 1 | 123456 | Cuore di Bue |\n"
    )
    c = controlla(FONTE, rep)
    assert {"123456"} <= {x["numero"] for x in c["numeri_non_supportati"]}
    assert esito_complessivo(c, {"esito": "nessuna_discrepanza"}) == "con_avvisi"


def test_verifica_llm_non_riuscita_rende_il_report_non_verificato():
    """Prima un fallimento della verifica pubblicava il report senza segnali (referee 2, commento 8)."""
    assert (
        esito_complessivo(controlla(FONTE, GIUSTO), {"esito": "non_riuscita"})
        == "non_verificato"
    )


# --------------------------------------------------------------------------- conversione


def test_trattini_ripristinati_sul_bollettino_vero():
    md = (FIX / "ER_B18_BOFE.docling.md").read_text(encoding="utf-8")
    rif = (FIX / "ER_B18_BOFE.anydoc.md").read_text(encoding="utf-8")
    assert "941%" in md and "EmiliaRomagna" in md  # il difetto di Docling
    nuovo, _ = ripara_trattini(md, rif)
    assert "941%" not in nuovo and "9-41%" in nuovo
    assert "EmiliaRomagna" not in nuovo and "Emilia-Romagna" in nuovo
    ch_prima = sorted(
        c["metadata"]["section_title"] for c in create_chunks_from_markdown(md, BOFE[1])
    )
    ch_dopo = sorted(
        c["metadata"]["section_title"]
        for c in create_chunks_from_markdown(nuovo, BOFE[1])
    )
    assert ch_prima == ch_dopo  # la segmentazione non cambia


def test_trattini_non_toccano_sillabazioni_ne_numeri_veri():
    rif = "Si consiglia di consi- derare il 2026 e l'intervallo 20-26 giorni."
    md = "Si consiglia di considerare il 2026 e l'intervallo 2026 giorni."
    nuovo, _ = ripara_trattini(md, rif)
    assert "considerare" in nuovo  # sillabazione a fine riga: non si tocca
    assert nuovo.count("2026") == 2  # "2026" esiste anche attaccato: non si tocca
    nuovo, _ = ripara_trattini(
        "Ovideposizioni 3079% a Forli", "Ovideposizioni 30- 79% a Forli"
    )
    assert "30-79%" in nuovo


# --------------------------------------------------------------------------- pipeline intera


def test_pipeline_scrive_esito_accanto_al_report():
    """Generazione completa con l'LLM sostituito da risposte fisse: il report contiene il testo
    obbligatorio alla lettera e accanto c'e' <report>.verifica.json con lo stato."""
    import json
    import tempfile

    import bollettini.modules.colture as mc

    proc = ColtureQueryProcessor("emilia_romagna")
    proc._openai_client = object()
    proc._mark_processed = lambda *a, **k: None  # non toccare la cache vera
    risposta = (FIX / "ER_B18_BOFE.report_VITE_giugno.md").read_text(encoding="utf-8")
    proc._chat = lambda system, user, json_mode=False: (
        '{"mancanti": [], "errati": []}' if json_mode else risposta
    )
    ch = _chunks(*BOFE)
    res = {
        "documents": [c["content"] for c in ch],
        "metadatas": [c["metadata"] for c in ch],
    }
    boll = {
        "doc_name": BOFE[1],
        "province": "Bologna,Ferrara",
        "numero_bollettino": "18",
        "data": "2026-06-10",
        "regione": "emilia_romagna",
    }
    vecchio = mc.OUTPUT_DIR
    with tempfile.TemporaryDirectory() as tmp:
        mc.OUTPUT_DIR = Path(tmp)
        try:
            md = proc.process_bollettino_coltura(boll, "VITE", res)
            esito = json.loads(
                md.with_suffix(".verifica.json").read_text(encoding="utf-8")
            )
            testo = md.read_text(encoding="utf-8")
        finally:
            mc.OUTPUT_DIR = vecchio
    assert "Testo del bollettino riportato integralmente" in testo
    assert esito["verifica_llm"]["esito"] == "nessuna_discrepanza"
    assert esito["stato"] in ("verificato", "con_avvisi")
    assert esito["controlli"]["obblighi_non_integrali"] == []
    assert esito["controlli"]["paragrafi_obbligo_omessi"] == []


# --------------------------------------------------------------------------- esecuzione

if __name__ == "__main__":
    test = [
        (n, f)
        for n, f in sorted(globals().items())
        if n.startswith("test_") and callable(f)
    ]
    falliti = 0
    for nome, f in test:
        try:
            f()
            print(f"OK   {nome}")
        except Exception:  # noqa: BLE001
            falliti += 1
            print(f"NO   {nome}\n{traceback.format_exc()}")
    print(f"\n{len(test) - falliti}/{len(test)} test superati")
    sys.exit(1 if falliti else 0)
