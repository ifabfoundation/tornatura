"""
Ripristino dei trattini persi da Docling, usando il testo di anydoc come riferimento.

PERCHE' (confronto del 21/12/2026, test/conversione/)
    Docling ricostruisce bene la struttura dei bollettini (titoli, sezioni, tabelle), da cui
    dipende la segmentazione per coltura, ma perde i trattini: "30-79%" diventa "3079%",
    "9-41%" diventa "941%", "Emilia-Romagna" diventa "EmiliaRomagna". Nel PDF quei trattini
    sono un glifo che anche pdftotext salta. Quei numeri fusi finivano nei report.

    anydoc (firecrawl-anydoc, locale) conserva i trattini ed e' 10-30 volte piu' veloce, ma
    sulle pagine a piu' colonne rimescola il testo (titoli dentro celle di tabella, colonne
    mescolate: perse sezioni intere e colture), e rifiuta l'intero PDF se una pagina non ha
    testo. Non puo' sostituire Docling.

    Quindi: Docling resta il convertitore; anydoc serve solo come dizionario delle forme col
    trattino. Una forma fusa di Docling ("3079%") si corregge nella forma di anydoc ("30-79%")
    solo se:
      - in anydoc compare la forma col trattino con le stesse cifre/lettere, e
      - in anydoc NON compare anche la forma fusa (altrimenti e' scritta davvero attaccata).
    Se anydoc fallisce, il testo di Docling resta com'e' (come prima di questa modifica).
    L'OCR "hosted" di anydoc (servizio esterno) NON si usa.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

# intervallo numerico col trattino, eventualmente spezzato a fine riga: "30-79", "30- 79", "9 - 41"
_RANGE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s?-\s?(\d+(?:[.,]\d+)?)(?![\w])")
# parola composta col trattino: "Emilia-Romagna", "Forlì-Cesena", "pre-impianto".
# Solo trattino SENZA spazio: "consi- derare" e' una sillabazione a fine riga, e "correggere"
# il "considerare" di Docling in "consi-derare" sarebbe un errore.
_COMPOSTA = re.compile(r"(?<![\w-])([A-Za-zÀ-ÿ]{3,})-([A-Za-zÀ-ÿ]{2,})(?![\w-])")


def testo_anydoc(pdf: Path) -> str | None:
    """Testo di anydoc, anche quando una pagina non ha testo (si salta pagina per pagina)."""
    try:
        import anydoc
    except ImportError:
        log.warning("anydoc non installato: trattini non ripristinati")
        return None
    try:
        return anydoc.to_markdown(str(pdf))
    except anydoc.NeedsOcrError:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning(f"{pdf.name}: anydoc fallito ({e!r}); trattini non ripristinati")
        return None
    # una o piu' pagine senza testo: pagina per pagina, saltando quelle
    import tempfile

    from pypdf import PdfReader, PdfWriter

    parti = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, page in enumerate(PdfReader(str(pdf)).pages, start=1):
            w = PdfWriter()
            w.add_page(page)
            p = Path(tmp) / f"p{i}.pdf"
            with open(p, "wb") as fh:
                w.write(fh)
            try:
                parti.append(anydoc.to_markdown(str(p)))
            except Exception:  # noqa: BLE001  (pagina senza testo o illeggibile)
                continue
    return "\n\n".join(parti)


def mappa_trattini(rif: str) -> dict[str, str]:
    """Dal testo di riferimento: forma fusa -> forma col trattino (normalizzata senza spazi)."""
    mappa: dict[str, str] = {}
    for a, b in _RANGE.findall(rif):
        mappa.setdefault(a + b, f"{a}-{b}")
    for a, b in _COMPOSTA.findall(rif):
        mappa.setdefault(a + b, f"{a}-{b}")
    # tieni solo le forme fuse che nel riferimento NON compaiono anche attaccate
    return {
        f: t
        for f, t in mappa.items()
        if not re.search(rf"(?<![\w.,]){re.escape(f)}(?![\w])", rif)
    }


def ripara_trattini(md: str, rif: str | None) -> tuple[str, list[tuple[str, str, int]]]:
    """Corregge nel Markdown di Docling le forme fuse che il riferimento scrive col trattino.
    Ritorna (markdown, [(fusa, corretta, occorrenze)])."""
    if not rif:
        return md, []
    mappa = mappa_trattini(rif)
    cambi = []
    for fusa, giusta in sorted(mappa.items(), key=lambda kv: -len(kv[0])):
        # numeri: niente cifre o separatori decimali attaccati; parole: confine di parola
        pat = re.compile(rf"(?<![\w.,]){re.escape(fusa)}(?![\w])")
        md, n = pat.subn(giusta, md)
        if n:
            cambi.append((fusa, giusta, n))
    return md, cambi
