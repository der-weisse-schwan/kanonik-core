# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Begriffsschicht für den gemeinsamen Graphen (--va-graph shared): ein Begriff, viele Benennungen.

Im eigenen Graphen (--va-graph own) bleiben die Term-Knoten wie bisher. Im gemeinsamen Graphen mit va_pipeline gibt
es keine Term-Knoten; die Schnittstellenelemente zeigen direkt auf Begriffe:

  (DataElement|Message|Service|Codelist|Code)-[:MEANS {method, score, status}]->(Concept)
  (Service)-[:NAME_CONTAINS {method, score, status}]->(Concept)    Name enthält den Begriff nur als Bestandteil
  (Service)-[:IN_CONTEXT_OF {method, score, status}]->(Concept)    ... und der Begriff ist ein Verfahren/System
                          (ProcessOrderStandard1 -> Order: Kontext, keine Bedeutung)

Abbildung je Term (normalisierte deutsche Benennung aus der Schnittstelle):
  sicherer Treffer        exact, abbreviation, compound_equal (status auto) -> der VA-Begriff. Abweichende Benennung
                          wird Synonym (altLabels), die englische Benennung des Datenelements englisches Label
                          (prefLabelEn bzw. altLabelsEn), der normalisierte Schlüssel ein verdecktes Label (hiddenLabels).
  sonst                   Schnittstellenbegriff mit derselben ID-Bildung wie va_pipeline (<doc>:concept:<slug>): heißt
                          ein Begriff der Kapitelextraktionen genauso, ist es derselbe Knoten. Herkunft 'schnittstelle'.
                          Codebedeutungen ohne sicheren Treffer bekommen keinen eigenen Begriff (Werte, keine Begriffe).
Vorschläge (status candidate; in curator bestätigen oder ablehnen):
  EXACT_MATCH   gleichbedeutend: unscharfer Treffer (fuzzy); die Definition eines VA-Begriffs beschreibt die Benennung
                (definition) oder ihr englischer Klammerzusatz entspricht der englischen Benennung (definition_en)
  BROADER       Grundwort eines Kompositums ist ein Begriff ("Ausleihtheke" -> "Theke", compound_head)
  RELATED       Benennung enthält einen Begriff ("Kennung des Lesers" -> "Leser"; status auto)
Ein bestätigtes EXACT_MATCH zwischen zwei Begriffen führt beim Einspielen der Kuration (curator/replay_links.py)
die Knoten zusammen.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .text import STOP, fold, key, stem
from .va import slug

SAFE_METHODS = {"exact": 1.0, "abbreviation": 0.95, "compound_equal": 0.9}
# Begriff als Kontext (Verfahren, System): Kategorie aus Glossar/Fachwissen oder Benennung
CONTEXT_CATEGORIES = {"system", "procedure", "verfahren"}
CONTEXT_LABEL = re.compile(r"verfahren\b|verfahren\s|system\b|system\s", re.I)


def _system_name() -> str | None:
    """Name des Systems der Domäne (texte.system) – auch er ist Kontext, keine Bedeutung."""
    try:
        from kanonik import texte
        return texte.text("system") or None
    except Exception:  # noqa: BLE001  (kg ohne kanonik)
        return None
NAME_RELS = ("MEANS", "NAME_CONTAINS", "IN_CONTEXT_OF")


def is_context(concept) -> bool:
    """Verfahren oder System: Kategorie (system, procedure) oder Benennung (…verfahren, …system, Name des Systems)."""
    if not concept:
        return False
    if CONTEXT_CATEGORIES & {str(c).lower() for c in (getattr(concept, "categories", None) or [])}:
        return True
    sysname = _system_name()
    return any(CONTEXT_LABEL.search(x or "") or (sysname and re.match(rf"{re.escape(sysname)}\b", x or "", re.I))
               for x in [concept.pref_label, *concept.alt_labels])


def name_rel(part: bool, concept) -> str:
    """Beziehung Schnittstellenelement -> Begriff: ganzer Name -> MEANS; Namensbestandteil -> IN_CONTEXT_OF bei
    Verfahren/System, sonst NAME_CONTAINS."""
    if not part:
        return "MEANS"
    return "IN_CONTEXT_OF" if is_context(concept) else "NAME_CONTAINS"
