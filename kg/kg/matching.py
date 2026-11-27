# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Begriffsabgleich zwischen Schnittstelle (WSDL/XSD, Nachrichtenstrukturen, Codelisten)
und Hauptdokument (Begriffe, Kapitel, Absätze, Codelisten des Dokuments).

Zentrales Konstrukt ist der *Term*: eine normalisierte deutsche Benennung aus der
Schnittstelle. Datenelemente, Nachrichten, Codelisten und Codes verweisen auf Terme
(HAS_LABEL); Terme werden mit der VA verknüpft:

  Term -[MATCHES {method, relation}]-> Concept / IdStructure / Section
  Term -[MENTIONED_IN {method, count}]-> Block
  Codelist -[CORRESPONDS_TO {jaccard}]-> VaCodelist
  Code -[LITERAL_IN]-> Block
  Message -[DESCRIBED_IN {rank, score}]-> Section
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict

from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .codelists import Codelist
from .lexicon import BlockIndex, Lexicon, build_vocabulary
from .message_json import MessageDoc
from .model import DataElement
from .text import display, fold, key
from .va import VA
from .wsdl_xsd import SchemaSet

# Bewertung je Methode (0..1); bewusst einfach und nachvollziehbar
METHOD_SCORE = {
    "exact": 1.0, "abbreviation": 0.95, "compound_equal": 0.9, "phrase": 0.9,
    "phrase_abbr": 0.85, "contains_concept": 0.6, "phrase_compound": 0.6, "proximity": 0.6,
    "proximity_abbr": 0.55,
    "proximity_compound": 0.5, "fuzzy": 0.5,
}


@dataclass
class Term:
    id: str
    label: str                  # Anzeigeform (de)
    key: str
    sources: list[dict] = field(default_factory=list)   # {"type","id"}
    generic: bool = False
    specificity: float = 0.0

    def to_dict(self):
        return asdict(self)


@dataclass
class Link:
    source_type: str
    source_id: str
    source_label: str
    rel: str
    target_type: str
    target_id: str
    target_label: str
    method: str
    score: float
    relation: str | None = None     # SKOS-Relation (exactMatch, closeMatch, relatedMatch, …)
    count: int | None = None
    evidence: str | None = None
    status: str = "auto"            # auto | candidate

    def to_dict(self):
        return asdict(self)


def _message_title_parts(title: str) -> list[str]:
    parts = [title] + [p.strip() for p in title.split("/") if p.strip()]
    return list(dict.fromkeys(parts))


