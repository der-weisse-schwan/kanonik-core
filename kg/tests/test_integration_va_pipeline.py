# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Tests für das Zusammenspiel mit va_pipeline: gemeinsame VA-Knoten (--va-graph shared) und Brücke."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from kg.bridge import propose, write
from kg.graph import GraphBuilder


def _gb(mode):
    gb = GraphBuilder(mode)
    gb.node("Section", {"id": "doc:sec:4.2.1", "name": "4.2.1 Annahme", "number": "4.2.1"})
    gb.node("Concept", {"id": "doc:concept:leser", "name": "Leser", "prefLabel": "Leser"})
    gb.node("Term", {"id": "term:leser", "name": "Leser"})
    gb.rel("MATCHES", "Term", "term:leser", "Concept", "doc:concept:leser", {"method": "exact"}, key=("method",))
    return gb


def test_own_mode_unchanged():
    cy = _gb("own").cypher_load_csv()
    assert "MERGE (n:Section {id: r.id})" in cy
    assert "MATCH (b:Concept {id: r.dst})" in cy


def test_shared_mode_uses_va_pipeline_nodes():
    cy = _gb("shared").cypher_load_csv()
    # Schlüssel-Label wie in va_pipeline, zusätzliche Labels, keine Überschreibung vorhandener Werte
    assert "MERGE (n:DocumentPart {id: r.id})\nSET n:Section," in cy
    assert "MERGE (n:Knowledge {id: r.id})\nSET n:Concept," in cy
    assert "n.prefLabel = coalesce(n.prefLabel, r.prefLabel)" in cy
    assert "MATCH (b:Knowledge {id: r.dst})" in cy
    assert "CREATE CONSTRAINT knowledge_id IF NOT EXISTS FOR (n:Knowledge)" in cy
    assert "va_concept_id" not in cy
    # kg-eigene Knoten bleiben unverändert
    assert "MERGE (n:Term {id: r.id})" in cy


def _w(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def test_bridge_prefers_title_and_section(tmp_path):
    kgo, va = tmp_path / "kg", tmp_path / "va"
    _w(kgo / "schema" / "messages.csv", [
        {"message": "ORDACC", "title": "Annahme der Bestellung", "short": ""},
        {"message": "ORDREL", "title": "Freigabe", "short": ""}])
    _w(kgo / "schema" / "operations.csv", [
        {"service": "S", "operation": "processOrderAcceptance", "message": "ORDACC"},
        {"service": "S", "operation": "processOrderRelease", "message": "ORDREL"}])
    _w(kgo / "schema" / "data_elements.csv", [{"de_id": "1", "messages": json.dumps(["ORDACC", "ORDREL"])}])
    _w(kgo / "matching" / "terms.csv", [{"id": "term:bnr", "sources": json.dumps([{"type": "DataElement", "id": "1"}])}])
    _w(kgo / "matching" / "links.csv", [{"source_id": "term:bnr", "rel": "MATCHES", "target_type": "Concept",
                                         "target_id": "doc:concept:bnr", "status": "auto"}])
    _w(kgo / "matching" / "message_sections.csv", [{"source_id": "ORDACC", "target_id": "doc:sec:4.2.1",
                                                    "method": "bm25_scope", "count": "1"}])
    (va / "extraction").mkdir(parents=True)
    (va / "glossary.json").write_text(json.dumps({"concepts": [
        {"id": "doc:concept:bnr", "prefLabel": "Bestellnummer", "abbreviations": ["BNR"]}]}), encoding="utf-8")
    (va / "report.json").write_text(json.dumps({"doc_id": "doc"}), encoding="utf-8")
    (va / "extraction" / "4.2.1.json").write_text(json.dumps({"section_number": "4.2.1", "activities": [
        {"id": "A1", "label": "Teilnehmer über Annahme der Bestellung informieren", "performer": "Shop",
         "sends_to": ["Teilnehmer"], "outputs": ["Bestellnummer"]}], "events": []}), encoding="utf-8")
    links = propose(kgo, va)
    assert links[0]["message"] == "ORDACC" and links[0]["src"] == "doc:process:4.2.1:A1"
    assert links[0]["section_rank"] == 1 and links[0]["score"] > links[-1]["score"]
    write(links, kgo / "bridge")
    assert "MERGE (a)-[x:REALIZED_BY]->(m)" in (kgo / "bridge" / "bridge.cypher").read_text(encoding="utf-8")
