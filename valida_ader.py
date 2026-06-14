#!/usr/bin/env python3
"""
valida_ader.py  –  Versione 3.0 (conversione da pkg_ader_validazione_v3.sql)
Scopo  : Verifica sintattica e semantica del tracciato "Minuta di Ruolo LR450"
         da inviare ad ADER (Agenzia delle Entrate - Riscossione)
         Formato: record fissi da 450 caratteri, tipi M00/M20/M21/M22/M23/
                  M30/M50/M51/M99
Spec.  : AER-RUOMINARRET Release 2.6 del 01.07.2017

Utilizzo:
    python valida_ader.py <file_flusso> [--belfiore <file_csv>] [--output <file_errori.txt>]

Parametri:
    file_flusso          File LR450 da validare (450 caratteri per riga)
    --belfiore FILE      CSV con i codici Belfiore/ISTAT.
                         Colonne attese (separatore ;):
                           codice_belfiore;descrizione;data_fine
                         data_fine puo' essere vuota (comune attivo).
                         Se omesso, il controllo di esistenza Belfiore viene saltato.
    --output FILE        File TXT di output con gli errori trovati.
                         Default: <nome_flusso>_errori.txt

Formato file Belfiore CSV di esempio:
    codice_belfiore;descrizione;provincia;data_fine
    F205;MILANO;MI;
    C351;CATANIA;CT;
    Z336;GERMANIA;EE;
    A001;COMUNE_SOPPRESSO;TO;19991231

Nota: la colonna 'provincia' e' accettata ma non utilizzata nella validazione.
      Gli stati esteri hanno convenzionalmente provincia 'EE'.
"""

import sys
import re
import csv
import argparse
from datetime import date, datetime
from dataclasses import dataclass, field
from typing import Optional, List, Set
from pathlib import Path


# =============================================================================
# STRUTTURA ERRORE
# =============================================================================
@dataclass
class Errore:
    nr_riga:     int
    tipo_record: Optional[str]
    posizione:   Optional[int]
    campo:       str
    valore:      str
    codice_err:  str
    descrizione: str


# =============================================================================
# CARICAMENTO TABELLA BELFIORE DA FILE ESTERNO
# =============================================================================
def carica_belfiore(filepath: str) -> Set[str]:
    """
    Legge un CSV (separatore ;) con almeno la colonna 'codice_belfiore'.
    Colonne attese: codice_belfiore;descrizione;provincia;data_fine
    La colonna 'provincia' e' accettata ma non utilizzata nella validazione.
    Se presente 'data_fine' (YYYYMMDD), esclude i codici scaduti.
    Restituisce un set di codici Belfiore validi (maiuscoli, es. {'F205','C351'}).
    """
    belfiore_validi: Set[str] = set()
    oggi = date.today()
    path = Path(filepath)
    if not path.exists():
        print(f"[ATTENZIONE] File Belfiore non trovato: {filepath}. "
              "Il controllo di esistenza viene disabilitato.", file=sys.stderr)
        return belfiore_validi

    with open(filepath, newline='', encoding='utf-8-sig') as f:
        # Prova a rilevare il dialetto CSV
        sample = f.read(2048)
        f.seek(0)
        sep = ';' if sample.count(';') >= sample.count(',') else ','
        reader = csv.DictReader(f, delimiter=sep)
        # Normalizza i nomi colonna (strip + lowercase)
        if reader.fieldnames is None:
            return belfiore_validi
        reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]

        col_cod  = next((h for h in reader.fieldnames if 'belfiore' in h or h == 'codice'), None)
        col_fine = next((h for h in reader.fieldnames if 'fine' in h or 'end' in h), None)
        if col_cod is None:
            print(f"[ATTENZIONE] Colonna 'codice_belfiore' non trovata in {filepath}. "
                  "Il controllo di esistenza viene disabilitato.", file=sys.stderr)
            return belfiore_validi

        for row in reader:
            cod = row.get(col_cod, '').strip().upper()
            if not cod:
                continue
            if col_fine:
                data_fine_str = row.get(col_fine, '').strip()
                if data_fine_str:
                    try:
                        data_fine = datetime.strptime(data_fine_str, '%Y%m%d').date()
                        if data_fine < oggi:
                            continue  # codice scaduto, non aggiungere
                    except ValueError:
                        pass  # formato data non riconosciuto: codice incluso
            belfiore_validi.add(cod)

    print(f"[INFO] Caricati {len(belfiore_validi)} codici Belfiore da {filepath}",
          file=sys.stderr)
    return belfiore_validi


# =============================================================================
# FUNZIONI HELPER GENERICHE
# =============================================================================
def is_numeric(s: Optional[str]) -> bool:
    if s is None:
        return False
    return bool(re.fullmatch(r'[0-9]+', s or ''))


def is_blank(s: Optional[str]) -> bool:
    return s is None or s.strip() == ''


def is_valid_date(s: Optional[str]) -> bool:
    """'00000000' e blank sono 'non valorizzati' (True). Formato YYYYMMDD."""
    if is_blank(s) or s == '00000000':
        return True
    if not is_numeric(s) or len(s) != 8:
        return False
    try:
        datetime.strptime(s, '%Y%m%d')
        return True
    except ValueError:
        return False


def is_valid_belfiore_fmt(cod: Optional[str]) -> bool:
    """Formato: 1 lettera maiuscola + 3 cifre."""
    if is_blank(cod):
        return True
    return bool(re.fullmatch(r'[A-Z][0-9]{3}', (cod or '').strip()))


def is_valid_belfiore_ref(cod: Optional[str], belfiore_set: Set[str]) -> bool:
    """
    Se il set e' vuoto (file non caricato) restituisce True (controllo saltato).
    """
    if not belfiore_set:
        return True
    if is_blank(cod):
        return True
    return (cod or '').strip().upper() in belfiore_set


def is_valid_cf(cf: Optional[str]) -> bool:
    """Verifica formato base: 16 alfanumerici PF oppure 11 cifre PG."""
    v = (cf or '').strip()
    if not v:
        return True
    if len(v) == 16 and re.fullmatch(r'[A-Z0-9]{16}', v):
        return True
    if len(v) == 11 and is_numeric(v):
        return True
    return False


# =============================================================================
# VALIDAZIONE CF PERSONA FISICA
# =============================================================================
_CF_DISPARI = {
    '0': 1,  '1': 0,  '2': 5,  '3': 7,  '4': 9,
    '5': 13, '6': 15, '7': 17, '8': 19, '9': 21,
    'A': 1,  'B': 0,  'C': 5,  'D': 7,  'E': 9,
    'F': 13, 'G': 15, 'H': 17, 'I': 19, 'J': 21,
    'K': 2,  'L': 4,  'M': 18, 'N': 20, 'O': 11,
    'P': 3,  'Q': 6,  'R': 8,  'S': 12, 'T': 14,
    'U': 16, 'V': 10, 'W': 22, 'X': 25, 'Y': 24,
    'Z': 23,
}

def _cf_val_dispari(c: str) -> int:
    return _CF_DISPARI.get(c.upper(), 0)

def _cf_val_pari(c: str) -> int:
    if c.isdigit():
        return int(c)
    return ord(c.upper()) - ord('A')

def cf_checksum_ok(cf: str) -> bool:
    v = cf.upper().strip()
    if len(v) != 16:
        return False
    total = 0
    for i, ch in enumerate(v[:15], start=1):
        if i % 2 == 1:
            total += _cf_val_dispari(ch)
        else:
            total += _cf_val_pari(ch)
    atteso = chr(ord('A') + (total % 26))
    return v[15] == atteso

_MESE_COD = {
    'A': '01', 'B': '02', 'C': '03', 'D': '04',
    'E': '05', 'H': '06', 'L': '07', 'M': '08',
    'P': '09', 'R': '10', 'S': '11', 'T': '12',
}
_MESE_NOME = {
    'A': 'Gennaio',   'B': 'Febbraio',  'C': 'Marzo',
    'D': 'Aprile',    'E': 'Maggio',    'H': 'Giugno',
    'L': 'Luglio',    'M': 'Agosto',    'P': 'Settembre',
    'R': 'Ottobre',   'S': 'Novembre',  'T': 'Dicembre',
}

