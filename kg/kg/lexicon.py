# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Tokenisierung mit Kompositazerlegung und Abkürzungsauflösung für den Textabgleich."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

from .text import STOP, fold, stem

TOKEN_RE = re.compile(r"[A-Za-zÄÖÜäöüßẞ0-9]+(?:[-./][A-Za-zÄÖÜäöüßẞ0-9]+)*")
LINKERS = ("", "s", "es", "n", "en", "e")   # Fugenelemente


class Splitter:
    """Einfache Kompositazerlegung gegen ein Vokabular bekannter Wörter.

    'ausleihtheke' -> ['ausleih', 'theke'] wenn beide Teile (ggf. ohne
    Fugen-s) im Vokabular vorkommen. Zerlegung rekursiv auf dem Bestimmungswort.
    """

    def __init__(self, vocabulary: set[str], min_part: int = 4):
        self.v = {w for w in vocabulary if len(w) >= min_part}
        self.min = min_part
        self._cache: dict[str, list[str]] = {}

    def split(self, w: str) -> list[str]:
        if w in self._cache:
            return self._cache[w]
        best: list[str] = [w]
        if len(w) >= 2 * self.min:
            # längstes Grundwort (rechts) zuerst
            for i in range(self.min, len(w) - self.min + 1):
                head, tail = w[:i], w[i:]
                if tail not in self.v:
                    continue
                for lk in LINKERS:
                    if lk and not head.endswith(lk):
                        continue
                    h = head[: len(head) - len(lk)] if lk else head
                    if len(h) >= self.min and h in self.v:
                        best = self.split(h) + [tail]
                        break
                if len(best) > 1:
                    break
        self._cache[w] = best
        return best


@dataclass
class Slot:
    stems: frozenset[str]


def _parts(tok: str) -> list[str]:
    return [p for p in re.split(r"[-./]", tok) if p]


class Lexicon:
    def __init__(self, vocabulary: set[str], abbreviations: dict[str, list[str]]):
        self.splitter = Splitter(vocabulary)
        self.abbr = abbreviations
        # Langform (erste Form) als Stammfolge; wird im Text an Stelle der Abkürzung eingesetzt
        self.abbr_seq = {a: [stem(w) for w in fold(forms[0]).split() if w not in STOP and len(w) > 1]
                         for a, forms in abbreviations.items() if forms}

    @staticmethod
    def plain_stems(text: str) -> list[str]:
        return [stem(w) for w in fold(text).split() if w not in STOP and len(w) > 1]

    @lru_cache(maxsize=100_000)
    def word_variants(self, w: str) -> tuple[str, tuple[str, ...]]:
        """(eigener Stamm, Stämme der Kompositumsteile in Reihenfolge; leer wenn kein Kompositum)."""
        own = stem(w)
        parts = self.splitter.split(w)
        return own, tuple(stem(p) for p in parts) if len(parts) > 1 else ()

    # ------------------------------------------------------------ Textseite
    def positions(self, text: str) -> tuple[list[frozenset[str]], list[tuple | None]]:
        """Inhaltspositionen eines Textes: je Position die Menge passender Stämme
        (eigener Stamm, Grundwort eines Kompositums, Langform einer Abkürzung). Zweite Liste:
        bei Positionen aus einer aufgelösten Abkürzung (Gruppenstart, Länge, Stamm der Abkürzung)."""
        pos: list[frozenset[str]] = []
        via: list[tuple | None] = []
        for tok in TOKEN_RE.findall(text):
            if tok in self.abbr_seq:
                # "EGB" -> Positionen [egb|ergaenzend, bestellung]: Phrasen über die Langform
                own = fold(tok).replace(" ", "")
                seq = self.abbr_seq[tok] or [own]
                g0 = len(pos)
                for j, st in enumerate(seq):
                    pos.append(frozenset({st, own}) if j == 0 else frozenset({st}))
                    via.append((g0, len(seq), own))
                continue
            for p in _parts(tok):
                for w in fold(p).split():
                    if w in STOP or len(w) < 2:
                        continue
                    own, parts = self.word_variants(w)
                    # nur das Grundwort (letzter Teil) zählt: "Ausgabetheke" ist eine
                    # Theke, aber kein Beleg für "Ausgabe"
                    pos.append(frozenset({own, parts[-1]}) if parts else frozenset({own}))
                    via.append(None)
        return pos, via

    # ------------------------------------------------------------ Begriffsseite
    def slots(self, label: str, expand: bool) -> list[frozenset[str]]:
        out: list[frozenset[str]] = []
        for tok in TOKEN_RE.findall(label):
            for p in _parts(tok):
                for w in fold(p).split():
                    if w in STOP or len(w) < 2:
                        continue
                    own, parts = self.word_variants(w)
                    if expand and parts:
                        out += [frozenset({s}) for s in parts]
                    else:
                        out.append(frozenset({own}))
        return out


