# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""F23: Regeln aus dem Code, Spring-Konfiguration, JavaDelegate/External Task (Camunda 7)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import aufrufgraph as A  # noqa: E402
import java_leser as J  # noqa: E402

POLICY = """package de.x.lending;
interface HoldPolicy extends Function2<Book, Patron, Boolean> {
    HoldPolicy maxHolds = (Book b, Patron p) -> {
        if (p.isRegular() && p.holds() >= Limits.MAX_HOLDS) {
            return left(Rejection.withReason("too many"));
        }
        return right(new Allowance());
    };
}"""
LIMITS = """package de.x.lending;
class Limits {
    static int MAX_HOLDS = 5;
    static final long MAX_DAYS = 60L;
    void check(Days d) {
        if (d.isGreaterThan(MAX_DAYS)) { throw new IllegalArgumentException("zu lang"); }
        int x = d.count() > 2 ? 1 : 0;
    }
}"""
DELEGATE = """package de.x.order;
@Component("chargeCard")
public class ChargeCardDelegate implements JavaDelegate {
    @Value("${payment.url:http://localhost}")
    private String url;
    @Value("${payment.retries}")
    private int retries;
    public void execute(DelegateExecution execution) throws Exception {
        execution.setVariable("paid", true);
    }
}"""
EXTERN = """package de.x.order;
@Component
@ExternalTaskSubscription("ship-goods")
public class ShipHandler implements ExternalTaskHandler {
    public void execute(ExternalTask task, ExternalTaskService service) { }
}"""


def _repo(tmp_path):
    for d, dateien in {"lending": {"HoldPolicy.java": POLICY, "Limits.java": LIMITS},
                       "order": {"ChargeCardDelegate.java": DELEGATE, "ShipHandler.java": EXTERN}}.items():
        p = tmp_path / d / "src" / "main" / "java"
        p.mkdir(parents=True)
        for n, s in dateien.items():
            (p / n).write_text(s, encoding="utf-8")
    res = tmp_path / "order" / "src" / "main" / "resources"
    res.mkdir(parents=True)
    (res / "application.yml").write_text("payment:\n  retries: 3\n  password: geheim\nspring:\n  application:\n    name: order\n",
                                         encoding="utf-8")
    return J.lesen(tmp_path, {"lending": tmp_path / "lending" / "src" / "main" / "java",
                              "order": tmp_path / "order" / "src" / "main" / "java"})


def test_regeln_und_konstanten(tmp_path):
    x = _repo(tmp_path)
    r = {(y["methode"], y["bedingung"]): y for y in A.berechnen(x)["regeln"]}
    pol = r[("lending:HoldPolicy.maxHolds", "p.isRegular() && p.holds() >= Limits.MAX_HOLDS")]
    assert pol["werte"] == {"Limits.MAX_HOLDS": "5"} and pol["folge"] == "left"             # Lambda-Feld wie Methode
    tage = r[("lending:Limits.check", "d.isGreaterThan(MAX_DAYS)")]
    assert tage["werte"] == {"MAX_DAYS": "60"} and tage["folge"] == "throw IllegalArgumentException"
    assert r[("lending:Limits.check", "d.count() > 2")]["werte"] == {"2": "2"}       # Ternär


def test_delegate_external_task_spring(tmp_path):
    x = _repo(tmp_path)
    o = x["dienste"]["order"]
    assert {"chargeCard", "ChargeCardDelegate", "ship-goods"} <= set(o["worker"])
    konf = next(iter(o["konfiguration"].values()))
    assert konf["payment.retries"] == "3" and konf["spring.application.name"] == "order"
    assert "payment.password" not in konf                                                   # keine Passwörter
    f = {fe["name"]: fe for k in o["klassen"] for fe in k["felder"]}
    assert f["url"]["konfiguration"] == "payment.url" and f["url"]["standard"] == "http://localhost"
    assert f["retries"]["wert_konfiguration"] == "3"
    assert "konfiguration" not in x["dienste"]["lending"]
    bericht = A.bericht(A.berechnen(x))
    assert "ChargeCardDelegate.retries ← `payment.retries` = 3" in bericht


def test_bpmn_camunda7_job(tmp_path):
    from bpmn_code import quelle as Q
    b = tmp_path / "p.bpmn"
    b.write_text("""<?xml version="1.0"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:camunda="http://camunda.org/schema/1.0/bpmn">
 <process id="P" isExecutable="true">
  <serviceTask id="a" name="Karte belasten" camunda:delegateExpression="${chargeCard}"/>
  <serviceTask id="b" name="Versenden" camunda:type="external" camunda:topic="ship-goods"/>
  <serviceTask id="c" name="Prüfen" camunda:class="de.x.CheckDelegate"/>
 </process>
</definitions>""", encoding="utf-8")
    el = {e["id"]: e for p in Q.lesen_bpmn(b)["prozesse"] for e in p["elemente"]}
    assert (el["a"]["job"], el["b"]["job"], el["c"]["job"]) == ("chargeCard", "ship-goods", "CheckDelegate")
