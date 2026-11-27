# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""BPMN/DMN als Quelle (G6): vorhandene Modelle einlesen (feste Beispieldatei)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quelle as Q  # noqa: E402

BPMN = '''<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:zeebe="http://camunda.org/schema/zeebe/1.0" id="D">
  <bpmn:process id="payment" name="Payment" isExecutable="true">
    <bpmn:startEvent id="S" name="Payment&#10;requested"><bpmn:messageEventDefinition messageRef="M1" /></bpmn:startEvent>
    <bpmn:serviceTask id="T" name="Charge credit card">
      <bpmn:extensionElements><zeebe:taskDefinition type="chargeCreditCard" />
        <zeebe:taskHeaders><zeebe:header key="eventName" value="X" /></zeebe:taskHeaders></bpmn:extensionElements>
    </bpmn:serviceTask>
    <bpmn:boundaryEvent id="B" name="7 days" attachedToRef="T"><bpmn:timerEventDefinition><bpmn:timeDuration>P7D</bpmn:timeDuration></bpmn:timerEventDefinition></bpmn:boundaryEvent>
    <bpmn:exclusiveGateway id="G" name="ok?" default="F3" />
    <bpmn:sequenceFlow id="F1" sourceRef="S" targetRef="T" />
    <bpmn:sequenceFlow id="F2" sourceRef="T" targetRef="G" />
    <bpmn:sequenceFlow id="F3" sourceRef="G" targetRef="T"><bpmn:conditionExpression>=true</bpmn:conditionExpression></bpmn:sequenceFlow>
    <bpmn:textAnnotation id="A"><bpmn:text>Does nothing</bpmn:text></bpmn:textAnnotation>
    <bpmn:association id="AS" sourceRef="T" targetRef="A" />
  </bpmn:process>
  <bpmn:message id="M1" name="RetrievePaymentCommand" />
</bpmn:definitions>
'''


def test_bpmn_quelle(tmp_path):
    f = tmp_path / "p.bpmn"
    f.write_text(BPMN, encoding="utf-8")
    m = Q.lesen(f)
    p = m["prozesse"][0]
    el = {e["id"]: e for e in p["elemente"]}
    assert m["nachrichten"] == ["RetrievePaymentCommand"] and p["id"] == "payment" and p["ausfuehrbar"]
    assert el["S"]["message"] == "RetrievePaymentCommand" and el["S"]["name"] == "Payment requested"
    assert el["T"]["job"] == "chargeCreditCard" and el["T"]["headers"] == {"eventName": "X"}
    assert el["B"]["timer"] == {"art": "timeDuration", "wert": "P7D"} and el["B"]["angehaengt_an"] == "T"
    f3 = next(x for x in p["fluesse"] if x["id"] == "F3")
    assert f3["bedingung"] == "=true" and f3["standard"] and p["anmerkungen"] == [{"element": "T", "text": "Does nothing"}]


def test_unterprozesse_und_aufrufe(tmp_path):
    """Eingebettete und Ereignis-Unterprozesse: ihre Elemente gehören zum Prozess und nennen den Unterprozess („in“);
    Call Activity mit Ziel (Camunda 8: zeebe:calledElement)."""
    f = tmp_path / "u.bpmn"
    f.write_text('''<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:zeebe="http://camunda.org/schema/zeebe/1.0">
<bpmn:process id="H"><bpmn:startEvent id="s"/>
 <bpmn:callActivity id="ca" name="Bezahlen"><bpmn:extensionElements><zeebe:calledElement processId="Zahlung"/></bpmn:extensionElements></bpmn:callActivity>
 <bpmn:subProcess id="sp"><bpmn:serviceTask id="t2" name="Ticket erzeugen"/><bpmn:sequenceFlow id="f9" sourceRef="t2" targetRef="t2"/></bpmn:subProcess>
 <bpmn:subProcess id="es" triggeredByEvent="true"><bpmn:subProcess id="innen"><bpmn:task id="t3"/></bpmn:subProcess></bpmn:subProcess>
</bpmn:process></bpmn:definitions>''', encoding="utf-8")
    p = Q.lesen(f)["prozesse"][0]
    e = {x["id"]: x for x in p["elemente"]}
    assert e["ca"]["called"] == "Zahlung" and "in" not in e["ca"] and e["t2"]["in"] == "sp"
    assert e["es"]["triggeredByEvent"] and e["innen"]["in"] == "es" and e["t3"]["in"] == "innen"
    assert [x["id"] for x in p["fluesse"]] == ["f9"]

