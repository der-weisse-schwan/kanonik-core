# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Offener Kern: jede Funktion an einem erfundenen Beispielprojekt (examples/bestellung: Java, BPMN, Glossar) – so, wie ein
Nutzer ihn ohne Fachkonzept und ohne den geschlossenen Teil verwendet (Kommandozeilen in eigenen Prozessen).

  Java lesen (quellcode/java_leser.py --repo) -> java.json, Aufrufgraph -> aufrufe.json
  BPMN lesen (bpmn_code/quelle.py)            -> bpmn_quelle.json (auch Unterprozesse)
  Schnittstellen aus Code                     -> openapi.yaml, asyncapi.yaml
  BPMN ↔ Code prüfen (bpmn_code/pruefen.py)   -> befunde.json/.md (alle Regeln)
  Begriffe ↔ Schnittstelle (kg.cli --glossar) -> matching/begriffe.json/.md, SHACL, Graph für Neo4j
  Annahmen je Domäne (configuration/annahmen.yaml), Code-Herkunft (Permalink)
Läuft auch allein im Kern (ohne den geschlossenen Teil von Kanonik).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[2]
BEISPIEL = Path(__file__).resolve().parents[2] / "examples"             # erfundene Beispielprojekte (examples/)


def _lauf(args, cwd=WURZEL, env=None):
    e = {k: v for k, v in os.environ.items() if not k.endswith("_DOMAIN")}           # keine Domäne von außen
    e.update({"KANONIK_NO_MAKE_OUT": "1", "PYTHONPATH": os.pathsep.join([str(WURZEL), str(WURZEL / "kg")]), **(env or {})})
    r = subprocess.run([sys.executable, *map(str, args)], cwd=cwd, env=e, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    return r.stdout


@pytest.fixture(scope="module")
def ergebnis(tmp_path_factory):
    t = tmp_path_factory.mktemp("kern")
    leer = t / "domaenen"
    leer.mkdir()
    env = {"KANONIK_DOMAINS": str(leer)}
    _lauf([WURZEL / "quellcode" / "java_leser.py", "--repo", BEISPIEL, "--dienst", "shop=bestellung", "--out", t / "java.json"], env=env)
    _lauf([WURZEL / "bpmn_code" / "quelle.py", "--dateien", BEISPIEL / "bestellung/src/main/resources/bestellung.bpmn", "--out", t / "bpmn_quelle.json"],
          env=env)
    _lauf([WURZEL / "quellcode" / "schnittstellen_aus_code.py", "--java", t / "java.json", "--out", t], env=env)
    _lauf([WURZEL / "bpmn_code" / "pruefen.py", "--bpmn-quelle", t / "bpmn_quelle.json", "--java", t / "java.json",
           "--out", t / "pruefung"], env=env)
    _lauf(["-m", "kg.cli", "run", "--api", t / "openapi.yaml", t / "asyncapi.yaml", "--glossar", BEISPIEL / "bestellung" / "glossar.csv",
           "--out", t / "kg"], cwd=WURZEL / "kg", env=env)
    return t


def test_java_lesen(ergebnis):
    j = json.loads((ergebnis / "java.json").read_text(encoding="utf-8"))
    kl = {k["name"]: k for k in j["dienste"]["shop"]["klassen"]}
    assert {"ShopController", "PaymentWorker", "OrderRequest"} <= set(kl)
    m = {x["name"]: x for x in kl["PaymentWorker"]["methoden"]}
    assert m["chargeCard"]["annotationen"][0] == {"name": "JobWorker", "args": {"type": "charge-card"}}
    assert m["sendInvoice"]["sendet"] == ["InvoiceSent"] and "remaimingAmount" in m["chargeCard"]["liest_variablen"]
    assert any(x.get("startet") == ["bestellung-v2"] for x in kl["ShopController"]["methoden"])
    assert (ergebnis / "aufrufe.json").exists()                       # Aufrufgraph


def test_bpmn_lesen(ergebnis):
    q = json.loads((ergebnis / "bpmn_quelle.json").read_text(encoding="utf-8"))
    p = q["modelle"][0]["prozesse"][0]
    e = {x["id"]: x for x in p["elemente"]}
    assert p["id"] == "bestellung" and e["Bezahlen"]["job"] == "charge-card" and e["Archiv"]["in"] == "Nacharbeit"
    assert e["WarteZahlung"]["message"] == "PaymentReceived" and p["anmerkungen"][0]["element"] == "Gutschrift"


def test_schnittstellen_aus_code(ergebnis):
    import yaml
    oa = yaml.safe_load((ergebnis / "openapi.yaml").read_text(encoding="utf-8"))
    aa = yaml.safe_load((ergebnis / "asyncapi.yaml").read_text(encoding="utf-8"))
    assert "/api/bestellung" in oa["paths"] and "OrderRequest" in oa["components"]["schemas"]
    assert "OrderPlacedEvent" in json.dumps(aa)


def test_bpmn_code_pruefen(ergebnis):
    b = json.loads((ergebnis / "pruefung" / "befunde.json").read_text(encoding="utf-8"))["befunde"]
    regeln = {x["regel"] for x in b}
    assert regeln == {"start_ohne_modell", "job_ohne_worker", "worker_ohne_job", "nachricht_ohne_sender", "platzhalter",
                      "variable_abweichend", "benennung_abweichend", "feste_daten"}
    titel = {x["titel"] for x in b}
    assert "Job ship-goods hat keinen Worker" in titel and "Worker für refund-payment ohne Modell" in titel
    assert "Variable remaimingAmount statt remainingAmount" in titel and "Niemand sendet PaymentReceived" in titel
    assert not any("archive-order" in t for t in titel)                # Worker im Unterprozess gefunden
    assert all(x["anforderungen"] == [] and x["belege"] for x in b)     # ohne Fachkonzept keine Anforderungen
    md = (ergebnis / "pruefung" / "befunde.md").read_text(encoding="utf-8")
    assert md.startswith("# BPMN ↔ code: findings") and "B01" in md and "(`job_ohne_worker`)" in md


def test_begriffe_und_schnittstelle(ergebnis):
    g = json.loads((ergebnis / "kg" / "matching" / "begriffe.json").read_text(encoding="utf-8"))
    b = {x["begriff"]: x for x in g["begriffe"]}
    assert b["Bestellnummer"]["felder"] == ["InvoiceSent.orderId", "OrderPlacedEvent.orderId", "OrderRequest.orderId"]
    assert b["Bestellnummer"]["zuordnungen"][0]["sicherheit"] == "sicher" and b["Betrag"]["felder"] == ["OrderRequest.amount"]
    assert "Lieferschein" in g["ohne_gegenstueck"] and g["zahlen"]["begriffe"] == 6
    assert (ergebnis / "kg" / "matching" / "begriffe.md").read_text(encoding="utf-8").startswith("# Begriffe ↔ Schnittstelle")
    assert (ergebnis / "kg" / "shacl" / "shapes.ttl").exists() and (ergebnis / "kg" / "neo4j" / "load.cypher").exists()


def test_glossar_formate(tmp_path):
    sys.path.insert(0, str(WURZEL / "kg"))
    from kg.va import load_glossar
    (tmp_path / "g.yaml").write_text("begriffe:\n  - {begriff: Kunde, englisch: Customer, synonyme: [Käufer], abkuerzungen: KD}\n"
                                     "  - {begriff: Kunde}\n", encoding="utf-8")
    va = load_glossar(tmp_path / "g.yaml")
    assert [(c.pref_label, c.alt_labels, c.abbreviations) for c in va.concepts] == [("Kunde", ["Käufer", "Customer"], ["KD"])]
    (tmp_path / "g.csv").write_text("term,english,synonyms\nOrder,Bestellung,Auftrag|Order request\n", encoding="utf-8")
    assert load_glossar(tmp_path / "g.csv").concepts[0].alt_labels == ["Auftrag", "Order request", "Bestellung"]


def test_annahmen_und_herkunft(ergebnis, tmp_path):
    dom = tmp_path / "dom"
    (dom / "configuration").mkdir(parents=True)
    (dom / "domain.yaml").write_text("name: dom\n", encoding="utf-8")
    (dom / "configuration" / "annahmen.yaml").write_text("abgleich:\n  platzhalter_jobs: [noop, ship-goods]\n", encoding="utf-8")
    _lauf([WURZEL / "bpmn_code" / "pruefen.py", "--bpmn-quelle", ergebnis / "bpmn_quelle.json", "--java", ergebnis / "java.json",
           "--out", tmp_path / "p"], env={"KANONIK_DOMAINS": str(tmp_path), "KANONIK_DOMAIN": "dom"})
    b = json.loads((tmp_path / "p" / "befunde.json").read_text(encoding="utf-8"))["befunde"]
    assert not any(x["regel"] == "job_ohne_worker" for x in b)        # ship-goods laut Domäne ein Platzhalter-Job
    assert any(x["titel"] == "„Ship goods“ ist nur ein Platzhalter" for x in b)
    out = _lauf(["-c", "from kanonik.code_quelle import permalink; print(permalink({'url': 'https://github.com/a/b', 'commit': 'c1'}, "
                 "'x/Y.java', 7))"], env={"KANONIK_DOMAINS": str(tmp_path / "leer")})
    assert out.strip() == "https://github.com/a/b/blob/c1/x/Y.java#L7"
    out = _lauf(["-m", "kanonik.annahmen"], env={"KANONIK_DOMAINS": str(tmp_path / "leer")})
    assert "abgleich.platzhalter_jobs" in out
