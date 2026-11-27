# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Begriffsschicht im gemeinsamen Graphen (--va-graph shared): Terme werden Benennungen von Begriffen, keine Term-Knoten."""
from __future__ import annotations

import csv
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from kg.concepts import add_to_graph, build, english
from kg.graph import GraphBuilder
from kg.lexicon import Lexicon, build_vocabulary
from kg.matching import Link, Term
from kg.model import DataElement
from kg.va import VA, Concept

DOC = "doc"


def _va():
    # erfundenes Beispiel einer Bibliothek: Abkürzung mit englischem Klammerzusatz, Rolle, Grundwort
    cs = [Concept(f"{DOC}:concept:az", "AZ", [], [], "Zweigstelle, in der das Buch ausgeliehen wird "
                  "(Lending branch of the library)", ["glossar"], []),
          Concept(f"{DOC}:concept:leser", "Leser", [], [], "Person, die Bücher ausleiht", ["glossar"], []),
          Concept(f"{DOC}:concept:zweigstelle", "Zweigstelle", [], [], None, ["glossar"], [])]
    return VA(DOC, {}, [], cs, [], [], [], [])


def _matcher():
    texts = ["Ausleihzweigstelle Zweigstelle Ausleihe ausgeliehen Leser Bücher Leihschein Rückgabezweigstelle"]
    lex = Lexicon(build_vocabulary(texts), {})
    terms = {
        "ausleihzweigstell": Term("term:ausleihzweigstell", "Ausleihzweigstelle", "ausleihzweigstell",
                                  [{"type": "DataElement", "id": "50071"}]),
        "leser": Term("term:leser", "Leser", "leser", [{"type": "DataElement", "id": "10"}, {"type": "Message", "id": "M1"}]),
        "rot": Term("term:rot", "Rot", "rot", [{"type": "Code", "id": "C1:R"}]),
        "rueckgabezweigstell": Term("term:rueckgabezweigstell", "Rückgabezweigstelle", "rueckgabezweigstell",
                                    [{"type": "DataElement", "id": "20"}]),
    }
    links = [Link("Term", "term:leser", "Leser", "MATCHES", "Concept", f"{DOC}:concept:leser", "Leser", "exact", 1.0,
                  "exactMatch")]
    return SimpleNamespace(terms=terms, links=links, lex=lex)


def _elements():
    return {"50071": DataElement("50071", "Ausleihzweigstelle", "BRANCH OF LENDING", "element"),
            "10": DataElement("10", "Leser", "READER", "group"),
            "20": DataElement("20", "Rückgabezweigstelle", "BRANCH OF RETURN", "element")}


def test_english_label():
    assert english("BRANCH OF LENDING") == "Branch of lending"
    assert english("ISBN") == "ISBN" and english(None) is None


def test_terms_become_labels_of_concepts():
    lay = build(_matcher(), _va(), _elements())
    c = lay.concepts
    # sicherer Treffer: VA-Begriff bekommt englisches Label und Alias, kein neuer Begriff
    a = c[f"{DOC}:concept:leser"]
    assert a["prefLabelEn"] == "Reader" and "leser" in a["hiddenLabels"] and a["altLabels"] == []
    # ohne Treffer: Schnittstellenbegriff mit ID wie va_pipeline
    g = c[f"{DOC}:concept:ausleihzweigstelle"]
    assert g["prefLabel"] == "Ausleihzweigstelle" and g["prefLabelEn"] == "Branch of lending"
    assert g["origins"] == ["schnittstelle"]
    # Codebedeutung ohne Treffer: kein Begriff
    assert f"{DOC}:concept:rot" not in c
    means = {(m["src_type"], m["src"], m["concept"], m["status"]) for m in lay.means}
    assert ("DataElement", "10", f"{DOC}:concept:leser", "auto") in means
    assert ("Message", "M1", f"{DOC}:concept:leser", "auto") in means
    assert ("DataElement", "50071", f"{DOC}:concept:ausleihzweigstelle", "auto") in means
    assert not any(m["src_type"] == "Code" for m in lay.means)


def test_candidates_definition_and_compound_head():
    lay = build(_matcher(), _va(), _elements())
    links = {(l["type"], l["src"].split(":")[-1], l["dst"].split(":")[-1], l["method"], l["status"]) for l in lay.links}
    # englischer Klammerzusatz in der Definition von AZ
    assert ("EXACT_MATCH", "ausleihzweigstelle", "az", "definition_en", "candidate") in links
    # Grundwort ist ein Begriff
    assert ("BROADER", "ausleihzweigstelle", "zweigstelle", "compound_head", "candidate") in links
    assert ("BROADER", "ruckgabezweigstelle", "zweigstelle", "compound_head", "candidate") in links
    # Rückgabezweigstelle ist nicht AZ (englisch: return statt lending)
    assert not any(l[0] == "EXACT_MATCH" and l[1] == "ruckgabezweigstelle" for l in links)
    assert lay.stats["concepts_new"] == 2 and lay.stats["candidates"] >= 3


