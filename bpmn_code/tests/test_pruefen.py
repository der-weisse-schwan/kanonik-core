# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""BPMN ↔ Code prüfen (offener Kern): Regeln an kleinen Eingaben, ohne Dateien."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bpmn_code.pruefen import ModellCode, bericht, stamm, tokens  # noqa: E402


def _kl(name, methoden, datei="A.java"):
    return {"name": name, "datei": datei, "felder": [], "methoden": [{"annotationen": [], "parameter": [], **m} for m in methoden]}


def _mc(elemente, klassen, tmp_path):
    q = {"modelle": [{"datei": "p.bpmn", "prozesse": [{"id": "P", "elemente": elemente, "fluesse": []}]}]}
    return ModellCode(tmp_path, quelle=q, code={"dienste": {"d": {"klassen": klassen}}})


def test_jobs_und_worker(tmp_path):
    w = lambda t: {"name": t.replace("-", ""), "annotationen": [{"name": "JobWorker", "args": {"type": t}}]}
    m = _mc([{"id": "T1", "kind": "serviceTask", "name": "a", "job": "a"}, {"id": "T2", "kind": "serviceTask", "name": "b", "job": "b"},
             {"id": "T3", "kind": "serviceTask", "name": "c", "job": "=dynamisch"}], [_kl("W", [w("a"), w("z")])], tmp_path)
    m.jobs_und_worker()
    assert sorted((x["regel"], x["_schluessel"]) for x in m.luecken) == [("job_ohne_worker", "job:b"), ("worker_ohne_job", "worker:z")]
    leer = _mc([{"id": "T1", "kind": "serviceTask", "name": "a", "job": "a"}], [_kl("X", [{"name": "x"}])], tmp_path)
    leer.jobs_und_worker()                                   # ohne Worker im Code (andere Sprache): nichts melden
    assert leer.luecken == []


def test_pruefen_und_bericht(tmp_path):
    m = _mc([{"id": "W", "kind": "intermediateCatchEvent", "name": "warten", "message": "Msg_PaymentReceived"}],
            [_kl("C", [{"name": "start", "startet": ["unbekannt"]}])], tmp_path)
    b = m.pruefen()
    assert [(x["id"], x["regel"]) for x in b] == [("B01", "start_ohne_modell"), ("B02", "nachricht_ohne_sender")]
    assert "## Message without sender (`nachricht_ohne_sender`)" in bericht(b, m.quelle, m.code)
    assert "## Nachricht ohne Sender (`nachricht_ohne_sender`)" in bericht(b, m.quelle, m.code, "de")
    assert stamm("Msg_PaymentReceivedEvent") == "paymentreceived" and tokens("sendPaymentRequest") == ["payment", "request"]
