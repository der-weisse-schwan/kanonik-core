# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Textnormalisierung für den Begriffsabgleich (Deutsch)."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


# Funktionswörter, die für den Abgleich nichts tragen
STOP = {
    "der", "die", "das", "des", "dem", "den", "ein", "eine", "einer", "eines", "einem", "einen",
    "und", "oder", "zu", "zur", "zum", "von", "vom", "für", "fur", "mit", "bei", "beim", "im", "in",
    "an", "am", "auf", "aus", "nach", "über", "uber", "ueber", "nicht", "als", "auch", "ist", "sind",
    "wird", "werden", "durch", "sowie", "bzw", "ggf", "je", "pro", "dass", "sich", "the", "of", "for",
    "and", "to", "a", "an", "on", "by", "die", "ja", "nein",
}

_UML = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def fold(s: str) -> str:
    """Kleinschreibung, Umlaute ausschreiben, Satzzeichen zu Leerzeichen."""
    s = unicodedata.normalize("NFC", s or "").casefold().translate(_UML)
    s = re.sub(r"[­]", "", s)               # weiches Trennzeichen
    s = re.sub(r"[^0-9a-z]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def words(s: str) -> list[str]:
    return [w for w in fold(s).split() if w]


_PLURAL = (("ungen", "ung"), ("heiten", "heit"), ("keiten", "keit"), ("nissen", "nis"),
           ("nisse", "nis"), ("innen", "in"), ("schaften", "schaft"))


@lru_cache(maxsize=200_000)
def stem(w: str) -> str:
    """Leichter deutscher Stemmer, der nur Flexionsendungen entfernt.

    Snowball ist für Fachsprache zu aggressiv (Besteller = Bestellung = 'bestell',
    Sicherheit = 'sich', Ausleihe = Ausleiher). Hier bleiben Ableitungssuffixe
    (-ung, -heit, -er als Nomen agentis) erhalten. Erwartet gefaltete Wörter (fold).
    """
    if len(w) <= 4 or not w.isalpha():
        return w
    for suf, rep in _PLURAL:
        if w.endswith(suf):
            return w[: -len(suf)] + rep
    if w.endswith("ern"):
        w = w[:-1]                                    # Bestellern -> Besteller
    elif w.endswith("es") and len(w) > 5 and not w.endswith("ses"):
        w = w[:-2]                                    # Ergänzendes / Kontos
    elif w.endswith("s") and not w.endswith(("ss", "us", "is", "os", "as")) and len(w) > 5:
        w = w[:-1]                                    # Bestellers, Verfahrens, Eingangs
    if w.endswith(("en", "em")) and len(w) > 6:
        w = w[:-2]                                    # Ausgabestellen, ergänzenden
    elif w.endswith("er") and len(w) > 6 and re.search(r"(nd|ig|lich|isch|t)er$", w):
        w = w[:-2]                                    # ergänzender, vereinfachter (Adjektiv)
    elif w.endswith("e") and len(w) > 5:
        w = w[:-1]                                    # Ausgabestelle, Annahme, ergänzende
    elif w.endswith("n") and len(w) > 6 and w[-2] in "aeiou" and not w.endswith(("ion", "en")):
        w = w[:-1]
    return w


def content_stems(s: str) -> list[str]:
    """Inhaltswörter als Wortstämme (Stoppwörter und 1-Zeichen-Wörter entfernt)."""
    return [stem(w) for w in words(s) if w not in STOP and len(w) > 1]


def key(s: str) -> str:
    """Kanonischer Schlüssel für exakten Abgleich (Stammformen, Reihenfolge erhalten)."""
    return " ".join(content_stems(s))


def is_upper_group_name(s: str) -> bool:
    """XSD-Gruppen heißen in Großbuchstaben (z. B. 'LESER')."""
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


_CASING: dict[str, str] = {}
_ACRONYMS: set[str] = set()


def register_casing(texts, acronyms=()):
    """Schreibweisen aus Fließtext lernen (für die Anzeige von GROSS geschriebenen XSD-Namen)."""
    from collections import Counter, defaultdict
    forms: dict[str, Counter] = defaultdict(Counter)
    for t in texts:
        for i, w in enumerate(re.findall(r"[A-Za-zÄÖÜäöüßẞ]+", t or "")):
            if w.isupper() and len(w) > 1:
                continue
            forms[w.casefold()][w] += 1
    for k, c in forms.items():
        _CASING[k] = c.most_common(1)[0][0]
    _ACRONYMS.update(a.casefold() for a in acronyms)


def _case_word(w: str, first: bool) -> str:
    k = w.casefold()
    if k in _ACRONYMS or (len(w) <= 4 and not re.search(r"[AEIOUÄÖÜY]", w)):
        return w                                   # ISBN, IBAN, BIC, ID
    out = _CASING.get(k, k)
    return out[:1].upper() + out[1:] if first else out


def display(s: str) -> str:
    """'FACHLICHER FEHLER' -> 'Fachlicher Fehler' (Schreibweise aus dem Dokument), 'ISBN' bleibt."""
    if not is_upper_group_name(s):
        return s
    parts = re.split(r"([A-Za-zÄÖÜäöüßẞ]+)", s)
    first = True
    for i, p in enumerate(parts):
        if p and p[0].isalpha():
            parts[i] = _case_word(p, first)
            first = False
    return "".join(parts)