EN_PAREN = re.compile(r"\(([A-Za-z][A-Za-z ,/\-]{5,})\)")
LINK_TYPES = ("EXACT_MATCH", "BROADER", "RELATED")


@dataclass
class ConceptLayer:
    concepts: dict[str, dict] = field(default_factory=dict)        # id -> Zeile (nur Ergänzungen bei VA-Begriffen)
    means: list[dict] = field(default_factory=list)                # src_type, src, concept, method, score, status
    links: list[dict] = field(default_factory=list)                # type, src, dst, method, score, status, evidence
    term_concepts: dict[str, list[str]] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


def english(s: str | None) -> str | None:
    """'LENDING DESK OF THE BRANCH' -> 'Lending desk of the branch'."""
    s = " ".join((s or "").split())
    if not s:
        return None
    return s[:1] + s[1:].lower() if s.isupper() and len(s) > 4 else s


def _add(lst: list, v, *, ci: bool = True):
    if not v:
        return
    if (v.casefold() if ci else v) not in {(x.casefold() if ci else x) for x in lst}:
        lst.append(v)


def _stems(text: str) -> set[str]:
    return {stem(w) for w in fold(text).split() if w not in STOP and len(w) > 1}


def build(m, va, elements: dict, neue_begriffe: bool = True) -> ConceptLayer:
    """m: Matcher nach run(); va: VA; elements: Datenelemente (für die englischen Benennungen).
    neue_begriffe=False (Code First): keine neuen Begriffe aus Feldnamen des Codes („body“, „id“, „type“), nur
    Verknüpfungen mit Begriffen, die es schon gibt."""
    lay = ConceptLayer()
    doc = va.doc_id
    va_by_id = {c.id: c for c in va.concepts}
    va_labels = {c.id: {x.casefold() for x in [c.pref_label, *c.alt_labels, *c.abbreviations] if x} for c in va.concepts}

    safe: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)
    fuzzy: dict[str, list] = defaultdict(list)
    contains: dict[str, list] = defaultdict(list)
    for l in m.links:
        if l.rel != "MATCHES" or l.target_type != "Concept":
            continue
        if l.status == "auto" and l.method in SAFE_METHODS:
            if l.target_id not in safe[l.source_id] or safe[l.source_id][l.target_id][1] < l.score:
                safe[l.source_id][l.target_id] = (l.method, l.score)
        elif l.method == "fuzzy":
            fuzzy[l.source_id].append(l)
        elif l.method == "contains_concept":
            contains[l.source_id].append(l)

    def row(cid: str, label: str, new: bool) -> dict:
        r = lay.concepts.get(cid)
        if r is None:
            r = lay.concepts[cid] = {"id": cid, "name": label, "prefLabel": label, "altLabels": [], "prefLabelEn": None,
                                     "altLabelsEn": [], "hiddenLabels": [], "origins": ["schnittstelle"],
                                     "quelle": "schnittstelle", "status": "extracted"}
            r["_new"] = new
        return r

    def english_names(t) -> list[str]:
        out: list[str] = []
        for s in t.sources:
            if s["type"] == "DataElement" and str(s["id"]) in elements:
                _add(out, english(elements[str(s["id"])].name_en))
        return out

    new_ids: set[str] = set()
    for t in m.terms.values():
        types = {s["type"] for s in t.sources}
        hits = safe.get(t.id, {})
        if not neue_begriffe:
            hits = {cid: h for cid, h in hits.items() if cid in va_by_id}
            if not hits:
                continue
        elif types & {"DataElement"} and _general(t, hits, doc):
            _split_general(lay, t, hits, doc, va_by_id, elements, row, new_ids)
            continue
        if hits:
            cids = {cid: hits[cid] for cid in hits}
        else:
            if types <= {"Code"}:
                continue                                    # Codebedeutung ohne sicheren Treffer: kein Begriff
            cid = f"{doc}:concept:{slug(t.label)}"
            cids = {cid: ("same_id", 1.0) if cid in va_by_id else ("schnittstelle", 1.0)}
        lay.term_concepts[t.id] = list(cids)
        en = english_names(t)
        for cid, (method, score) in cids.items():
            is_va = cid in va_by_id
            r = row(cid, va_by_id[cid].pref_label if is_va else t.label, not is_va)
            if not is_va:
                new_ids.add(cid)
            if is_va and t.label.casefold() not in va_labels[cid]:
                _add(r["altLabels"], t.label)
            elif not is_va and t.label != r["prefLabel"]:
                _add(r["altLabels"], t.label)
            _add(r["hiddenLabels"], t.key, ci=False)
            for e in en:
                if r["prefLabelEn"] is None:
                    r["prefLabelEn"] = e
                elif e.casefold() != r["prefLabelEn"].casefold():
                    _add(r["altLabelsEn"], e)
            for s in t.sources:
                if s["type"] == "Code" and not hits:
                    continue
                lay.means.append({"rel": name_rel(bool(s.get("part")), va_by_id.get(cid)),
                                  "src_type": s["type"], "src": str(s["id"]), "concept": cid, "method": method,
                                  "score": score, "status": "auto", "term": t.label})
        if not hits:
            src = next(iter(cids))
            for l in fuzzy.get(t.id, []):
                if l.target_id != src:
                    lay.links.append({"type": "EXACT_MATCH", "src": src, "dst": l.target_id, "method": "fuzzy",
                                      "score": l.score, "status": "candidate", "evidence": l.evidence})
        for l in contains.get(t.id, []):
            for cid in cids:
                if l.target_id != cid:
                    lay.links.append({"type": "RELATED", "src": cid, "dst": l.target_id, "method": "contains_concept",
                                      "score": l.score, "status": "auto", "evidence": l.evidence})

    _definition_candidates(lay, va, new_ids, m.lex)
    _compound_heads(lay, va)
    # doppelte Vorschläge (gleiches Paar, gleicher Typ) zusammenfassen: höchster Score
    best: dict[tuple, dict] = {}
    for l in lay.links:
        k = (l["type"], l["src"], l["dst"])
        if k not in best or best[k]["score"] < l["score"]:
            best[k] = l
    lay.links = list(best.values())
    for r in lay.concepts.values():
        r.pop("_new", None)
    general = sorted(set(lay.stats.get("allgemein") or []))
    lay.stats = {"allgemein": general, "concepts_total": len(lay.concepts), "concepts_new": len(new_ids),
                 "concepts_va": len(lay.concepts) - len(new_ids), "means": len(lay.means),
                 "links": {t: sum(1 for l in lay.links if l["type"] == t) for t in LINK_TYPES},
                 "candidates": sum(1 for l in lay.links if l["status"] == "candidate")}
    return lay