def cf_decodifica_mese(cod: str) -> Optional[str]:
    return _MESE_COD.get(cod.upper())

def cf_nome_mese(cod: str) -> str:
    return _MESE_NOME.get(cod.upper(), f'(codice mese non valido: {cod})')

def cf_sesso(cf: str) -> Optional[str]:
    v = cf.upper().strip()
    if len(v) != 16:
        return None
    try:
        gg = int(v[9:11])
    except ValueError:
        return None
    if 1 <= gg <= 31:
        return 'M'
    if 41 <= gg <= 71:
        return 'F'
    return None

def cf_data_nascita(cf: str) -> Optional[str]:
    v = cf.upper().strip()
    if len(v) != 16:
        return None
    try:
        yy  = int(v[6:8])
        mm  = cf_decodifica_mese(v[8])
        gg  = int(v[9:11])
    except (ValueError, IndexError):
        return None
    if mm is None:
        return None
    if gg > 40:
        gg -= 40
    curr_yy = date.today().year % 100
    anno = f"20{yy:02d}" if yy <= curr_yy else f"19{yy:02d}"
    return f"{anno}{mm}{gg:02d}"

def cf_belfiore(cf: str) -> Optional[str]:
    v = cf.upper().strip()
    if len(v) != 16:
        return None
    return v[11:15]


# =============================================================================
# VALIDAZIONE CHECKSUM PARTITA IVA
# =============================================================================
def piva_checksum_ok(piva: str) -> bool:
    v = (piva or '').strip()
    if len(v) != 11 or not is_numeric(v):
        return False
    s = 0
    for i, c in enumerate(v[:10], start=1):
        t = int(c)
        if i % 2 == 0:
            t *= 2
            if t >= 10:
                t -= 9
        s += t
    return int(v[10]) == (10 - (s % 10)) % 10