class Matcher:
    def __init__(self, ss: SchemaSet, docs: dict[str, MessageDoc], elements: dict[str, DataElement],
                 codelists: dict[str, Codelist], va: VA, focus_service: str | None = None,
                 scope_prefix: str | None = "4.23", mention_exclude: tuple[str, ...] = ("9.4",)):
        self.scope_prefix = scope_prefix
        self.ss, self.de, self.cl, self.va = ss, elements, codelists, va
        # Nur Nachrichtenstrukturen, deren XSD im WSDL-Satz enthalten ist. Das Archiv der
        # Nachrichtenstrukturen enthält meist alle Nachrichten des Systems (auch anderer Verfahren);
        # ohne XSD gibt es keinen Message-Knoten und keine Felder (Befund message_json_without_xsd).
        self.docs_all = docs
        self.docs = {c: d for c, d in docs.items() if c in ss.messages}
        self.focus = focus_service
        self.terms: dict[str, Term] = {}
        self.links: list[Link] = []
        self.findings: list[dict] = []

        vocab_texts = [b.text for b in va.blocks] + [s.title for s in va.sections.values()]
        vocab_texts += [d.name_de for d in elements.values()]
        vocab_texts += [c.meaning for cl in codelists.values() for c in cl.codes]
        self.lex = Lexicon(build_vocabulary(vocab_texts), va.abbreviation_map())
        # Glossar/Abkürzungsverzeichnis (9.4) ist bereits als Begriffsbestand erfasst
        excl = tuple(x + "." for x in mention_exclude)
        docs_idx = [(b.id, b.text) for b in va.blocks
                    if not (b.section_number + ".").startswith(excl)]
        docs_idx += [(f"title:{s.id}", f"{s.title}") for s in va.sections.values() if s.number != "0"]
        self.index = BlockIndex(self.lex, docs_idx)
        self.block_by_id = {b.id: b for b in va.blocks}

    # ---------------------------------------------------------------- Terme
    def _term(self, label: str, src_type: str, src_id: str, part: bool = False) -> Term | None:
        """part=True: der Term ist nur ein Bestandteil des Namens (Abkürzung im Servicenamen) – das Element bedeutet
        den Begriff nicht, es enthält ihn im Namen (Begriffsschicht: NAME_CONTAINS bzw. IN_CONTEXT_OF statt MEANS)."""
        label = display(label.strip())
        k = key(label)
        if not k:
            return None
        t = self.terms.get(k)
        if t is None:
            t = self.terms[k] = Term(id=f"term:{k.replace(' ', '_')}", label=label, key=k)
        src = {"type": src_type, "id": src_id, **({"part": True} if part else {})}
        if src not in t.sources:
            t.sources.append(src)
        return t

    def collect_terms(self):
        genutzte_cl: set[str] = set()
        for d in self.de.values():
            for n in d.names_de or {d.name_de}:
                self._term(n, "DataElement", d.de_id)
            genutzte_cl |= d.codelists
        for code, md in self.docs.items():
            for part in _message_title_parts(md.title):
                self._term(part, "Message", code)
        # Codeliste der Nachrichtentypen (Domäne, KG_NACHRICHTENTYP_CODELISTE): Bedeutung eines Codes = Titel der Nachricht;
        # KG_TITEL_TRENNER (regulärer Ausdruck) schneidet Zusätze ab (z. B. „Titel – EU-Name“)
        typ_cl = os.environ.get("KG_NACHRICHTENTYP_CODELISTE")
        trenner = os.environ.get("KG_TITEL_TRENNER")
        typen = {c.code: c.meaning for c in self.cl.get(typ_cl, Codelist("", "", "", [], False)).codes} if typ_cl else {}
        for code in self.ss.messages:
            if code in typen:
                de_part = re.split(trenner, typen[code])[0] if trenner else typen[code]
                for part in _message_title_parts(de_part):
                    self._term(part, "Message", code)
        if typ_cl:
            genutzte_cl.add(typ_cl)
        self.genutzte_cl = genutzte_cl
        for cid in sorted(genutzte_cl):
            cl = self.cl.get(cid)
            if not cl:
                continue
            self._term(cl.name, "Codelist", cid)
            for c in cl.codes:
                txt = re.sub(r"\s*\([^)]*\)\s*$", "", c.meaning)      # engl. Klammerzusatz weg
                txt = re.split(trenner, txt)[0] if trenner else txt
                if 0 < len(txt) <= 120:
                    self._term(txt, "Code", f"{cid}:{c.code}")
        # Servicenamen: Namensteile, die einer bekannten Abkürzung entsprechen (AusleiheFlv1 -> FLV).
        # Nur Abkürzungen, damit englische Namensteile (Free, Circulation, Standard) keine Scheintreffer erzeugen.
        abbrs = {a.lower(): a for c in self.va.concepts for a in c.abbreviations if len(a) >= 3}
        for sv in self.ss.services.values():
            for part in re.findall(r"[A-Z][a-z]+|[A-Z]+(?![a-z])", sv.short_name):
                if part.lower() in abbrs:
                    self._term(abbrs[part.lower()], "Service", sv.name, part=True)
        # Spezifität aus der Dokumentfrequenz der Stämme
        for t in self.terms.values():
            slots = self.lex.slots(t.label, expand=False)
            t.specificity = round(sum(self.index.idf(next(iter(s))) for s in slots), 3)
            if len(slots) == 1:
                # einzelnes, häufiges oder sehr kurzes Wort (Art, Code, Name, Ort, Ware, Status)
                x = next(iter(slots[0]))
                t.generic = self.index.df(x) > 0.01 * self.index.N or len(x) <= 4
        for t in self.terms.values():
            for s in t.sources:
                self.links.append(Link(s["type"], s["id"], "", "HAS_LABEL", "Term", t.id, t.label,
                                       "label", 1.0))

    # ------------------------------------------------- Term ↔ Begriff (SKOS)
    def match_concepts(self, fuzzy_threshold: float = 0.82):
        targets: list[tuple[str, str, str, str]] = []   # (type, id, label, form)
        for c in self.va.concepts:
            targets.append(("Concept", c.id, c.pref_label, "pref"))
            m = re.match(r"^(.*?)\s*\((.*)\)\s*$", c.pref_label)
            if m:
                targets.append(("Concept", c.id, m.group(1), "pref_part"))
                targets.append(("Concept", c.id, m.group(2), "pref_part"))
            for a in c.alt_labels:
                targets.append(("Concept", c.id, a, "alt"))
            for a in c.abbreviations:
                targets.append(("Concept", c.id, a, "abbr"))
        for s in self.va.id_structures:
            targets.append(("IdStructure", s["id"], s["name"], "pref"))
        for s in self.va.sections.values():
            if s.number != "0":
                targets.append(("Section", s.id, s.title, "title"))

        tkey = defaultdict(list)
        for tt in targets:
            k = key(tt[2])
            if k:
                tkey[k].append(tt)
        # gleiche Kompositateile ("Ausleihtheke" ~ "Theke der Ausleihe")
        def expset(label):
            return frozenset(x for s in self.lex.slots(label, expand=True) for x in s)
        texp = defaultdict(list)
        for tt in targets:
            if tt[3] != "abbr":
                e = expset(tt[2])
                if len(e) >= 2:
                    texp[e].append(tt)
        concept_label = {c.id: c.pref_label for c in self.va.concepts}
        seen = set()

        def add(t: Term, tt, method, relation, status="auto", score=None, ev=None):
            k = (t.id, tt[0], tt[1], method)
            if k in seen:
                return
            seen.add(k)
            label = concept_label.get(tt[1], tt[2])
            self.links.append(Link("Term", t.id, t.label, "MATCHES", tt[0], tt[1], label, method,
                                   score if score is not None else METHOD_SCORE[method], relation,
                                   evidence=ev or f"{tt[3]}: {tt[2]}", status=status))

        for t in self.terms.values():
            for tt in tkey.get(t.key, []):
                m = "abbreviation" if tt[3] == "abbr" else "exact"
                add(t, tt, m, "exactMatch")
            e = expset(t.label)
            if len(e) >= 2:
                for tt in texp.get(e, []):
                    if key(tt[2]) != t.key:
                        add(t, tt, "compound_equal", "closeMatch")
        # Term enthält Begriff als Teilphrase (z. B. "Kennung des Lesers" ⊃ "Leser")
        concept_slots = []
        for tt in targets:
            if tt[0] == "Section":
                continue
            sl = self.lex.slots(tt[2], expand=False)
            if sl and (len(sl) > 1 or self.index.df(next(iter(sl[0]))) <= 0.01 * self.index.N):
                concept_slots.append((tt, sl))
        for t in self.terms.values():
            tsl = self.lex.slots(t.label, expand=False)
            if len(tsl) < 2 or len(tsl) > 6:     # lange Codebedeutungen nicht als Begriff werten
                continue
            for tt, sl in concept_slots:
                if len(sl) >= len(tsl):
                    continue
                for i in range(len(tsl) - len(sl) + 1):
                    if all(sl[j] & tsl[i + j] for j in range(len(sl))):
                        add(t, tt, "contains_concept", "broadMatch")
                        break
        # unscharf: Zeichen-n-Gramme + Levenshtein, nur Kandidaten
        tl = [t for t in self.terms.values() if len(t.label) >= 5]
        cand = [tt for tt in targets if tt[3] != "abbr" and len(tt[2]) >= 5]
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), preprocessor=fold)
        vec.fit([t.label for t in tl] + [c[2] for c in cand])
        A, B = vec.transform([t.label for t in tl]), vec.transform([c[2] for c in cand])
        S = cosine_similarity(A, B, dense_output=False).tocsr()
        for i, t in enumerate(tl):
            row = S.getrow(i)
            for j, v in zip(row.indices, row.data):
                if v < fuzzy_threshold:
                    continue
                tt = cand[j]
                if key(tt[2]) == t.key:
                    continue
                r = fuzz.ratio(fold(t.label), fold(tt[2])) / 100
                add(t, tt, "fuzzy", "closeMatch", status="candidate",
                    score=round(0.5 * float(v) + 0.5 * r, 3),
                    ev=f"cos={v:.2f} ratio={r:.2f}: {tt[2]}")

    # ------------------------------------------------------ Term ↔ Absatz
    def match_mentions(self):
        for t in self.terms.values():
            plain = self.lex.slots(t.label, expand=False)
            if not plain:
                continue
            hits = {i: (m, via, n) for i, m, via, n in self.index.find(plain, window=6)}
            expanded = self.lex.slots(t.label, expand=True)
            used_exp = expanded != plain and len(expanded) > 1
            if used_exp:
                for i, m, via, n in self.index.find(expanded, window=4):
                    # zusätzlicher Treffer nur über die Kompositazerlegung
                    hits.setdefault(i, (f"{m}_compound", via, n))
            for i, (m, via, n) in hits.items():
                method = f"{m}_abbr" if via and not m.endswith("compound") else m
                did = self.index.ids[i]
                if did.startswith("title:"):
                    sid = did[6:]
                    s = self.va.sections[sid]
                    self.links.append(Link("Term", t.id, t.label, "MENTIONED_IN", "Section", sid,
                                           f"{s.number} {s.title}", method,
                                           METHOD_SCORE.get(method, 0.5), count=n,
                                           evidence="Kapitelüberschrift",
                                           status="candidate" if t.generic or m != "phrase" else "auto"))
                else:
                    b = self.block_by_id[did]
                    self.links.append(Link("Term", t.id, t.label, "MENTIONED_IN", "Block", did,
                                           b.citation or b.section_number, method,
                                           METHOD_SCORE.get(method, 0.5), count=n,
                                           evidence=_snippet(b.text, t.label),
                                           status="candidate" if t.generic or m != "phrase" else "auto"))

    # ------------------------------------------------------------ Codelisten
    def match_codelists(self):
        """Offizielle Codelisten ↔ in der VA beschriebene Codelisten (über Codewerte),
        sowie wörtliche Codes in VA-Absätzen."""
        for vc in self.va.codelists:
            vcodes = {c["code"] for c in vc.codes}
            best = []
            for cl in self.cl.values():
                codes = {c.code for c in cl.codes}
                if not codes:
                    continue
                inter = vcodes & codes
                if len(inter) < 2:
                    continue
                jac = len(inter) / len(vcodes | codes)
                cover = len(inter) / len(vcodes)
                # Bedeutungen vergleichen
                lab = {c["code"]: c.get("label") or "" for c in vc.codes}
                mean = {c.code: c.meaning for c in cl.codes}
                sim = sum(fuzz.token_set_ratio(fold(lab[x]), fold(mean[x])) for x in inter) / (100 * len(inter))
                score = round(0.4 * cover + 0.2 * jac + 0.4 * sim, 3)
                best.append((score, cl, jac, cover, sim))
            best.sort(key=lambda x: -x[0])
            for score, cl, jac, cover, sim in best[:3]:
                if score < 0.5:
                    continue
                self.links.append(Link("Codelist", cl.id, cl.name, "CORRESPONDS_TO", "VaCodelist", vc.id,
                                       vc.name, "code_overlap", score,
                                       relation="closeMatch" if score >= 0.8 else "relatedMatch",
                                       evidence=f"Abdeckung VA-Codes={cover:.2f} Jaccard={jac:.2f} Bedeutung={sim:.2f}",
                                       status="auto" if score >= 0.8 else "candidate"))
        # wörtliche Codes (nur markante Codes: Buchstaben+Ziffern, ≥3 Zeichen) aus für die Schnittstelle relevanten Listen
        pat_cache = {}
        for cid in sorted(self.genutzte_cl):
            cl = self.cl.get(cid)
            if not cl:
                continue
            for c in cl.codes:
                if len(c.code) < 3 or not (re.search(r"[A-Z]", c.code) and re.search(r"\d", c.code)):
                    continue
                rx = pat_cache.setdefault(c.code, re.compile(rf"(?<![\w-]){re.escape(c.code)}(?![\w-])"))
                for b in self.va.blocks:
                    n = len(rx.findall(b.text))
                    if n:
                        self.links.append(Link("Code", f"{cid}:{c.code}", c.meaning[:80], "LITERAL_IN",
                                               "Block", b.id, b.citation or b.section_number, "code_literal",
                                               0.6, count=n, evidence=_snippet(b.text, c.code),
                                               status="candidate"))

    # ------------------------------------------- Nachricht/Operation ↔ Kapitel
    def rank_sections_for_messages(self, top: int = 5, scope_prefix: str | None = None,
                                   k1: float = 1.2, b: float = 0.75):
        """BM25 über Kapitel (Überschrift dreifach gewichtet + direkte Absätze).

        Anfrage je Nachricht: Wörter des Nachrichtentitels (Kompositateile, Gewicht 3)
        + die 12 spezifischsten Wörter aus Datenelementen, die in höchstens 3 Nachrichten
        vorkommen (Gewicht 1). Mit scope_prefix (z. B. "4.23") zusätzlich eine Rangfolge
        nur innerhalb dieses Kapitels.
        """
        sec_text: dict[str, list[frozenset[str]]] = defaultdict(list)
        for s in self.va.sections.values():
            if s.number == "0":
                continue
            p, _ = self.lex.positions(s.title)
            sec_text[s.id] += p * 3
        for bl in self.va.blocks:
            p, _ = self.lex.positions(bl.text)
            sec_text[bl.section_id] += p
        tf = {sid: Counter(x for pos in P for x in pos) for sid, P in sec_text.items()}
        lens = {sid: len(P) for sid, P in sec_text.items()}
        avg = sum(lens.values()) / max(1, len(lens))
        N = len(tf)
        df = Counter(x for c in tf.values() for x in c)
        idf = {x: math.log(1 + (N - n + 0.5) / (n + 0.5)) for x, n in df.items()}
        msg_count = {d.de_id: len(d.messages) for d in self.de.values()}
        self.message_queries = {}
        results = {}
        for code, md in self.docs.items():
            q: Counter = Counter()
            for part in _message_title_parts(md.title)[1:] or [md.title]:
                for sl in self.lex.slots(part, expand=True):
                    q[next(iter(sl))] = 3
            el: Counter = Counter()
            for f in self.ss.messages[code].fields:
                if f.depth and f.de_id and msg_count.get(f.de_id, 99) <= 3 and f.name_de:
                    for sl in self.lex.slots(display(f.name_de), expand=True):
                        x = next(iter(sl))
                        if x in idf and x not in q:
                            el[x] = idf[x]
            for x, _ in el.most_common(12):
                q[x] = 1
            self.message_queries[code] = dict(q)

            def score(sid):
                c = tf[sid]
                return sum(w * idf[x] * c[x] * (k1 + 1) / (c[x] + k1 * (1 - b + b * lens[sid] / avg))
                           for x, w in q.items() if x in c)

            ranked = sorted(((score(sid), sid) for sid in tf), reverse=True)
            ranked = [r for r in ranked if r[0] > 0]
            results[code] = {"global": ranked[:top]}
            scopes = [("bm25", ranked)]
            if scope_prefix:
                sc_r = [r for r in ranked if (self.va.sections[r[1]].number + ".").startswith(scope_prefix + ".")]
                results[code]["scope"] = sc_r[:top]
                scopes.append(("bm25_scope", sc_r))
            for method, rr in scopes:
                mx = rr[0][0] if rr else 1
                for rank, (sc, sid) in enumerate(rr[:top], start=1):
                    s = self.va.sections[sid]
                    self.links.append(Link("Message", code, md.title, "DESCRIBED_IN", "Section", sid,
                                           f"{s.number} {s.title}", method, round(sc / mx, 3), count=rank,
                                           evidence=f"rang={rank} bm25={sc:.1f}", status="candidate"))
        return results

    def run(self):
        self.collect_terms()
        self.match_concepts()
        self.match_mentions()
        self.match_codelists()
        self.message_ranking = self.rank_sections_for_messages(scope_prefix=self.scope_prefix)
        return self


def _snippet(text: str, label: str, width: int = 90) -> str:
    words = [w for w in re.findall(r"\w+", label) if len(w) > 3] or [label]
    m = None
    for w in words:
        m = re.search(re.escape(w[: max(4, len(w) - 2)]), text, re.I)
        if m:
            break
    if not m:
        return text[: 2 * width].replace("\n", " ")
    a = max(0, m.start() - width)
    return ("…" if a else "") + text[a: m.end() + width].replace("\n", " ") + "…"