def _general(t, hits: dict, doc: str) -> bool:
    """Allgemeines Wort (configuration/generic_terms.yaml allgemein bzw. im Curator markiert): kanonik.allgemein."""
    try:
        from kanonik import allgemein
    except ImportError:                                  # kg ohne kanonik
        return False
    cid = next(iter(hits), None) or f"{doc}:concept:{slug(t.label)}"
    return allgemein.label_general(t.label, cid)


def _group(d) -> tuple[str, str] | None:
    """Einzige Feldgruppe eines Datenelements (deutsche, englische Benennung); mehrere verschiedene -> None."""
    gs = {}
    for (de, en), _n in (getattr(d, "groups", None) or {}).items():
        if de and de.casefold() not in gs:
            gs[de.casefold()] = (de, en)
    return next(iter(gs.values())) if len(gs) == 1 else None


def _split_general(lay: ConceptLayer, t, hits: dict, doc: str, va_by_id: dict, elements: dict, row, new_ids: set):
    """Datenelemente mit allgemeinem deutschen Namen („Code“) bekommen einen eigenen Begriff aus dem Kontext:
      - kommt das Element in genau einer Feldgruppe vor: „Code (Kontrollergebnis)“ nach der deutschen Gruppenbenennung;
        englisch der eigene, spezifische Name („Control result code“) oder „<Gruppe englisch> code“
      - sonst mit eigenem, spezifischem englischen Namen: „Code (Control result code)“
      - sonst (mehrere Gruppen, kein spezifischer Name) nur ein Vorschlag (candidate) für den allgemeinen Begriff.
    Der spezifische Begriff ist dem allgemeinen untergeordnet (BROADER, allgemeinVon); heißt ein Begriff wie die Gruppe
    („Kontrollergebnis“), kommt ein Vorschlag RELATED dazu. Der allgemeine Begriff bekommt keine englischen Synonyme."""
    from kanonik import allgemein
    gen_cid = next(iter(hits), None) or f"{doc}:concept:{slug(t.label)}"
    gen_en = allgemein.words("en") | {allgemein.norm(t.label)}
    by_label: dict[str, str] = {}
    for c in va_by_id.values():
        if c.pref_label:
            by_label.setdefault(c.pref_label.casefold(), c.id)
    concepts = []
    for s in t.sources:
        if s["type"] == "Code":
            continue                                     # Codebedeutungen: Werte, keine Begriffe
        if s["type"] != "DataElement":                    # Nachricht, Dienst, Codeliste mit allgemeinem Namen: nur Vorschlag
            r = row(gen_cid, va_by_id[gen_cid].pref_label if gen_cid in va_by_id else t.label, gen_cid not in va_by_id)
            r[allgemein.FIELD] = True
            lay.means.append({"rel": name_rel(bool(s.get("part")), va_by_id.get(gen_cid)), "src_type": s["type"], "src": str(s["id"]),
                              "concept": gen_cid, "method": "allgemein", "score": 0.5, "status": "candidate", "term": t.label})
            if gen_cid not in concepts:
                concepts.append(gen_cid)
            continue
        d = elements.get(str(s["id"]))
        raw_en = english(d.name_en) if d else None
        en = raw_en if raw_en and allgemein.norm(raw_en) not in gen_en else None
        grp = _group(d) if d else None
        if grp:
            g_de, g_en = grp
            cid = f"{doc}:concept:{slug(t.label + ' ' + g_de)}"
            label = f"{t.label} ({g_de})"
            label_en = en or (f"{english(g_en)} {(raw_en or t.label).lower()}" if g_en else None)
            method = "schnittstelle_gruppe"
        elif en:
            cid, label, label_en, method = f"{doc}:concept:{slug(t.label + ' ' + en)}", f"{t.label} ({en})", en, "schnittstelle_spezifisch"
        else:
            cid = None
        if cid:
            r = row(cid, label, cid not in va_by_id)
            if label_en:
                if r["prefLabelEn"] is None:
                    r["prefLabelEn"] = label_en
                elif label_en.casefold() != r["prefLabelEn"].casefold():
                    _add(r["altLabelsEn"], label_en)
            r["allgemeinVon"] = gen_cid
            _add(r["hiddenLabels"], t.key, ci=False)
            if cid not in va_by_id:
                new_ids.add(cid)
            g = row(gen_cid, va_by_id[gen_cid].pref_label if gen_cid in va_by_id else t.label, gen_cid not in va_by_id)
            g[allgemein.FIELD] = True                       # Oberbegriff muss als Knoten da sein (BROADER)
            if gen_cid not in va_by_id:
                new_ids.add(gen_cid)
            lay.means.append({"rel": "MEANS", "src_type": "DataElement", "src": str(s["id"]), "concept": cid,
                              "method": method, "score": 1.0, "status": "auto", "term": t.label})
            lay.links.append({"type": "BROADER", "src": cid, "dst": gen_cid, "method": "allgemein", "score": 1.0,
                              "status": "auto", "evidence": f"{label} -> {t.label}"})
            ctx = by_label.get(grp[0].casefold()) if grp else None
            if ctx and ctx not in (cid, gen_cid):
                lay.links.append({"type": "RELATED", "src": cid, "dst": ctx, "method": "feldgruppe", "score": 0.8,
                                  "status": "candidate", "evidence": f"Feldgruppe {grp[0]}"})
        else:
            cid = gen_cid
            r = row(cid, va_by_id[cid].pref_label if cid in va_by_id else t.label, cid not in va_by_id)
            if cid not in va_by_id:
                new_ids.add(cid)
            lay.means.append({"rel": "MEANS", "src_type": "DataElement", "src": str(s["id"]), "concept": cid,
                              "method": "allgemein", "score": 0.5, "status": "candidate", "term": t.label})
        if cid == gen_cid:
            r[allgemein.FIELD] = True
        if cid not in concepts:
            concepts.append(cid)
    lay.term_concepts[t.id] = concepts
    lay.stats.setdefault("allgemein", []).append(t.label)