def test_shared_graph_without_terms():
    m, va = _matcher(), _va()
    lay = build(m, va, _elements())
    gb = GraphBuilder("shared")
    for d in _elements().values():
        gb.node("DataElement", {"id": d.de_id, "name": d.name_de})
    add_to_graph(gb, lay, m)
    cy = gb.cypher_load_csv()
    assert "Term" not in "".join(gb.nodes)
    assert "MERGE (n:Knowledge {id: r.id})\nSET n:Concept, n.name = coalesce(n.name, r.name)" in cy
    # Listen werden vereinigt, nicht überschrieben
    assert "n.altLabelsEn = coalesce(n.altLabelsEn, []) + [x IN coalesce(" in cy
    # kuratierter Status bleibt beim erneuten Laden
    assert "x.status = CASE WHEN x.curated THEN x.status ELSE r.status END" in cy
    assert "MATCH (a:DataElement {id: r.src}) MATCH (b:Knowledge {id: r.dst})\nMERGE (a)-[x:MEANS]->(b)" in cy


# ----------------------------------------------------------------- Namensbestandteile: Kontext statt Bedeutung
def test_name_rel_and_context():
    from kg.concepts import is_context, name_rel
    from kg.va import Concept
    fl = Concept("x:fl", "Fernleihverfahren (Interlibrary loan)", [], ["FL"], None, [], [])
    vm = Concept("x:vm", "Vormerkverfahren", [], ["VMV"], None, [], [])
    sys_ = Concept("x:bs", "Katalog der Bibliothek", [], [], None, [], [], ["system"])
    other = Concept("x:isbn", "Buchnummer", [], ["ISBN"], None, [], [])
    assert is_context(fl) and is_context(vm) and is_context(sys_) and not is_context(other)
    assert name_rel(False, fl) == "MEANS"
    assert name_rel(True, vm) == "IN_CONTEXT_OF" and name_rel(True, other) == "NAME_CONTAINS"


def test_graph_post_statement():
    from kg.concepts import ConceptLayer, add_to_graph
    from kg.graph import GraphBuilder

    class M:
        links = []
    gb = GraphBuilder("shared")
    lay = ConceptLayer()
    lay.means = [{"rel": "IN_CONTEXT_OF", "src_type": "Service", "src": "S1", "concept": "c", "method": "abbreviation",
                  "score": 0.95, "status": "auto", "term": "FL"}]
    add_to_graph(gb, lay, M())
    assert any(rs.rel == "IN_CONTEXT_OF" for rs in gb.rels.values())
    cy = gb.cypher_load_csv()
    assert "// Nachlauf" in cy and "MATCH (a)-[x:MEANS]->(c:Concept) WHERE x.curated IS NULL" in cy


def _code_allgemein(monkeypatch, allgemein):
    """„Code“ als allgemeines Wort – unabhängig von der Konfiguration einer Domäne (configuration/generic_terms.yaml)."""
    monkeypatch.setattr(allgemein, "words", lambda lang=None: {"code"})


def test_general_word_splits_data_elements(tmp_path, monkeypatch):
    """Allgemeines Wort „Code“ (configuration/generic_terms.yaml allgemein): spezifische Datenelemente eigener Begriff,
    übrige nur Vorschlag, keine englischen Synonyme am allgemeinen Begriff (kanonik.allgemein)."""
    pytest.importorskip("kanonik")
    from kanonik import allgemein, paths
    monkeypatch.setattr(paths, "CURATIONS", tmp_path / "curations.jsonl")
    allgemein._CUR.clear()
    _code_allgemein(monkeypatch, allgemein)
    texts = ["Code Kontrollergebnis Fehler"]
    m = SimpleNamespace(terms={"code": Term("term:code", "Code", "code", [{"type": "DataElement", "id": "50758"},
                                                                           {"type": "DataElement", "id": "50148"},
                                                                           {"type": "DataElement", "id": "1"}])},
                        links=[], lex=Lexicon(build_vocabulary(texts), {}))
    els = {"50758": DataElement("50758", "Code", "CONTROL RESULT CODE", "element"),
           "50148": DataElement("50148", "Code", "ERROR CODE", "element"),
           "1": DataElement("1", "Code", "CODE", "element")}
    lay = build(m, _va(), els)
    gen = lay.concepts[f"{DOC}:concept:code"]
    assert gen["allgemein"] is True and gen["altLabelsEn"] == [] and gen["prefLabelEn"] is None
    crc = lay.concepts[f"{DOC}:concept:code-control-result-code"]
    assert crc["prefLabel"] == "Code (Control result code)" and crc["prefLabelEn"] == "Control result code"
    assert crc["allgemeinVon"] == f"{DOC}:concept:code" and "allgemein" not in crc
    means = {(x["src"], x["concept"], x["status"], x["method"]) for x in lay.means}
    assert ("50758", f"{DOC}:concept:code-control-result-code", "auto", "schnittstelle_spezifisch") in means
    assert ("50148", f"{DOC}:concept:code-error-code", "auto", "schnittstelle_spezifisch") in means
    assert ("1", f"{DOC}:concept:code", "candidate", "allgemein") in means
    assert lay.stats["allgemein"] == ["Code"]
    # Graph: Erwähnungen des Wortes im Text werden keine Belege; alte Zuordnungen/Synonyme/Erwähnungen im Nachlauf entfernt
    m.links = [Link("Term", "term:code", "Code", "MENTIONED_IN", "Block", "doc:blk:texts-1", "Code", "text", 1.0, "")]
    gb = GraphBuilder("shared")
    for d in els.values():
        gb.node("DataElement", {"id": d.de_id, "name": d.name_de})
    add_to_graph(gb, lay, m)
    cy = gb.cypher_load_csv()
    assert not any(rs.rel == "MENTIONED_IN" for rs in gb.rels.values()) and any("x.via = 'schnittstelle'" in q and "DELETE x" in q for q in gb.post)
    assert any("SET c.altLabelsEn = []" in q for q in gb.post)
    # im Curator als allgemein markiert (Protokoll) wirkt auch ohne Konfiguration; zurückgenommen -> wie bisher
    (tmp_path / "curations.jsonl").write_text('{"node_id": "doc:concept:code", "changes": {"allgemein": {"old": true, "new": false}}}\n',
                                               encoding="utf-8")
    allgemein._CUR.clear()
    lay2 = build(m, _va(), els)
    assert lay2.concepts[f"{DOC}:concept:code"]["prefLabelEn"] == "Control result code"          # bisheriges Verhalten