class BlockIndex:
    """Positionsindex über VA-Blöcke (und Kapitelüberschriften)."""

    def __init__(self, lex: Lexicon, docs: list[tuple[str, str]]):
        self.lex = lex
        self.ids = [d[0] for d in docs]
        self.pos: list[list[frozenset[str]]] = []
        self.via: list[list[tuple | None]] = []
        self.inv: dict[str, set[int]] = defaultdict(set)
        for i, (_, text) in enumerate(docs):
            p, v = lex.positions(text)
            self.pos.append(p)
            self.via.append(v)
            for s in p:
                for x in s:
                    self.inv[x].add(i)
        self.N = len(docs)

    def df(self, s: str) -> int:
        return len(self.inv.get(s, ()))

    def idf(self, s: str) -> float:
        return math.log((self.N + 1) / (self.df(s) + 1)) + 1

    def candidates(self, slots: list[frozenset[str]]) -> set[int]:
        sets = [set().union(*(self.inv.get(x, set()) for x in sl)) for sl in slots]
        if not sets:
            return set()
        sets.sort(key=len)
        out = set(sets[0])
        for s in sets[1:]:
            out &= s
            if not out:
                break
        return out

    def find(self, slots: list[frozenset[str]], window: int = 10):
        """Liefert je Dokument (idx, methode, via_abbr, anzahl). Methode: phrase | proximity."""
        res = []
        k = len(slots)
        for i in self.candidates(slots):
            P = self.pos[i]
            phrase = 0
            via = False
            V = self.via[i]
            for start in range(len(P) - k + 1):
                if not all(slots[j] & P[start + j] for j in range(k)):
                    continue
                # Abkürzung nur ganz verwenden: entweder die Abkürzung selbst (ISBN = ISBN) oder
                # die vollständige Langform (EGB = ergänzende Bestellung), nicht nur ein Teil
                okay, used = True, False
                for j in range(k):
                    g = V[start + j]
                    if g is None:
                        continue
                    used = True
                    g0, n, own = g
                    if own in slots[j] and start + j == g0:
                        continue
                    if not (g0 >= start and g0 + n <= start + k):
                        okay = False
                        break
                if okay:
                    phrase += 1
                    via = via or used
            if phrase:
                res.append((i, "phrase", via, phrase))
                continue
            if k == 1:
                continue
            # Nähe: alle Slots innerhalb eines Fensters
            hits = [[p for p in range(len(P)) if sl & P[p]] for sl in slots]
            best = None
            for p0 in hits[0]:
                ok = True
                span_via = bool(self.via[i][p0])
                for h in hits[1:]:
                    near = [p for p in h if abs(p - p0) <= window]
                    if not near:
                        ok = False
                        break
                    span_via = span_via or any(self.via[i][p] is not None for p in near)
                if ok:
                    best = span_via
                    break
            if best is not None:
                res.append((i, "proximity", best, 1))
        return res


def build_vocabulary(texts: list[str]) -> set[str]:
    c: Counter = Counter()
    for t in texts:
        c.update(w for w in fold(t).split() if len(w) >= 4)
    return set(c)