def _definition_candidates(lay: ConceptLayer, va, new_ids: set[str], lex):
    """Neue Schnittstellenbegriffe, die ein VA-Begriff nur über seine Definition beschreibt (z. B. AT:
    'Theke, an der die Bücher … ausgegeben werden (Lending desk of the branch)')."""
    defs = []
    for c in va.concepts:
        if not c.definition or len(c.definition) > 400:
            continue
        en = [p for p in EN_PAREN.findall(c.definition) if not re.search(r"[äöüÄÖÜß]", p)]
        words = [stem(w) for w in fold(c.definition).split() if w not in STOP and len(w) > 1]
        defs.append((c, set(words), en, words[0] if words else None))
    for cid in new_ids:
        r = lay.concepts[cid]
        parts = [x for sl in lex.slots(r["prefLabel"], expand=True) for x in sorted(sl)][:6]
        for c, dst, en, first in defs:
            if c.id == cid:
                continue
            ev = None
            if r["prefLabelEn"]:
                a = _en_tokens(r["prefLabelEn"])
                for p in en:
                    b = _en_tokens(p)
                    jac = len(a & b) / len(a | b) if a | b else 0
                    if jac >= 0.6:
                        ev = ("definition_en", round(0.5 + 0.4 * jac, 3), f"{r['prefLabelEn']} ~ ({p})")
                        break
            # Definition beginnt mit dem Grundwort und nennt die übrigen Teile ("Theke, an der ausgeliehen
            # wird" für "Ausleihtheke")
            if ev is None and len(parts) >= 2 and len(dst) <= 25 and first and _has_prefix(parts[-1], {first}) \
                    and all(_has_prefix(x, dst) for x in parts[:-1]):
                ev = ("definition", 0.6, f"{r['prefLabel']} ~ Definition von {c.pref_label}: {c.definition[:120]}")
            if ev:
                lay.links.append({"type": "EXACT_MATCH", "src": cid, "dst": c.id, "method": ev[0], "score": ev[1],
                                  "status": "candidate", "evidence": ev[2]})


