"""
Controlli deterministici di fedelta' (grounding) dei report rispetto alla fonte.

PERCHE'
    La verifica con l'LLM (colture._verify_and_revise) e' fatta dallo stesso modello che
    scrive il report: non e' indipendente e, se fallisce, il report usciva senza segnali.
    Questi controlli sono codice esatto, ripetibile, senza rete, e girano su OGNI report
    prima della pubblicazione (referee 1 e 2, JIPM, 12/2026). L'esito si salva accanto
    al report (<report>.verifica.json) e l'app lo mostra.

CONTROLLI
    numeri_non_supportati   ogni numero del report (soglie, massimi, date, %, dosi) deve
                            comparire tra i numeri della fonte, come token intero.
    copertura_numeri_fonte  quota dei numeri della fonte riportati nel report (omissioni).
    nomi_non_supportati     parole con iniziale maiuscola nel report (principi attivi,
                            organismi, prodotti) assenti dalla fonte.
    obblighi_non_integrali  blocchi sulle misure obbligatorie della fonte che NON compaiono
                            per intero nel report (dalla v. 12/2026 sono copiati alla lettera
                            dal codice: un blocco mancante e' un errore).
    paragrafi_obbligo_omessi paragrafi della fonte che parlano di obblighi e di cui il report
                            non riporta TUTTE le date e i numeri.

    I test che verificano questi controlli (errori inseriti apposta) sono in
    test/grounding/test_controlli.py e test/regressione/.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List

# --------------------------------------------------------------------------- testo


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")


def numeri(s: str) -> List[str]:
    """Numeri come token normalizzati: virgola decimale -> punto, zeri iniziali tolti."""
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)?", norm(s)):
        t = m.group(0).replace(",", ".")
        if "." in t:
            a, b = t.split(".", 1)
            t = f"{int(a)}.{b}"
        else:
            t = str(int(t))
        out.append(t)
    return out


def varianti(tok: str) -> set:
    """Un numero e le sue letture equivalenti (1.000 = 1000; 2.50 = 2.5)."""
    v = {tok}
    if "." in tok:
        a, b = tok.split(".", 1)
        v.add(a + b)
        v.add(f"{a}.{b.rstrip('0')}".rstrip("."))
    return v


PAROLA = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-]{2,}")

# Titoli e formule della struttura fissa dei report (prompt ER e Campania): non sono
# contenuto del bollettino.
STRUTTURA = {
    "stato",
    "coltura",
    "avversita",
    "difesa",
    "malattie",
    "patogeni",
    "insetti",
    "acari",
    "fitofagi",
    "obbligatoria",
    "scadenze",
    "pratiche",
    "agronomiche",
    "vincoli",
    "deroghe",
    "note",
    "operative",
    "monitoraggio",
    "tecniche",
    "diserbo",
    "bollettino",
    "report",
    "generato",
    "nessuna",
    "informazione",
    "specifica",
    "fase",
    "fenologica",
    "provincia",
    "comune",
    "varieta",
    "stadio",
    "fitosanitario",
    "testo",
    "riportato",
    "integralmente",
}


def _maiuscole(report: str):
    """Parole con iniziale maiuscola non a inizio frase/elenco/titolo -> (parola, contesto)."""
    out = []
    for riga in report.splitlines():
        r = riga.strip()
        if not r or r.startswith("#") or r.startswith("|---"):
            continue
        r_n = norm(r)
        for m in PAROLA.finditer(r_n):
            w = m.group(0)
            if not w[0].isupper():
                continue
            prima = r_n[: m.start()].rstrip(" *_>-•\t")
            if (
                not prima
                or prima.endswith((".", ":", "!", "?", "|", "(", "**"))
                or re.fullmatch(r"\d+[.)]?", prima)
            ):
                continue
            if w.lower().strip("'-") in STRUTTURA:
                continue
            out.append((w, r_n[max(0, m.start() - 60) : m.end() + 60]))
    return out


def _vocabolario(testo: str) -> set:
    vocab = set()
    for w in PAROLA.findall(norm(testo)):
        w = w.lower().strip("'-")
        vocab.add(w)
        vocab |= {p for p in re.split(r"[-']", w) if len(p) >= 3}
    return vocab


def _supportato(nome: str, vocab: set) -> bool:
    w = nome.lower().strip("'-")
    if w in vocab:
        return True
    parti = [p for p in re.split(r"[-']", w) if len(p) >= 3]
    return bool(parti) and all(p in vocab for p in parti)


OBBLIGO = re.compile(
    r"obbligator|lotta obbligatoria|determinazione|determina dirigenziale|decreto|dpg/",
    re.I,
)


def paragrafi_obbligo(fonte: str) -> List[str]:
    """Blocchi della fonte sulle misure obbligatorie: una sezione con titolo sugli obblighi
    vale per intero; altrimenti i singoli paragrafi che ne parlano."""
    out = []
    for s in re.split(r"\n(?=\s*#)", fonte):
        s = s.strip()
        if not s:
            continue
        titolo, _, corpo = s.partition("\n")
        if titolo.lstrip().startswith("#") and OBBLIGO.search(norm(titolo)):
            if corpo.strip():
                out.append(s)
            continue
        out += [
            p.strip()
            for p in re.split(r"\n\s*\n", s)
            if p.strip() and not p.strip().startswith("#") and OBBLIGO.search(norm(p))
        ]
    return out


def _piatto(s: str) -> str:
    """Testo senza markup e spazi, per confrontare blocchi copiati alla lettera."""
    s = norm(s).lower()
    s = re.sub(r"<!--.*?-->", " ", s)
    s = re.sub(r"[#*_>|`]", " ", s)
    s = re.sub(r"(?m)^\s*-\s*(-\s*)?", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def corpo_report(md: str) -> str:
    """Toglie intestazione e piede aggiunti dal codice."""
    righe = md.splitlines()
    if righe and righe[0].startswith("# ") and "---" in righe[:8]:
        righe = righe[righe.index("---") + 1 :]
    righe = [r for r in righe if not r.strip().startswith("*Report generato")]
    return "\n".join(righe)


# --------------------------------------------------------------------------- controlli


def controlla(
    fonte: str, report_md: str, blocchi_obbligo: List[str] | None = None
) -> Dict:
    """Esegue i controlli. `blocchi_obbligo`: i blocchi che il codice ha copiato alla lettera
    (colture.extract_obbligatori); se None, il controllo di integralita' non si fa."""
    rep = corpo_report(report_md)
    r_norm = norm(rep)

    f_num = set()
    for t in numeri(fonte):
        f_num |= varianti(t)
    r_tok = numeri(rep)
    r_set = set()
    for t in r_tok:
        r_set |= varianti(t)
    non_sup = []
    for m in re.finditer(r"\d+(?:[.,]\d+)?", r_norm):
        if not (varianti(numeri(m.group(0))[0]) & f_num):
            non_sup.append(
                dict(
                    numero=m.group(0),
                    contesto=r_norm[max(0, m.start() - 70) : m.end() + 50],
                )
            )
    f_tok = numeri(fonte)
    copertura = (
        sum(bool(varianti(t) & r_set) for t in f_tok) / len(f_tok) if f_tok else None
    )

    vocab = _vocabolario(fonte)
    nomi = _maiuscole(rep)
    nomi_ns = [dict(nome=w, contesto=c) for w, c in nomi if not _supportato(w, vocab)]

    omessi = []
    for p in paragrafi_obbligo(fonte):
        p_num = set(numeri(p))
        mancanti = sorted(t for t in p_num if not (varianti(t) & r_set))
        if mancanti:
            omessi.append(dict(numeri_mancanti=mancanti[:20], paragrafo=p[:500]))

    non_integrali = []
    if blocchi_obbligo is not None:
        r_piatto = _piatto(rep)
        for b in blocchi_obbligo:
            if _piatto(b) not in r_piatto:
                non_integrali.append(b[:300])

    return dict(
        n_numeri_report=len(r_tok),
        numeri_non_supportati=non_sup,
        copertura_numeri_fonte=round(copertura, 3) if copertura is not None else None,
        n_nomi_report=len(nomi),
        nomi_non_supportati=nomi_ns,
        paragrafi_obbligo=len(paragrafi_obbligo(fonte)),
        paragrafi_obbligo_omessi=omessi,
        blocchi_obbligo=len(blocchi_obbligo) if blocchi_obbligo is not None else None,
        obblighi_non_integrali=non_integrali,
    )


def esito_complessivo(controlli: Dict, verifica_llm: Dict) -> str:
    """'verificato' | 'con_avvisi' | 'non_verificato'.

    non_verificato: la verifica con l'LLM non e' riuscita (i controlli deterministici
    girano comunque e sono nel dettaglio). con_avvisi: almeno un controllo deterministico
    ha trovato qualcosa da guardare."""
    if verifica_llm.get("esito") == "non_riuscita":
        return "non_verificato"
    if (
        controlli["numeri_non_supportati"]
        or controlli["nomi_non_supportati"]
        or controlli["paragrafi_obbligo_omessi"]
        or controlli["obblighi_non_integrali"]
    ):
        return "con_avvisi"
    return "verificato"
