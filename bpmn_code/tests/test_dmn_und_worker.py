# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""BPMN ↔ DMN ↔ Code am erfundenen Beispiel „Kreditantrag“ (examples/kreditantrag): Business Rule Tasks, DMN mit
benötigter Entscheidung, Worker ohne type (Methodenname), abgeschalteter Worker, Execution Listener, Connector mit
Element-Vorlage, Start über lokale Konstante, Worker in Go. Eingebaut sind genau vier Fehler – die Prüfung findet genau
diese, ohne Fehlalarm."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[2]
KREDIT = Path(__file__).resolve().parents[2] / "examples" / "kreditantrag"


def _lauf(args, env):
    e = {k: v for k, v in os.environ.items() if not k.endswith("_DOMAIN")}
    e.update({"KANONIK_NO_MAKE_OUT": "1", "PYTHONPATH": os.pathsep.join([str(WURZEL), str(WURZEL / "kg")]), **env})
    r = subprocess.run([sys.executable, *map(str, args)], cwd=WURZEL, env=e, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]


@pytest.fixture(scope="module")
def lauf(tmp_path_factory):
    t = tmp_path_factory.mktemp("kredit")
    (t / "dom").mkdir()
    env = {"KANONIK_DOMAINS": str(t / "dom")}
    _lauf([WURZEL / "quellcode" / "java_leser.py", "--repo", KREDIT, "--out", t / "java.json"], env)
    _lauf([WURZEL / "bpmn_code" / "quelle.py", "--dateien", *sorted((KREDIT / "src/main/resources").iterdir()), "--out", t / "q.json"], env)
    _lauf([WURZEL / "bpmn_code" / "pruefen.py", "--bpmn-quelle", t / "q.json", "--java", t / "java.json", "--out", t / "p"], env)
    return {n: json.loads((t / f).read_text(encoding="utf-8")) for n, f in (("java", "java.json"), ("quelle", "q.json"),
                                                                           ("befunde", "p/befunde.json"))}


def test_genau_die_eingebauten_fehler(lauf):
    b = {(x["regel"], x["schluessel"]) for x in lauf["befunde"]["befunde"]}
    assert b == {("entscheidung_ohne_dmn", "dmn:konditionen"), ("dmn_ohne_aufruf", "dmn_frei:sonderfall"),
                 ("job_ohne_worker", "job:notify-customer"), ("variable_abweichend", "variable_abweichend:Variable antragsBetrag statt antragBetrag")}
    nw = next(x for x in lauf["befunde"]["befunde"] if x["regel"] == "job_ohne_worker")
    assert "enabled = false" in nw["beschreibung"] and nw["titel_en"] and nw["beschreibung_en"]


def test_bpmn_und_dmn_lesen(lauf):
    mod = {Path(m["datei"]).name: m for m in lauf["quelle"]["modelle"]}
    p = mod["kreditantrag.bpmn"]["prozesse"][0]
    e = {x["id"]: x for x in p["elemente"]}
    assert e["Risiko"]["entscheidung"] == {"id": "risiko", "ergebnis": "risiko"} and p["listener"] == ["audit-log"]
    assert e["Schufa"]["vorlage"] == "io.camunda.connectors.HttpJson.v2"
    d = {x["id"]: x for x in mod["risiko.dmn"]["entscheidungen"]}
    assert d["risiko"]["benoetigt"] == ["betragsklasse"] and d["betragsklasse"]["eingaben"][0]["variablen"] == ["antragsBetrag"]


def test_worker_erkennen(lauf):
    d = next(iter(lauf["java"]["dienste"].values()))
    m = {x["name"]: x for k in d["klassen"] for x in k["methoden"]}
    assert m["rejectApplication"]["worker"] == ["rejectApplication"]          # ohne type: Methodenname
    assert m["notifyCustomer"]["worker_aus"] == ["notify-customer"] and "worker" not in m["notifyCustomer"]
    assert m["stellen"]["startet"] == ["kreditantrag"]                          # lokale Konstante aufgelöst
    assert d["fremde_worker"][0]["typ"] == "archive-application" and d["fremde_worker"][0]["sprache"] == "go"
    assert "archive-application" in d["worker"] and "notify-customer" not in d["worker"]