def _en_tokens(s: str) -> set[str]:
    return {w for w in fold(s).split() if w not in STOP and len(w) > 2}


def _has_prefix(x: str, stems: set[str], n: int = 5) -> bool:
    p = x[:max(n, len(x) - 2)]
    return any(s.startswith(p) or x.startswith(s[:max(n, len(s) - 1)]) for s in stems if len(s) >= n)


def _compound_heads(lay: ConceptLayer, va):
    """BROADER-Vorschläge: Grundwort eines Kompositums ist selbst ein Begriff ('Ausleihtheke' -> 'Theke')."""
    labels: dict[str, set[str]] = defaultdict(set)              # gefaltetes Einzelwort -> Begriffe
    for c in va.concepts:
        for x in [c.pref_label, *c.alt_labels]:
            f = fold(x)
            if f and " " not in f:
                labels[f].add(c.id)
    for r in lay.concepts.values():
        for x in [r["prefLabel"], *r["altLabels"]]:
            f = fold(x)
            if f and " " not in f:
                labels[f].add(r["id"])
    heads = {f: ids for f, ids in labels.items() if len(f) >= 6}
    for f, ids in labels.items():
        if len(f) < 10:
            continue
        for i in range(4, len(f) - 5):
            tail = f[i:]
            if tail in heads:
                for a in ids:
                    for b in heads[tail]:
                        if a != b:
                            lay.links.append({"type": "BROADER", "src": a, "dst": b, "method": "compound_head",
                                              "score": 0.6, "status": "candidate",
                                              "evidence": f"Grundwort: {f[:i]}|{tail}"})
                break                                           # längstes Grundwort


def write_csv(lay: ConceptLayer, folder, writer):
    """concepts.csv, means.csv, concept_links.csv (Listen als JSON wie die übrigen Exporte)."""
    writer(folder / "concepts.csv", list(lay.concepts.values()))
    writer(folder / "means.csv", lay.means)
    writer(folder / "concept_links.csv", lay.links)