# =============================================================================
# VALIDATORE PRINCIPALE
# =============================================================================
class ValidatoreADER:

    LUNGH_RECORD = 450

    def __init__(self, belfiore_set: Set[str]):
        self.belfiore_set = belfiore_set
        self._errori: List[Errore] = []

        # Contatori
        self._cnt_m00 = 0
        self._cnt_m20 = 0
        self._cnt_m21 = 0
        self._cnt_m22 = 0
        self._cnt_m23 = 0
        self._cnt_m30 = 0
        self._cnt_m50 = 0
        self._cnt_m51 = 0
        self._cnt_m99 = 0
        self._cnt_prog = 0

        # Dati M00
        self._m00_ente    = ''
        self._m00_tipo_uf = ''
        self._m00_cod_uf  = ''
        self._m00_estremi = ''
        self._m00_data    = ''

        # Totali importi M50
        self._tot_imponibile = 0
        self._tot_articolo   = 0
        self._tot_carico     = 0

        self._last_tipo       = None
        self._id_partita_curr = ''

    # -------------------------------------------------------------------------
    def _add_err(self, nr: int, tipo: Optional[str], pos: Optional[int],
                 campo: str, val: Optional[str], cod: str, desc: str):
        self._errori.append(Errore(
            nr_riga=nr,
            tipo_record=tipo,
            posizione=pos,
            campo=campo,
            valore=(val or '(blank)')[:100],
            codice_err=cod,
            descrizione=desc,
        ))

    # -------------------------------------------------------------------------
    def _check_header_partita(self, nr: int, tipo: str, riga: str):
        if riga[10:15] != self._m00_ente:
            self._add_err(nr, tipo, 11, 'CODICE_ENTE', riga[10:15], '502-SF',
                f'Il codice ente (pos.11-15) "{riga[10:15]}" non coincide con quello '
                f'dichiarato nel record M00 ("{self._m00_ente}"). '
                'Tutti i record del flusso devono riportare il medesimo codice ente.')

    def _check_id_partita(self, nr: int, tipo: str, riga: str):
        if riga[15:111] != self._id_partita_curr:
            self._add_err(nr, tipo, 16, 'ID_PARTITA', riga[15:55] + '...', '502-SP',
                "L'identificativo partita (pos.16-111) non corrisponde a quello del "
                "record M20 corrente. I record M21/M22/M23/M30/M50/M51 devono "
                "condividere lo stesso identificativo del proprio M20 di riferimento.")

    def _check_progressivo(self, nr: int, tipo: str, riga: str):
        self._cnt_prog += 1
        seg = riga[3:10]
        if not is_numeric(seg):
            self._add_err(nr, tipo, 4, 'PROGRESSIVO_RECORD', seg, '033-SF',
                f'Il progressivo record (pos.4-10) deve essere numerico e sequenziale '
                f'(0000001, 0000002, ...). Valore trovato: "{seg}".')
        else:
            prog = int(seg)
            if prog != self._cnt_prog:
                self._add_err(nr, tipo, 4, 'PROGRESSIVO_RECORD', seg, '501-SF',
                    f'Progressivo record non in sequenza: atteso '
                    f'{self._cnt_prog:07d}, trovato {prog:07d}. '
                    'Verificare che non manchino o siano duplicati record nel flusso.')

    def _check_belfiore(self, nr: int, tipo: str, pos: int,
                        nome: str, cod: Optional[str], obblig: bool = False):
        v = (cod or '').strip()
        if obblig and not v:
            self._add_err(nr, tipo, pos, nome, None, '039-SP',
                f'{nome}: codice Belfiore obbligatorio ma assente (pos.{pos}). '
                'Formato atteso: 1 lettera maiuscola + 3 cifre, es. F205=Milano, Z336=estero.')
            return
        if not v:
            return
        if not is_valid_belfiore_fmt(v):
            self._add_err(nr, tipo, pos, nome, v, '055-SP',
                f'{nome}: formato codice Belfiore non valido (trovato: "{v}", pos.{pos}). '
                'Formato corretto: 1 lettera + 3 cifre (es. F205, C351, Z336).')
            return
        if not is_valid_belfiore_ref(v, self.belfiore_set):
            self._add_err(nr, tipo, pos, nome, v, '055-SP',
                f'{nome}: il codice Belfiore "{v}" non e\' presente nell\'anagrafica '
                'o e\' relativo a un comune soppresso. '
                'Verificare il codice su un elenco ISTAT aggiornato.')

    # -------------------------------------------------------------------------
    def _check_cf_pf(self, nr: int, tipo: str,
                     cf: str, cf_pos: int,
                     sesso: Optional[str],    sesso_pos: Optional[int],
                     dob: Optional[str],      dob_pos: Optional[int],
                     belf: Optional[str],     belf_pos: Optional[int]):
        v = cf.upper().strip()
        if not v or len(v) != 16:
            return

        # 1. Struttura PF: SSSNNNAABMGGCCCCX
        if not re.fullmatch(r'[A-Z]{6}[0-9]{2}[ABCDEHLMPRST][0-9]{2}[A-Z][0-9]{3}[A-Z]', v):
            self._add_err(nr, tipo, cf_pos, 'CODICE_FISCALE', v, '096-SP',
                f'Il codice fiscale "{v}" non rispetta la struttura del CF persona fisica. '
                'Struttura attesa: 3 lett. cognome + 3 lett. nome + 2 cifre anno + '
                '1 lett. mese (A/B/C/D/E/H/L/M/P/R/S/T) + 2 cifre giorno + '
                '1 lett.+3 cifre comune + 1 lett. controllo. '
                "Se si tratta di persona giuridica verificare il campo NATURA_GIURIDICA.")
            return

        # 2. Checksum
        if not cf_checksum_ok(v):
            self._add_err(nr, tipo, cf_pos, 'CODICE_FISCALE', v, '096-SP',
                f'Il codice fiscale "{v}" non supera la verifica del carattere di '
                f'controllo (16° carattere: "{v[15]}"). '
                "L'algoritmo ministeriale (DM 23/12/1976) produce un risultato diverso: "
                "probabile errore di trascrizione. Controllare ogni carattere del CF.")

        # 3. Codice mese (pos 9 del CF, indice 8)
        mm_cod = v[8]
        mm = cf_decodifica_mese(mm_cod)
        if mm is None:
            self._add_err(nr, tipo, cf_pos, 'CODICE_FISCALE', v, '096-SP',
                f'Il codice mese nel CF (pos.9: "{mm_cod}") non e\' valido. '
                'Lettere ammesse: A=Gen B=Feb C=Mar D=Apr E=Mag H=Giu '
                f'L=Lug M=Ago P=Set R=Ott S=Nov T=Dic. CF verificato: "{v}".')
            return

        # 4. Giorno di nascita (pos 10-11 del CF, indici 9-10)
        try:
            gg = int(v[9:11])
            if not ((1 <= gg <= 31) or (41 <= gg <= 71)):
                self._add_err(nr, tipo, cf_pos, 'CODICE_FISCALE', v, '096-SP',
                    f'Il giorno di nascita nel CF (pos.10-11: "{v[9:11]}") non e\' valido. '
                    'Valori ammessi: 01-31 per maschi, 41-71 per femmine. '
                    f'CF verificato: "{v}".')
        except ValueError:
            self._add_err(nr, tipo, cf_pos, 'CODICE_FISCALE', v, '096-SP',
                f'Il giorno di nascita nel CF (pos.10-11: "{v[9:11]}") non e\' numerico. '
                f'CF: "{v}".')
            return

        # Cross-check
        sex_cf = cf_sesso(v)
        dob_cf = cf_data_nascita(v)
        bel_cf = cf_belfiore(v)

        # 5. Cross-check SESSO
        if sex_cf and sesso and sesso in ('M', 'F') and sesso != sex_cf:
            self._add_err(nr, tipo, sesso_pos, 'SESSO', sesso, '096-SP',
                f'Il sesso nel record ("{sesso}", pos.{sesso_pos}) NON corrisponde '
                f'a quello codificato nel CF "{v}": dal CF risulta {sex_cf} '
                '(maschi hanno giorno 01-31; femmine hanno giorno 41-71, '
                'cioe\' giorno reale + 40). '
                "Verificare se il sesso o il CF del soggetto e' errato.")

        # 6. Cross-check DATA DI NASCITA
        if dob_cf and dob and dob not in ('00000000', '') and is_valid_date(dob):
            if dob_cf[4:8] != dob[4:8]:  # mese+giorno discordanti
                gg_reale = gg - 40 if gg > 40 else gg
                self._add_err(nr, tipo, dob_pos, 'DATA_NASCITA', dob, '096-SP',
                    f'La data di nascita nel record ({dob[6:8]}/{dob[4:6]}/{dob[0:4]}, '
                    f'pos.{dob_pos}) NON corrisponde a quella codificata nel CF "{v}". '
                    f'Dal CF si legge: giorno {gg_reale:02d} di {cf_nome_mese(mm_cod)}. '
                    "Verificare se la data di nascita o il CF del soggetto e' errato.")
            elif dob_cf[2:4] != dob[2:4]:  # solo anno discordante (ambiguita' secolo)
                self._add_err(nr, tipo, dob_pos, 'DATA_NASCITA', dob, '096-SP',
                    f"L'anno di nascita nel record ({dob[0:4]}, pos.{dob_pos}) "
                    f'potrebbe non coincidere con quello nel CF "{v}" '
                    f'(anno a 2 cifre: {v[6:8]}, interpretato come {dob_cf[0:4]}). '
                    "Il CF non distingue 1900 da 2000: verificare che l'anno "
                    "nel record sia quello anagrafico corretto.")

        # 7. Cross-check BELFIORE DI NASCITA
        if (bel_cf and is_valid_belfiore_fmt(bel_cf)
                and belf and is_valid_belfiore_fmt(belf.strip())
                and belf.strip() != bel_cf):
            self._add_err(nr, tipo, belf_pos, 'BELFIORE_NASCITA', belf.strip(), '096-SP',
                f'Il codice Belfiore di nascita nel record ("{belf.strip()}", '
                f'pos.{belf_pos}) NON corrisponde a quello codificato nel CF "{v}" '
                f'(pos.12-15: "{bel_cf}"). '
                'Nel CF persona fisica le posizioni 12-15 contengono SEMPRE il '
                "comune (o stato estero, lettera Z) di nascita. "
                "Verificare il comune di nascita del soggetto o la correttezza del CF.")

    # -------------------------------------------------------------------------
    def _check_piva(self, nr: int, tipo: str, pos: int, campo: str, piva: str):
        if is_blank(piva) or not is_numeric(piva.strip()):
            return
        if not piva_checksum_ok(piva.strip()):
            self._add_err(nr, tipo, pos, campo, piva.strip(), '096-SP',
                f'La partita IVA/CF persona giuridica "{piva.strip()}" non supera '
                "la verifica della cifra di controllo (11° cifra). "
                "L'algoritmo MEF (Luhn modificato) produce un risultato diverso: "
                "probabile errore di digitazione. Controllare la partita IVA cifra per cifra.")

    # =========================================================================
    # VALIDAZIONE M00
    # =========================================================================
    def _valida_m00(self, nr: int, riga: str):
        self._cnt_m00 += 1

        if self._cnt_m00 > 1:
            self._add_err(nr, 'M00', 1, 'TIPO_RECORD', 'M00', '013-SF',
                f'Record M00 duplicato: e\' ammesso un solo record di testa per file. '
                f'Il record M00 trovato alla riga {nr} deve essere rimosso o il file e\' corrotto.')

        # CODICE ENTE CREDITORE (pos 4-8, 5 N)  → indici 3:8
        if not is_numeric(riga[3:8]):
            self._add_err(nr, 'M00', 4, 'CODICE_ENTE', riga[3:8], '033-SF',
                f'Il codice ente creditore (pos.4-8, 5 cifre) non e\' numerico. '
                f'Valore trovato: "{riga[3:8]}". '
                "Inserire il codice numerico assegnato da ADER all'ente creditore.")
        else:
            self._m00_ente = riga[3:8]

        self._m00_tipo_uf = riga[8]
        self._m00_cod_uf  = riga[9:15]

        # ANNO FORNITURA (pos 16-19) → indici 15:19
        if not is_numeric(riga[15:19]):
            self._add_err(nr, 'M00', 16, 'ANNO_FORNITURA', riga[15:19], '045-SF',
                f'L\'anno fornitura (pos.16-19) deve essere numerico (4 cifre, es. 2025). '
                f'Valore trovato: "{riga[15:19]}".')
        elif int(riga[15:19]) < 1990:
            self._add_err(nr, 'M00', 16, 'ANNO_FORNITURA', riga[15:19], '045-SF',
                f"L'anno fornitura (pos.16-19) non e' plausibile: "
                f"trovato {riga[15:19]}, atteso >= 1990.")

        # PROGRESSIVO FORNITURA (pos 20-25) → indici 19:25
        if not is_numeric(riga[19:25]):
            self._add_err(nr, 'M00', 20, 'PROGRESSIVO_FORNITURA', riga[19:25], '501-SF',
                f'Il progressivo fornitura (pos.20-25) deve essere numerico. '
                f'Valore trovato: "{riga[19:25]}".')
        self._m00_estremi = riga[15:25]

        # DATA CREAZIONE FILE (pos 26-33) → indici 25:33
        self._m00_data = riga[25:33]
        if not is_valid_date(self._m00_data):
            self._add_err(nr, 'M00', 26, 'DATA_CREAZIONE', self._m00_data, '045-SF',
                f'La data di creazione file (pos.26-33) non e\' una data valida. '
                f'Valore trovato: "{self._m00_data}". '
                'Formato richiesto: AAAAMMGG (es. 20251231 per il 31/12/2025).')

        # TIPO MINUTA (pos 34) → indice 33
        if not is_numeric(riga[33]):
            self._add_err(nr, 'M00', 34, 'TIPO_MINUTA', riga[33], '055-SF',
                f'Il tipo minuta (pos.34) deve essere numerico. '
                f'Valore trovato: "{riga[33]}". '
                'Valori tipici: 1=Nuova, 2=Sostitutiva, 3=Integrativa.')

        # TIPO CARTELLAZIONE (pos 35) → indice 34
        if not is_numeric(riga[34]):
            self._add_err(nr, 'M00', 35, 'TIPO_CARTELLAZIONE', riga[34], '055-SF',
                f'Il tipo cartellazione (pos.35) deve essere numerico. '
                f'Valore trovato: "{riga[34]}".')

        # SPECIE DEL RUOLO (pos 36) → indice 35
        if not is_numeric(riga[35]):
            self._add_err(nr, 'M00', 36, 'SPECIE_RUOLO', riga[35], '055-SF',
                f'La specie del ruolo (pos.36) deve essere numerica. '
                f'Valore trovato: "{riga[35]}".')

        # TIPO ISCRIZIONE (pos 37) → indice 36
        if not is_numeric(riga[36]):
            self._add_err(nr, 'M00', 37, 'TIPO_ISCRIZIONE', riga[36], '096-SF',
                f'Il tipo iscrizione (pos.37) deve essere numerico. '
                f'Valore trovato: "{riga[36]}". '
                'Valori tipici: 1=Ordinaria, 2=Straordinaria, '
                '3=Speciale, 4=In via cautelare.')

        # TIPO COMPENSO (pos 38) → indice 37
        if not is_numeric(riga[37]):
            self._add_err(nr, 'M00', 38, 'TIPO_COMPENSO', riga[37], '055-SF',
                f'Il tipo compenso (pos.38) deve essere numerico. '
                f'Valore trovato: "{riga[37]}".')

        # RATE DEL RUOLO (pos 39-40) → indici 38:40
        if not is_numeric(riga[38:40]):
            self._add_err(nr, 'M00', 39, 'RATE_RUOLO', riga[38:40], '055-SF',
                f'Le rate del ruolo (pos.39-40) devono essere numeriche. '
                f'Valore trovato: "{riga[38:40]}". '
                'Indicare il numero di rate del ruolo (es. 01, 06, 12).')

        # RELEASE (pos 67-69) → indici 66:69  deve essere 'R01'
        if riga[66:69] != 'R01':
            self._add_err(nr, 'M00', 67, 'RELEASE', riga[66:69], '055-SF',
                f'La release del tracciato (pos.67-69) deve valere "R01" per il '
                f'formato LR450 versione 2.6 del 01/07/2017. '
                f'Trovato: "{riga[66:69]}".')

        self._last_tipo = 'M00'

    # =========================================================================
    # VALIDAZIONE M20
    # =========================================================================
    def _valida_m20(self, nr: int, riga: str):
        self._cnt_m20 += 1

        if self._cnt_m00 == 0:
            self._add_err(nr, 'M20', 1, 'SEQUENZA', 'M20', '013-SF',
                'Il record M20 compare prima del record di testa M00. '
                'Il file deve iniziare obbligatoriamente con M00.')

        self._check_progressivo(nr, 'M20', riga)
        self._check_header_partita(nr, 'M20', riga)

        # IDENTIFICATIVO PARTITA (pos 16-111) → indici 15:111
        if is_blank(riga[15:111]):
            self._add_err(nr, 'M20', 16, 'ID_PARTITA', None, '039-SP',
                "L'identificativo partita (pos.16-111, 96 caratteri) e' obbligatorio "
                "e non puo' essere blank. Identifica univocamente la partita nel flusso.")
        else:
            self._id_partita_curr = riga[15:111]
            if not is_numeric(riga[22:26]):
                self._add_err(nr, 'M20', 23, 'ANNO_IN_ID_PARTITA', riga[22:26], '045-SF',
                    f"L'anno nell'identificativo partita (pos.23-26) non e' numerico. "
                    f'Valore trovato: "{riga[22:26]}".')
            if not is_numeric(riga[29:38]):
                self._add_err(nr, 'M20', 30, 'NUMERO_PARTITA', riga[29:38], '501-SF',
                    f'Il numero partita (pos.30-38) non e\' numerico. '
                    f'Valore trovato: "{riga[29:38]}".')

        # CODICE FISCALE (pos 112-127) + NATURA GIURIDICA (pos 148)
        cf_raw  = riga[111:127].strip().upper()
        ng      = riga[147]
        v_sex   = riga[243]
        v_dob   = riga[244:252]
        v_belf  = riga[252:256].strip()

        if not cf_raw:
            # CF assente: campi alternativi obbligatori
            if ng in ('1', '0', ' '):
                if is_blank(riga[153:203]):
                    self._add_err(nr, 'M20', 154, 'COGNOME', None, '039-SP',
                        "Il cognome (pos.154-203) e' obbligatorio in assenza del "
                        "codice fiscale per le persone fisiche.")
                if is_blank(riga[203:243]):
                    self._add_err(nr, 'M20', 204, 'NOME', None, '039-SP',
                        "Il nome (pos.204-243) e' obbligatorio in assenza del "
                        "codice fiscale per le persone fisiche.")
                if is_blank(v_sex):
                    self._add_err(nr, 'M20', 244, 'SESSO', None, '039-SP',
                        "Il sesso (pos.244) e' obbligatorio in assenza del CF per PF. "
                        "Valori ammessi: M=Maschio, F=Femmina.")
                elif v_sex not in ('M', 'F'):
                    self._add_err(nr, 'M20', 244, 'SESSO', v_sex, '055-SP',
                        f'Il sesso (pos.244) contiene un valore non valido: "{v_sex}". '
                        "Valori ammessi: M=Maschio, F=Femmina.")
            elif ng == '2':
                if is_blank(riga[153:229]):
                    self._add_err(nr, 'M20', 154, 'DENOMINAZIONE', None, '039-SP',
                        "La denominazione (pos.154-229) e' obbligatoria in assenza "
                        "del codice fiscale/partita IVA per le persone giuridiche.")
        else:
            if len(cf_raw) == 16 and re.fullmatch(r'[A-Z0-9]{16}', cf_raw):
                self._check_cf_pf(
                    nr, 'M20', cf_raw, 112,
                    sesso     = v_sex if v_sex in ('M', 'F') else None,
                    sesso_pos = 244,
                    dob       = v_dob if not is_blank(v_dob) and v_dob != '00000000' else None,
                    dob_pos   = 245,
                    belf      = v_belf if not is_blank(v_belf) else None,
                    belf_pos  = 253,
                )
            elif len(cf_raw) == 11 and is_numeric(cf_raw):
                self._check_piva(nr, 'M20', 112, 'CODICE_FISCALE', cf_raw)
            else:
                self._add_err(nr, 'M20', 112, 'CODICE_FISCALE', cf_raw, '096-SP',
                    "Il formato del codice fiscale non e' valido. "
                    "Per persone fisiche: 16 caratteri alfanumerici (es. RSSMRA80A01F205X). "
                    "Per persone giuridiche/partita IVA: 11 cifre numeriche. "
                    f'Trovato: "{cf_raw}" ({len(cf_raw)} caratteri).')

        # NATURA GIURIDICA (pos 148) → indice 147
        if not is_numeric(riga[147]):
            self._add_err(nr, 'M20', 148, 'NATURA_GIURIDICA', riga[147], '055-SP',
                f'La natura giuridica (pos.148) deve essere numerica. '
                f'Valore trovato: "{riga[147]}". '
                'Valori ammessi: 1=Persona Fisica, 2=Persona Giuridica, 0=Non specificato.')

        # DATA DI NASCITA (pos 245-252) → indici 244:252
        v_dob2 = riga[244:252]
        if not is_valid_date(v_dob2):
            self._add_err(nr, 'M20', 245, 'DATA_NASCITA', v_dob2, '045-SP',
                f'La data di nascita (pos.245-252) non e\' una data valida. '
                f'Valore trovato: "{v_dob2}". '
                'Formato richiesto: AAAAMMGG (es. 19801231 per il 31/12/1980). '
                'Lasciare "00000000" o blank se non disponibile.')

        # BELFIORE NASCITA (pos 253-256) → indici 252:256
        self._check_belfiore(nr, 'M20', 253, 'BELFIORE_NASCITA', riga[252:256])

        # CAP (pos 320-324) → indici 319:324
        v_cap = riga[319:324]
        if not is_blank(v_cap) and not is_numeric(v_cap):
            self._add_err(nr, 'M20', 320, 'CAP', v_cap, '033-SP',
                f'Il CAP del domicilio fiscale (pos.320-324) deve essere numerico (5 cifre). '
                f'Valore trovato: "{v_cap}".')

        # COMUNE domicilio (pos 325-364) → indici 324:364
        if is_blank(riga[324:364]):
            self._add_err(nr, 'M20', 325, 'COMUNE', None, '039-SP',
                "Il comune del domicilio fiscale (pos.325-364, 40 caratteri) e' "
                "obbligatorio e non puo' essere blank.")

        # BELFIORE DOMICILIO (pos 367-370) → indici 366:370
        self._check_belfiore(nr, 'M20', 367, 'BELFIORE_DOMICILIO', riga[366:370])

        # TIPOLOGIA ATTO (pos 392-393) → indici 391:393
        tip_atto = riga[391:393]
        if is_blank(tip_atto):
            self._add_err(nr, 'M20', 392, 'TIPOLOGIA_ATTO', None, '039-SP',
                "La tipologia atto iscrizione (pos.392-393) e' obbligatoria nel record M20.")
        else:
            if tip_atto in ('T1', 'T2'):
                v_da = riga[43:51]
                if not is_blank(v_da) and not is_valid_date(v_da):
                    self._add_err(nr, 'M20', 44, 'DATA_ATTO', v_da, '045-SP',
                        f"La data dell'atto (pos.44-51) non e' una data valida. "
                        f'Valore: "{v_da}". Formato: AAAAMMGG.')
            if tip_atto == 'T1':
                v_dn = riga[63:71]
                if not is_blank(v_dn) and not is_valid_date(v_dn):
                    self._add_err(nr, 'M20', 64, 'DATA_NOTIFICA', v_dn, '045-SP',
                        f'La data di notifica atto (pos.64-71) non e\' una data valida. '
                        f'Valore: "{v_dn}". Formato: AAAAMMGG.')
                elif (is_valid_date(v_dn) and is_valid_date(self._m00_data)
                        and not is_blank(v_dn) and v_dn > self._m00_data):
                    self._add_err(nr, 'M20', 64, 'DATA_NOTIFICA', v_dn, '045-SP',
                        f'La data di notifica atto ({v_dn}) e\' successiva alla data '
                        f'di creazione del file ({self._m00_data}): la notifica deve '
                        "essere gia' avvenuta alla data di produzione del flusso.")

        self._last_tipo = 'M20'

    # =========================================================================
    # VALIDAZIONE M21
    # =========================================================================
    def _valida_m21(self, nr: int, riga: str):
        self._cnt_m21 += 1

        if self._last_tipo not in ('M20', 'M21', 'M22', 'M23'):
            self._add_err(nr, 'M21', 1, 'SEQUENZA', 'M21', '013-SF',
                "Il record M21 (indirizzo notifica) e' fuori sequenza: deve seguire "
                "M20 o un altro record anagrafico (M21/M22/M23) dello stesso blocco. "
                f'Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M21', riga)
        self._check_header_partita(nr, 'M21', riga)
        self._check_id_partita(nr, 'M21', riga)

        # CF INTESTATARIO (pos 112-127) → indici 111:127
        cf_m21 = riga[111:127].strip().upper()
        if is_blank(cf_m21):
            self._add_err(nr, 'M21', 112, 'CF_INTESTATARIO', None, '506-SF',
                "Il codice fiscale dell'intestatario (pos.112-127) e' obbligatorio "
                "nel record M21 e deve corrispondere al CF del relativo M20.")
        elif len(cf_m21) == 16 and re.fullmatch(r'[A-Z0-9]{16}', cf_m21):
            self._check_cf_pf(nr, 'M21', cf_m21, 112,
                              None, None, None, None, None, None)
        elif len(cf_m21) == 11 and is_numeric(cf_m21):
            self._check_piva(nr, 'M21', 112, 'CF_INTESTATARIO', cf_m21)
        else:
            self._add_err(nr, 'M21', 112, 'CF_INTESTATARIO', cf_m21, '096-SP',
                f'Il formato del codice fiscale intestatario in M21 (pos.112-127) '
                "non e' valido. Atteso: 16 caratteri alfanumerici (PF) o "
                f'11 cifre numeriche (PG). Trovato: "{cf_m21}" ({len(cf_m21)} caratteri).')

        # COMUNE NOTIFICA (pos 194-233) → indici 193:233
        if is_blank(riga[193:233]):
            self._add_err(nr, 'M21', 194, 'COMUNE_NOTIFICA', None, '039-SI',
                "Il comune dell'indirizzo di notifica (pos.194-233) e' obbligatorio "
                "nel record M21. Senza comune ADER non puo' recapitare le cartelle.")

        # CAP NOTIFICA (pos 189-193) → indici 188:193
        v_cap = riga[188:193]
        if not is_blank(v_cap) and not is_numeric(v_cap):
            self._add_err(nr, 'M21', 189, 'CAP_NOTIFICA', v_cap, '033-SI',
                f"L'indirizzo di notifica (pos.189-193) deve essere "
                f'numerico (5 cifre). Valore trovato: "{v_cap}".')

        # BELFIORE COMUNE NOTIFICA (pos 236-239) → indici 235:239
        self._check_belfiore(nr, 'M21', 236, 'BELFIORE_NOTIFICA', riga[235:239])

        self._last_tipo = 'M21'

    # =========================================================================
    # VALIDAZIONE M22
    # =========================================================================
    def _valida_m22(self, nr: int, riga: str):
        self._cnt_m22 += 1

        if self._last_tipo not in ('M20', 'M21', 'M22', 'M23'):
            self._add_err(nr, 'M22', 1, 'SEQUENZA', 'M22', '013-SF',
                "Il record M22 (societa' collegata) e' fuori sequenza: deve seguire "
                "M20 o un altro record anagrafico (M21/M22/M23) dello stesso blocco. "
                f'Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M22', riga)
        self._check_header_partita(nr, 'M22', riga)
        self._check_id_partita(nr, 'M22', riga)

        # CF INTESTATARIO (pos 112-127) → indici 111:127
        if is_blank(riga[111:127]):
            self._add_err(nr, 'M22', 112, 'CF_INTESTATARIO', None, '502-SF',
                "Il codice fiscale/partita IVA dell'intestatario (pos.112-127) "
                "e' obbligatorio nel record M22.")

        # DENOMINAZIONE (pos 139-214) → indici 138:214
        if is_blank(riga[138:214]):
            self._add_err(nr, 'M22', 139, 'DENOMINAZIONE', None, '039-SP',
                "La denominazione della societa' collegata (pos.139-214) e' "
                "obbligatoria nel record M22. Inserire la ragione sociale.")

        # BELFIORE COMUNE SOCIETA' (pos 270-273) → indici 269:273
        self._check_belfiore(nr, 'M22', 270, 'BELFIORE_SOCIETA', riga[269:273])

        self._last_tipo = 'M22'

    # =========================================================================
    # VALIDAZIONE M23
    # =========================================================================
    def _valida_m23(self, nr: int, riga: str):
        self._cnt_m23 += 1

        if self._last_tipo not in ('M20', 'M21', 'M22', 'M23'):
            self._add_err(nr, 'M23', 1, 'SEQUENZA', 'M23', '013-SF',
                "Il record M23 (ulteriori soggetti notifica) e' fuori sequenza: "
                "deve seguire M20 o un record anagrafico (M21/M22/M23). "
                f'Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M23', riga)
        self._check_header_partita(nr, 'M23', riga)
        self._check_id_partita(nr, 'M23', riga)

        # COGNOME soggetto (pos 155-204) → indici 154:204
        if is_blank(riga[154:204]):
            self._add_err(nr, 'M23', 155, 'COGNOME', None, '039-SP',
                "Il cognome dell'ulteriore soggetto per la notifica (pos.155-204) "
                "e' obbligatorio nel record M23.")

        # DATA DI NASCITA (pos 246-253) → indici 245:253
        v_dob = riga[245:253]
        if not is_valid_date(v_dob):
            self._add_err(nr, 'M23', 246, 'DATA_NASCITA', v_dob, '045-SP',
                f'La data di nascita nel record M23 (pos.246-253) non e\' valida. '
                f'Valore: "{v_dob}". Formato: AAAAMMGG.')

        # CF soggetto M23 (pos 112-127) → indici 111:127
        cf_m23 = riga[111:127].strip().upper()
        v_sex  = riga[244]
        v_belf = riga[253:257].strip()
        if not is_blank(cf_m23):
            if len(cf_m23) == 16 and re.fullmatch(r'[A-Z0-9]{16}', cf_m23):
                self._check_cf_pf(
                    nr, 'M23', cf_m23, 112,
                    sesso     = v_sex if v_sex in ('M', 'F') else None,
                    sesso_pos = 245,
                    dob       = v_dob if not is_blank(v_dob) and v_dob != '00000000' else None,
                    dob_pos   = 246,
                    belf      = v_belf if not is_blank(v_belf) else None,
                    belf_pos  = 254,
                )
            elif len(cf_m23) == 11 and is_numeric(cf_m23):
                self._check_piva(nr, 'M23', 112, 'CF_SOGGETTO', cf_m23)
            elif not is_valid_cf(cf_m23):
                self._add_err(nr, 'M23', 112, 'CF_SOGGETTO', cf_m23, '096-SP',
                    f'Il codice fiscale del soggetto notifica (pos.112-127) ha formato '
                    f'non valido: "{cf_m23}". '
                    "Atteso: 16 caratteri alfanumerici (PF) o 11 cifre (PG).")

        # BELFIORE NASCITA (pos 254-257) → indici 253:257
        self._check_belfiore(nr, 'M23', 254, 'BELFIORE_NASCITA_M23', riga[253:257])

        # BELFIORE DOMICILIO (pos 368-371) → indici 367:371
        self._check_belfiore(nr, 'M23', 368, 'BELFIORE_DOMICILIO_M23', riga[367:371])

        self._last_tipo = 'M23'

    # =========================================================================
    # VALIDAZIONE M30
    # =========================================================================
    def _valida_m30(self, nr: int, riga: str):
        self._cnt_m30 += 1

        if self._last_tipo not in ('M20', 'M21', 'M22', 'M23'):
            self._add_err(nr, 'M30', 1, 'SEQUENZA', 'M30', '013-SF',
                "Il record M30 (dati descrittivi) e' fuori sequenza: deve seguire "
                "il blocco anagrafico della partita (M20 e relativi M21/M22/M23). "
                f'Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M30', riga)
        self._check_header_partita(nr, 'M30', riga)
        self._check_id_partita(nr, 'M30', riga)

        # DESCRIZIONE PARTITA (pos 112-261) → indici 111:261
        if is_blank(riga[111:261]):
            self._add_err(nr, 'M30', 112, 'DESCRIZIONE_PARTITA', None, '039-SF',
                "La descrizione della partita (pos.112-261, 150 caratteri) e' "
                "obbligatoria nel record M30. Deve indicare il tributo o la causale "
                "del debito che comparira' sulla cartella di pagamento.")

        self._last_tipo = 'M30'

    # =========================================================================
    # VALIDAZIONE M50
    # =========================================================================
    def _valida_m50(self, nr: int, riga: str):
        self._cnt_m50 += 1

        if self._last_tipo not in ('M30', 'M50'):
            self._add_err(nr, 'M50', 1, 'SEQUENZA', 'M50', '013-SF',
                "Il record M50 (dati contabili) e' fuori sequenza: deve seguire "
                "il record M30 o un altro M50 dello stesso blocco. "
                f'Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M50', riga)
        self._check_header_partita(nr, 'M50', riga)
        self._check_id_partita(nr, 'M50', riga)

        # PROGRESSIVO ARTICOLO (pos 112-114) → indici 111:114
        if not is_numeric(riga[111:114]) or is_blank(riga[111:114]):
            self._add_err(nr, 'M50', 112, 'PROG_ARTICOLO', riga[111:114], '033-SF',
                'Il progressivo articolo di ruolo (pos.112-114) deve essere '
                f'numerico e non blank (001, 002, ...). '
                f'Valore trovato: "{riga[111:114]}".')

        # CODICE ENTRATA (pos 115-118) → indici 114:118
        if is_blank(riga[114:118]):
            self._add_err(nr, 'M50', 115, 'CODICE_ENTRATA', None, '039-SF',
                "Il codice entrata (pos.115-118) e' obbligatorio nel record M50. "
                "Identifica il tipo di tributo o entrata da iscrivere a ruolo.")

        # TIPO CODICE ENTRATA (pos 119) → indice 118
        if is_blank(riga[118]):
            self._add_err(nr, 'M50', 119, 'TIPO_COD_ENTRATA', None, '039-SF',
                "Il tipo codice entrata (pos.119) e' obbligatorio nel record M50. "
                "Valori tipici: N=Nazionale, L=Locale, R=Regionale.")

        # COMPETENZA/RESIDUI (pos 120) → indice 119
        if riga[119] not in ('C', 'R', ' '):
            self._add_err(nr, 'M50', 120, 'COMP_RESIDUI', riga[119], '055-SF',
                f'Il campo competenza/residui (pos.120) non e\' valido: "{riga[119]}". '
                'Valori ammessi: C=Competenza, R=Residui, blank=Non specificato.')

        # IMPONIBILE (pos 121-135) → indici 120:135
        v_imp = riga[120:135]
        if not is_numeric(v_imp):
            self._add_err(nr, 'M50', 121, 'IMPONIBILE', v_imp, '033-SF',
                f"L'imponibile (pos.121-135, 15 cifre in centesimi di euro) "
                f'deve essere numerico. Valore trovato: "{v_imp}".')
        else:
            self._tot_imponibile += int(v_imp)

        # IMPORTO ARTICOLO (pos 136-150) → indici 135:150
        v_art = riga[135:150]
        if not is_numeric(v_art):
            self._add_err(nr, 'M50', 136, 'IMPORTO_ARTICOLO', v_art, '033-SF',
                f"L'importo articolo di ruolo (pos.136-150) deve essere numerico. "
                f'Valore trovato: "{v_art}".')
        else:
            self._tot_articolo += int(v_art)

        # IMPORTO CARICO (pos 151-165) → indici 150:165
        v_car = riga[150:165]
        if not is_numeric(v_car):
            self._add_err(nr, 'M50', 151, 'IMPORTO_CARICO', v_car, '033-SF',
                f"L'importo carico di ruolo (pos.151-165) deve essere numerico. "
                f'Valore trovato: "{v_car}".')
        else:
            self._tot_carico += int(v_car)

        # TETTO SOMME AGGIUNTIVE (pos 166-180) → indici 165:180
        v_tsa = riga[165:180]
        if not is_blank(v_tsa) and not is_numeric(v_tsa):
            self._add_err(nr, 'M50', 166, 'TETTO_SOMME', v_tsa, '033-SF',
                f'Il tetto somme aggiuntive (pos.166-180) deve essere numerico '
                f'se valorizzato. Valore trovato: "{v_tsa}".')

        self._last_tipo = 'M50'

    # =========================================================================
    # VALIDAZIONE M51
    # =========================================================================
    def _valida_m51(self, nr: int, riga: str):
        self._cnt_m51 += 1

        if self._last_tipo not in ('M50', 'M51'):
            self._add_err(nr, 'M51', 1, 'SEQUENZA', 'M51', '013-SF',
                "Il record M51 (rate variabili) e' fuori sequenza: deve seguire "
                f'M50 o un altro M51. Trovato dopo: "{self._last_tipo or "(nessuno)"}".')

        self._check_progressivo(nr, 'M51', riga)
        self._check_header_partita(nr, 'M51', riga)
        self._check_id_partita(nr, 'M51', riga)

        self._last_tipo = 'M51'

    # =========================================================================
    # VALIDAZIONE M99
    # =========================================================================
    def _valida_m99(self, nr: int, riga: str):
        self._cnt_m99 += 1

        if self._cnt_m99 > 1:
            self._add_err(nr, 'M99', 1, 'TIPO_RECORD', 'M99', '013-SF',
                f"Record M99 duplicato: e' ammesso un solo record di coda per file. "
                f"Quello trovato alla riga {nr} deve essere rimosso.")

        # Codice ente (pos 4-8) → indici 3:8
        if riga[3:8] != self._m00_ente:
            self._add_err(nr, 'M99', 4, 'CODICE_ENTE', riga[3:8], '502-SF',
                f'Il codice ente in M99 ("{riga[3:8]}") non coincide con quello '
                f'in M00 ("{self._m00_ente}"). '
                "I record M00 e M99 devono riportare i medesimi dati identificativi.")

        # Tipo ufficio (pos 9) → indice 8
        if riga[8] != self._m00_tipo_uf:
            self._add_err(nr, 'M99', 9, 'TIPO_UFFICIO', riga[8], '502-SF',
                f'Il tipo ufficio in M99 ("{riga[8]}") e\' diverso da quello '
                f'in M00 ("{self._m00_tipo_uf}").')

        # Codice ufficio (pos 10-15) → indici 9:15
        if riga[9:15] != self._m00_cod_uf:
            self._add_err(nr, 'M99', 10, 'CODICE_UFFICIO', riga[9:15], '502-SF',
                f'Il codice ufficio in M99 ("{riga[9:15]}") e\' diverso da quello '
                f'in M00 ("{self._m00_cod_uf}").')

        # Estremi fornitura (pos 16-25) → indici 15:25
        if riga[15:25] != self._m00_estremi:
            self._add_err(nr, 'M99', 16, 'ESTREMI_FORNITURA', riga[15:25], '502-SF',
                f'Gli estremi fornitura in M99 ("{riga[15:25]}") non corrispondono '
                f'a quelli in M00 ("{self._m00_estremi}").')

        # Data creazione (pos 26-33) → indici 25:33
        if riga[25:33] != self._m00_data:
            self._add_err(nr, 'M99', 26, 'DATA_CREAZIONE', riga[25:33], '502-SF',
                f'La data creazione in M99 ("{riga[25:33]}") e\' diversa '
                f'da quella in M00 ("{self._m00_data}").')

        # Contatore M20 (pos 48-54) → indici 47:54
        try:
            c = int(riga[47:54])
            if c != self._cnt_m20:
                self._add_err(nr, 'M99', 48, 'TOT_M20', riga[47:54], '503-SF',
                    f'Il totale record M20 dichiarato in M99 ({c}) non corrisponde '
                    f'al conteggio effettivo ({self._cnt_m20}). '
                    f'Differenza: {abs(c - self._cnt_m20)} partite.')
        except ValueError:
            self._add_err(nr, 'M99', 48, 'TOT_M20', riga[47:54], '033-SF',
                "Il totale M20 in M99 (pos.48-54) non e' numerico.")

        # Contatore M21 (pos 55-61) → indici 54:61
        try:
            c = int(riga[54:61])
            if c != self._cnt_m21:
                self._add_err(nr, 'M99', 55, 'TOT_M21', riga[54:61], '503-SF',
                    f'Il totale record M21 dichiarato in M99 ({c}) non corrisponde '
                    f'al conteggio effettivo ({self._cnt_m21}). '
                    f'Differenza: {abs(c - self._cnt_m21)} record.')
        except ValueError:
            self._add_err(nr, 'M99', 55, 'TOT_M21', riga[54:61], '033-SF',
                "Il totale M21 in M99 (pos.55-61) non e' numerico.")

        # Contatore M30 (pos 76-82) → indici 75:82
        try:
            c = int(riga[75:82])
            if c != self._cnt_m30:
                self._add_err(nr, 'M99', 76, 'TOT_M30', riga[75:82], '503-SF',
                    f'Il totale record M30 dichiarato in M99 ({c}) non corrisponde '
                    f'al conteggio effettivo ({self._cnt_m30}). '
                    "Ogni partita deve avere esattamente 1 record M30.")
        except ValueError:
            self._add_err(nr, 'M99', 76, 'TOT_M30', riga[75:82], '033-SF',
                "Il totale M30 in M99 (pos.76-82) non e' numerico.")

        # Contatore M50 (pos 83-89) → indici 82:89
        try:
            c = int(riga[82:89])
            if c != self._cnt_m50:
                self._add_err(nr, 'M99', 83, 'TOT_M50', riga[82:89], '503-SF',
                    f'Il totale record M50 dichiarato in M99 ({c}) non corrisponde '
                    f'al conteggio effettivo ({self._cnt_m50}). '
                    "Ogni partita deve avere almeno 1 record M50 con i dati contabili.")
        except ValueError:
            self._add_err(nr, 'M99', 83, 'TOT_M50', riga[82:89], '033-SF',
                "Il totale M50 in M99 (pos.83-89) non e' numerico.")

        # Totale imponibile (pos 111-125) → indici 110:125
        try:
            t = int(riga[110:125])
            if t != self._tot_imponibile:
                self._add_err(nr, 'M99', 111, 'TOT_IMPONIBILE', riga[110:125], '503-SF',
                    f'Il totale imponibile in M99 ({t}) non corrisponde alla somma '
                    f'degli imponibili dei record M50 ({self._tot_imponibile}). '
                    f'Differenza: {abs(t - self._tot_imponibile)} centesimi di euro.')
        except ValueError:
            self._add_err(nr, 'M99', 111, 'TOT_IMPONIBILE', riga[110:125], '033-SF',
                "Il totale imponibile in M99 (pos.111-125) non e' numerico.")

        # Totale articolo (pos 126-140) → indici 125:140
        try:
            t = int(riga[125:140])
            if t != self._tot_articolo:
                self._add_err(nr, 'M99', 126, 'TOT_ARTICOLO', riga[125:140], '503-SF',
                    f'Il totale importo articoli in M99 ({t}) non corrisponde alla somma '
                    f'degli importi articolo dei record M50 ({self._tot_articolo}). '
                    f'Differenza: {abs(t - self._tot_articolo)} centesimi di euro.')
        except ValueError:
            self._add_err(nr, 'M99', 126, 'TOT_ARTICOLO', riga[125:140], '033-SF',
                "Il totale articolo in M99 (pos.126-140) non e' numerico.")

        self._last_tipo = 'M99'

    # =========================================================================
    # CICLO PRINCIPALE DI LETTURA E VALIDAZIONE
    # =========================================================================
    def valida_file(self, filepath: str) -> List[Errore]:
        self._errori = []
        nr_riga = 0

        try:
            with open(filepath, 'r', encoding='latin-1') as f:
                for raw_line in f:
                    nr_riga += 1
                    # Rimuovi terminatori di riga (LF, CRLF)
                    linea = raw_line.rstrip('\n').rstrip('\r')

                    # Controllo lunghezza
                    if len(linea) != self.LUNGH_RECORD:
                        self._add_err(nr_riga, linea[:3] if len(linea) >= 3 else None,
                                      None, 'LUNGHEZZA_RECORD', str(len(linea)), '027-SF',
                                      f'Lunghezza record non valida: attesa {self.LUNGH_RECORD} '
                                      f'caratteri, trovata {len(linea)}. '
                                      'Ogni record LR450 deve essere esattamente 450 byte. '
                                      'Verificare terminatori di riga o troncamenti nel file.')

                    # Pad a 450 caratteri per evitare IndexError nei controlli
                    linea = linea.ljust(self.LUNGH_RECORD)
                    tipo = linea[:3]

                    # Primo record deve essere M00
                    if nr_riga == 1 and tipo != 'M00':
                        self._add_err(nr_riga, tipo, 1, 'TIPO_RECORD', tipo, '004-SF',
                            'Il primo record del file deve essere di tipo M00 (record di testa). '
                            f'Trovato: "{tipo}". '
                            'Verificare che il file non contenga righe vuote iniziali o BOM UTF-8.')

                    # Dispatch per tipo record
                    if tipo == 'M00':
                        self._valida_m00(nr_riga, linea)
                    elif tipo == 'M20':
                        self._valida_m20(nr_riga, linea)
                    elif tipo == 'M21':
                        self._valida_m21(nr_riga, linea)
                    elif tipo == 'M22':
                        self._valida_m22(nr_riga, linea)
                    elif tipo == 'M23':
                        self._valida_m23(nr_riga, linea)
                    elif tipo == 'M30':
                        self._valida_m30(nr_riga, linea)
                    elif tipo == 'M50':
                        self._valida_m50(nr_riga, linea)
                    elif tipo == 'M51':
                        self._valida_m51(nr_riga, linea)
                    elif tipo == 'M99':
                        self._valida_m99(nr_riga, linea)
                    else:
                        self._add_err(nr_riga, tipo, 1, 'TIPO_RECORD', tipo, '004-SF',
                            f'Tipo record non ammesso: "{tipo}". '
                            'I tipi validi per il tracciato LR450 sono: '
                            'M00, M20, M21, M22, M23, M30, M50, M51, M99.')

        except FileNotFoundError:
            self._add_err(0, None, None, 'FILE', filepath, 'SYS',
                f'File non trovato: "{filepath}". '
                "Verificare il percorso e che il file esista.")
            return self._errori
        except Exception as e:
            self._add_err(nr_riga, None, None, 'FILE', filepath, 'SYS',
                f'Errore imprevisto durante la lettura (riga {nr_riga}): {e}')
            return self._errori

        # =====================================================================
        # CONTROLLI GLOBALI (post-lettura)
        # =====================================================================
        if nr_riga == 0:
            self._add_err(0, None, None, 'FILE', filepath, '027-SF',
                f'Il file "{filepath}" e\' vuoto o non contiene righe leggibili. '
                "Verificare che il file sia stato generato correttamente prima di inviarlo.")

        if self._cnt_m00 == 0:
            self._add_err(0, 'M00', 1, 'TIPO_RECORD', None, '004-SF',
                "Il record di testa M00 e' assente nel file. "
                "Ogni flusso LR450 deve iniziare obbligatoriamente con un record M00.")

        if self._cnt_m99 == 0:
            self._add_err(0, 'M99', 1, 'TIPO_RECORD', None, '004-SF',
                "Il record di coda M99 e' assente nel file. "
                "Ogni flusso LR450 deve terminare obbligatoriamente con un record M99.")
        elif self._last_tipo != 'M99':
            self._add_err(nr_riga, 'M99', 1, 'SEQUENZA', None, '013-SF',
                "Il record M99 non e' l'ultimo record del file: dopo M99 sono stati "
                "trovati altri record. M99 deve essere posizionato assolutamente alla fine.")

        if self._cnt_m20 == 0:
            self._add_err(0, 'M20', 1, 'SEQUENZA', None, '004-SF',
                "Nessun record M20 trovato nel file. Il flusso deve contenere "
                "almeno una partita (M20 + M30 + almeno un M50).")

        if self._cnt_m50 < self._cnt_m20:
            self._add_err(0, 'M50', 1, 'CONTATORI', None, '503-SF',
                f'Il numero di record M50 ({self._cnt_m50}) e\' inferiore al numero '
                f'di partite M20 ({self._cnt_m20}): ogni partita deve avere almeno '
                "un record M50 con i dati contabili. Verificare che non manchino M50.")

        if self._cnt_m30 != self._cnt_m20:
            self._add_err(0, 'M30', 1, 'CONTATORI', None, '503-SF',
                f'Il numero di record M30 ({self._cnt_m30}) e\' diverso dal numero '
                f'di partite M20 ({self._cnt_m20}): atteso esattamente 1 record M30 '
                "per ogni partita. Verificare che non mancino o siano duplicati M30.")

        return self._errori