def test_camunda7_alias_und_ausdruck(tmp_path):
    """Camunda 7: JavaDelegate mit Bean- und Klassenname – genutzt über einen Alias zählt; ${bean.methode()} zählt;
    Listener mit class; ein verwaister Delegate ergibt genau einen Befund."""
    (tmp_path / "src/main/java/x").mkdir(parents=True)
    (tmp_path / "src/main/resources").mkdir(parents=True)
    (tmp_path / "src/main/resources/p.bpmn").write_text('''<?xml version="1.0"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:camunda="http://camunda.org/schema/1.0/bpmn">
 <process id="p" isExecutable="true">
  <extensionElements><camunda:executionListener class="x.Hoerer" event="start"/></extensionElements>
  <startEvent id="s"/><serviceTask id="a" camunda:class="x.Genutzt"/>
  <serviceTask id="b" camunda:expression="${rechner.summe(execution)}"/><endEvent id="e"/>
 </process></definitions>''')
    for n in ("Genutzt", "Verwaist", "Hoerer"):
        (tmp_path / f"src/main/java/x/{n}.java").write_text(f'''package x;
import org.camunda.bpm.engine.delegate.*;
@Component("{n[0].lower() + n[1:]}")
public class {n} implements JavaDelegate, ExecutionListener {{
  public void execute(DelegateExecution e) {{ e.setVariable("v", 1); }}
  public void notify(DelegateExecution e) {{ e.setVariable("w", 1); }}
}}''')
    (tmp_path / "src/main/java/x/Rechner.java").write_text('''package x;
@Component("rechner")
public class Rechner { public int summe(Object e) { return 1; } }''')
    t = tmp_path / "o"
    t.mkdir()
    env = {"KANONIK_DOMAINS": str(t)}
    _lauf([WURZEL / "quellcode" / "java_leser.py", "--repo", tmp_path, "--out", t / "java.json"], env)
    _lauf([WURZEL / "bpmn_code" / "quelle.py", "--dateien", tmp_path / "src/main/resources/p.bpmn", "--out", t / "q.json"], env)
    _lauf([WURZEL / "bpmn_code" / "pruefen.py", "--bpmn-quelle", t / "q.json", "--java", t / "java.json", "--out", t / "p"], env)
    alle = json.loads((t / "p/befunde.json").read_text(encoding="utf-8"))["befunde"]
    befunde = [x["schluessel"] for x in alle if x["regel"] in ("worker_ohne_job", "job_ohne_worker")]
    assert [b.lower() for b in befunde] == ["worker:verwaist"], befunde


def test_kaputtes_xml_wird_befund(tmp_path):
    """Ein Modell, das kein gültiges XML ist, bricht die Prüfung nicht ab, sondern wird als Lücke gemeldet."""
    (tmp_path / "kaputt.bpmn").write_text('<definitions><process id="p" a="=if x then \\"a\\" else \\"b\\""/></definitions>')
    t = tmp_path / "o"
    t.mkdir()
    env = {"KANONIK_DOMAINS": str(t)}
    _lauf([WURZEL / "bpmn_code" / "quelle.py", "--dateien", tmp_path / "kaputt.bpmn", "--out", t / "q.json"], env)
    (t / "java.json").write_text('{"dienste": {}}')
    _lauf([WURZEL / "bpmn_code" / "pruefen.py", "--bpmn-quelle", t / "q.json", "--java", t / "java.json", "--out", t / "p"], env)
    b = json.loads((t / "p/befunde.json").read_text(encoding="utf-8"))["befunde"]
    assert [(x["regel"], x["schluessel"]) for x in b] == [("modell_unlesbar", "unlesbar:kaputt.bpmn")]