def add_to_graph(gb, lay: ConceptLayer, m):
    """Begriffsschicht in den GraphBuilder (nur va_mode shared). Gruppe InterfaceConcept wird dort auf Knowledge:Concept
    abgebildet; Listen werden vereinigt, Einzelwerte nur gesetzt, wenn sie fehlen."""
    for r in lay.concepts.values():
        gb.node("InterfaceConcept", r, {"altLabels": "list", "altLabelsEn": "list", "hiddenLabels": "list", "origins": "list"})
    for cid in sorted(c["id"] for c in lay.concepts.values() if c.get("allgemein")):
        # allgemeines Wort: frühere automatische Zuordnungen und englische Synonyme aus Datenelementen entfernen
        # (kuratierte bleiben); die Zuordnungen kommen neu als Vorschlag bzw. an den spezifischen Begriff
        q = json.dumps(cid)
        gb.post.append(f"MATCH (:DataElement)-[x:MEANS]->(c:Concept {{id:{q}}}) WHERE x.curated IS NULL AND x.method <> 'allgemein' DELETE x")
        gb.post.append(f"MATCH (c:Concept {{id:{q}}}) WHERE NOT 'altLabelsEn' IN coalesce(c.curatedProps, []) SET c.altLabelsEn = []")
        # Erwähnungen des Wortes im Text sind für ein allgemeines Wort keine Belege
        gb.post.append(f"MATCH (c:Concept {{id:{q}}})-[x:MENTIONED_IN|MATCHES]->(:DocumentPart) WHERE x.via = 'schnittstelle' "
                       "AND x.curated IS NULL DELETE x")
    split = sorted(c["id"] for c in lay.concepts.values() if c.get("allgemeinVon"))
    if split:
        # spezifische Begriffe früherer Läufe, die es so nicht mehr gibt (v62.6: „Code (Control result code)“ ->
        # „Code (Kontrollergebnis)“): entfernen, wenn nichts an ihnen kuratiert ist
        gb.post.append(f"MATCH (c:Concept) WHERE c.allgemeinVon IS NOT NULL AND NOT c.id IN {json.dumps(split, ensure_ascii=False)} "
                       "AND size(coalesce(c.curatedProps, [])) = 0 AND NOT 'curator' IN coalesce(c.origins, []) AND coalesce(c.status, '') <> 'confirmed' "
                       "OPTIONAL MATCH (c)-[x]-() WITH c, count(x.curated) AS k WHERE k = 0 DETACH DELETE c")
    for x in lay.means:
        gb.rel(x.get("rel") or "MEANS", x["src_type"], x["src"], "InterfaceConcept", x["concept"],
               {"method": x["method"], "score": x["score"], "status": x["status"]}, types={"score": "float"},
               keep_curated=True)
    if any(x.get("rel") in ("NAME_CONTAINS", "IN_CONTEXT_OF") for x in lay.means):
        # frühere Läufe haben Namensbestandteile als MEANS geladen: ungeprüfte Kanten entfernen (kuratierte bleiben)
        gb.post.append("MATCH (a)-[x:MEANS]->(c:Concept) WHERE x.curated IS NULL "
                       "AND ((a)-[:NAME_CONTAINS]->(c) OR (a)-[:IN_CONTEXT_OF]->(c)) DELETE x")
    for l in lay.links:
        gb.rel(l["type"], "InterfaceConcept", l["src"], "InterfaceConcept", l["dst"],
               {"method": l["method"], "score": l["score"], "status": l["status"], "evidence": l["evidence"]},
               types={"score": "float"}, keep_curated=True)
    # Erwähnungen und Kapitelüberschriften: vom Term auf seine Begriffe übertragen
    tmap = {"Section": "Section", "Block": "TextBlock", "IdStructure": "IdentifierStructure"}
    for l in m.links:
        if l.rel not in ("MENTIONED_IN", "MATCHES") or l.target_type not in tmap:
            continue
        cids = lay.term_concepts.get(l.source_id, [])
        if any((lay.concepts.get(c) or {}).get("allgemein") for c in cids):
            continue                    # allgemeines Wort: Erwähnungen im Text sind Belege weder für „Code“ noch für „Code (…)“
        for cid in cids:
            gb.rel(l.rel, "InterfaceConcept", cid, tmap[l.target_type], l.target_id,
                   {"method": l.method, "score": l.score, "status": l.status, "relation": l.relation, "count": l.count,
                    "evidence": l.evidence, "via": "schnittstelle"}, key=("method",),
                   types={"score": "float", "count": "int"})