# =============================================================================
# SCRITTURA OUTPUT TXT
# =============================================================================
SEP = '=' * 120

def scrivi_errori(errori: List[Errore], output_path: str, input_file: str):
    esito = 'KO' if errori else 'OK'
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(f'{SEP}\n')
        f.write(f'  REPORT VALIDAZIONE FLUSSO ADER LR450 - v3.0\n')
        f.write(f'  File       : {input_file}\n')
        f.write(f'  Data/ora   : {datetime.now().strftime("%d/%m/%Y %H:%M:%S")}\n')
        f.write(f'  Esito      : {esito}\n')
        f.write(f'  Errori     : {len(errori)}\n')
        f.write(f'{SEP}\n\n')

        if not errori:
            f.write('Nessun errore rilevato. Il flusso supera la validazione.\n')
            return

        # Intestazione tabella
        hdr = (f'{"Riga":>6}  {"Tipo":5}  {"Pos":>5}  {"Campo":<25}  '
               f'{"Valore":<20}  {"Codice":<10}  Descrizione')
        f.write(hdr + '\n')
        f.write('-' * 120 + '\n')

        for e in errori:
            riga_str  = str(e.nr_riga) if e.nr_riga else '-'
            tipo_str  = e.tipo_record or '-'
            pos_str   = str(e.posizione) if e.posizione else '-'
            val_str   = (e.valore or '').replace('\n', ' ')[:20]
            f.write(
                f'{riga_str:>6}  {tipo_str:<5}  {pos_str:>5}  '
                f'{e.campo:<25}  {val_str:<20}  {e.codice_err:<10}  '
                f'{e.descrizione}\n'
            )

        f.write('\n' + SEP + '\n')
        f.write(f'Totale errori: {len(errori)}\n')