def test_general_word_group_context(tmp_path, monkeypatch):
    """v62.6: allgemeines Wort „Code“ mit Feldgruppe: Begriff „Code (Kontrollergebnis)“ aus der deutschen Gruppenbenennung,
    englisch der spezifische Name oder „<Gruppe> code“; Oberbegriff „Code“ (BROADER); mehrere Gruppen ohne
    spezifischen Namen -> nur Vorschlag für „Code“; Begriff wie die Gruppe -> Vorschlag RELATED."""
    pytest.importorskip("kanonik")
    from collections import Counter

    from kanonik import allgemein, paths
    monkeypatch.setattr(paths, "CURATIONS", tmp_path / "curations.jsonl")
    allgemein._CUR.clear()
    _code_allgemein(monkeypatch, allgemein)
    src = [{"type": "DataElement", "id": i} for i in ("50758", "1", "2", "3")]
    m = SimpleNamespace(terms={"code": Term("term:code", "Code", "code", src)}, links=[],
                        lex=Lexicon(build_vocabulary(["Code Kontrollergebnis"]), {}))
    els = {"50758": DataElement("50758", "Code", "CONTROL RESULT CODE", "element", groups=Counter({("Kontrollergebnis", "CONTROL RESULT"): 2})),
           "1": DataElement("1", "Code", "CODE", "element", groups=Counter({("Zusätzliche Information", "ADDITIONAL INFORMATION"): 3})),
           "2": DataElement("2", "Code", "CODE", "element", groups=Counter({("Kontrollergebnis", "CONTROL RESULT"): 1})),
           "3": DataElement("3", "Code", "CODE", "element", groups=Counter({("A", "A"): 1, ("B", "B"): 1}))}
    va = _va()
    va.concepts.append(Concept(f"{DOC}:concept:kontrollergebnis", "Kontrollergebnis", [], [], None, ["glossar"], []))
    lay = build(m, va, els)
    kr = lay.concepts[f"{DOC}:concept:code-kontrollergebnis"]
    assert kr["prefLabel"] == "Code (Kontrollergebnis)" and kr["prefLabelEn"] == "Control result code"
    zi = lay.concepts[f"{DOC}:concept:code-zusatzliche-information"] if f"{DOC}:concept:code-zusatzliche-information" in lay.concepts \
        else next(c for c in lay.concepts.values() if c["prefLabel"] == "Code (Zusätzliche Information)")
    assert zi["prefLabelEn"] == "Additional information code" and zi["allgemeinVon"] == f"{DOC}:concept:code"
    means = {(x["src"], x["concept"], x["status"]) for x in lay.means}
    assert ("50758", kr["id"], "auto") in means and ("2", kr["id"], "auto") in means
    assert ("3", f"{DOC}:concept:code", "candidate") in means
    links = {(l["type"], l["src"], l["dst"], l["status"]) for l in lay.links}
    assert ("BROADER", kr["id"], f"{DOC}:concept:code", "auto") in links
    assert ("RELATED", kr["id"], f"{DOC}:concept:kontrollergebnis", "candidate") in links
    gb = GraphBuilder("shared")
    add_to_graph(gb, lay, m)
    assert any("c.allgemeinVon IS NOT NULL AND NOT c.id IN" in q and "DETACH DELETE c" in q for q in gb.post)