# =============================================================================
# MAIN
# =============================================================================
def main():
    parser = argparse.ArgumentParser(
        description='Validatore flusso ADER LR450 - v3.0',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument('flusso',
        help='File LR450 da validare (450 caratteri per riga)')
    parser.add_argument('--belfiore', metavar='FILE',
        help='CSV con i codici Belfiore/ISTAT (sep=;): codice_belfiore;descrizione;data_fine')
    parser.add_argument('--output', metavar='FILE',
        help='File TXT di output con gli errori (default: <flusso>_errori.txt)')
    args = parser.parse_args()

    # Output default
    if args.output:
        output_path = args.output
    else:
        p = Path(args.flusso)
        output_path = str(p.parent / (p.stem + '_errori.txt'))

    # Carica Belfiore (opzionale)
    belfiore_set: Set[str] = set()
    if args.belfiore:
        belfiore_set = carica_belfiore(args.belfiore)

    # Esegui validazione
    validatore = ValidatoreADER(belfiore_set)
    errori = validatore.valida_file(args.flusso)

    # Scrivi report
    scrivi_errori(errori, output_path, args.flusso)

    # Stampa riepilogo su console
    esito = 'KO' if errori else 'OK'
    print(f'Esito: {esito} | Errori trovati: {len(errori)} | Report: {output_path}')

    # Exit code 1 se ci sono errori
    sys.exit(1 if errori else 0)


if __name__ == '__main__':
    main()
