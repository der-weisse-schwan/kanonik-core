#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Adapter BPMN/DMN als Quelle (G6): vorhandene BPMN-2.0-Modelle (z. B. aus einem Code-Repository) einlesen.

Gelesen werden je Datei Prozesse mit Elementen (Art, Name, Job-Typ, Nachricht, Timer, Fehler, Bedingung, aufgerufener
Prozess, Anhängsel an Tasks, umgebender Unterprozess „in“ – eingebettete und Ereignis-Unterprozesse gehören zum Prozess), Sequenzflüssen, Nachrichten, Fehlern, Kollaborationen (Teilnehmer, Nachrichtenflüsse),
Textanmerkungen und Zeebe-/Camunda-Erweiterungen (taskDefinition, taskHeaders, subscription, ioMapping).
DMN-Dateien: Entscheidungen mit Eingaben, Ausgaben und Regeln. Ergebnis: out/code/bpmn_quelle.json.

Quellen: input/inputs.json → code.repo und code.bpmn (Liste, relativ zum Repository) bzw. --dateien.

  python bpmn_code/quelle.py                              # -> out/code/bpmn_quelle.json
  python bpmn_code/quelle.py --dateien a.bpmn b.dmn --out /tmp/x.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # core/: kanonik auch ohne Installation
from kanonik import paths  # noqa: E402

ARTEN = {"startEvent", "endEvent", "intermediateCatchEvent", "intermediateThrowEvent", "boundaryEvent", "task", "serviceTask",
         "sendTask", "receiveTask", "userTask", "manualTask", "scriptTask", "businessRuleTask", "callActivity", "subProcess",
         "exclusiveGateway", "parallelGateway", "inclusiveGateway", "eventBasedGateway", "complexGateway", "transaction",
         "adHocSubProcess"}
UNTERPROZESSE = {"subProcess", "transaction", "adHocSubProcess"}   # Inhalt gehört zum Prozess, Element trägt „in“


def _lokal(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _kinder(el, name):
    return [c for c in el if _lokal(c.tag) == name]


def _text(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").replace("&#10;", " ")).strip()


def _c7_job(klasse: str | None, ausdruck: str | None) -> str | None:
    """Camunda 7: Job-Typ wie Kanonik ihn vergleicht – Bean aus ${bean} bzw. einfacher Klassenname."""
    return (re.fullmatch(r"\$\{\s*(\w+)\s*\}", ausdruck or "") or [None, None])[1] or (klasse or "").rsplit(".", 1)[-1] or None


def _element(el, msgs: dict, errs: dict) -> dict:
    art = _lokal(el.tag)
    e = {"id": el.get("id"), "kind": art, "name": _text(el.get("name"))}
    for d in el:
        t = _lokal(d.tag)
        if t == "messageEventDefinition":
            e["event"] = "message"
            if d.get("messageRef"):
                e["message"] = msgs.get(d.get("messageRef"), {}).get("name") or d.get("messageRef")
        elif t == "timerEventDefinition":
            e["event"] = "timer"
            for x in d:
                e["timer"] = {"art": _lokal(x.tag), "wert": (x.text or "").strip()}
        elif t == "errorEventDefinition":
            e["event"] = "error"
            if d.get("errorRef"):
                e["error"] = errs.get(d.get("errorRef"), d.get("errorRef"))
        elif t in ("signalEventDefinition", "escalationEventDefinition", "terminateEventDefinition", "conditionalEventDefinition"):
            e["event"] = t.removesuffix("EventDefinition")
        elif t == "extensionElements":
            for x in d.iter():
                lx = _lokal(x.tag)
                if lx == "taskDefinition" and x.get("type"):
                    e["job"] = x.get("type")
                elif lx == "header" and x.get("key"):
                    e.setdefault("headers", {})[x.get("key")] = x.get("value")
                elif lx == "subscription" and x.get("correlationKey"):
                    e["korrelation"] = x.get("correlationKey")
                elif lx in ("input", "output") and x.get("target"):
                    e.setdefault(lx + "s", {})[x.get("target")] = x.get("source")
                elif lx == "calledElement" and x.get("processId"):
                    e["called"] = x.get("processId")
                elif lx == "formDefinition" and x.get("formKey"):
                    e["form"] = x.get("formKey")
                elif lx == "assignmentDefinition":
                    e["gruppen"] = x.get("candidateGroups")
                elif lx == "calledDecision" and x.get("decisionId"):             # Business Rule Task (Camunda 8)
                    e["entscheidung"] = {"id": x.get("decisionId"), "ergebnis": x.get("resultVariable")}
                elif lx in ("executionListener", "taskListener") and x.get("type"):   # Listener: eigene Job-Typen
                    e.setdefault("listener", []).append(x.get("type"))
                elif lx in ("executionListener", "taskListener") and (x.get("class") or x.get("delegateExpression")):
                    j = _c7_job(x.get("class"), x.get("delegateExpression"))                  # Camunda 7: Klasse bzw. Bean
                    if j:
                        e.setdefault("listener", []).append(j)
    if el.get("messageRef"):
        e["message"] = msgs.get(el.get("messageRef"), {}).get("name") or el.get("messageRef")
    if el.get("attachedToRef"):
        e["angehaengt_an"] = el.get("attachedToRef")
        e["unterbrechend"] = el.get("cancelActivity", "true") != "false"
    if el.get("calledElement"):
        e["called"] = el.get("calledElement")
    for k, v in el.attrib.items():                     # Camunda-7-Attribute (camunda:class, delegateExpression …)
        if k.startswith("{http://camunda.org/schema/1.0"):
            e.setdefault("camunda", {})[_lokal(k)] = v
        elif _lokal(k) == "modelerTemplate":           # Element-Vorlage (Connector): Job läuft in der Connector-Laufzeit
            e["vorlage"] = v
    c7 = e.get("camunda") or {}                       # Camunda 7 wie Job-Typ (F23): Bean, Klasse bzw. Topic
    if c7.get("decisionRef") and "entscheidung" not in e:
        e["entscheidung"] = {"id": c7["decisionRef"], "ergebnis": c7.get("resultVariable")}
    if not e.get("job"):
        job = _c7_job(c7.get("class"), c7.get("delegateExpression")) or (c7.get("topic") if c7.get("type") == "external" else None)
        if job:
            e["job"] = job
    bean = re.fullmatch(r"\$\{\s*(\w+)\.\w+\s*\(.*\)\s*\}", c7.get("expression", ""))       # ${bean.methode(…)}
    if bean and bean.group(1) not in ("execution", "task"):
        e["bean"] = bean.group(1)
    if art in UNTERPROZESSE:
        e["triggeredByEvent"] = el.get("triggeredByEvent") == "true"
    return e


def lesen_bpmn(datei: Path) -> dict:
    root = ET.parse(datei).getroot()
    msgs = {m.get("id"): {"id": m.get("id"), "name": m.get("name") or m.get("id")} for m in root.iter() if _lokal(m.tag) == "message"}
    errs = {m.get("id"): m.get("errorCode") or m.get("name") or m.get("id") for m in root.iter() if _lokal(m.tag) == "error"}
    out = {"datei": str(datei), "art": "bpmn", "prozesse": [], "nachrichten": sorted(m["name"] for m in msgs.values()),
           "fehler": sorted(set(errs.values())), "teilnehmer": [], "nachrichtenfluesse": []}
    for c in root.iter():
        t = _lokal(c.tag)
        if t == "participant":
            out["teilnehmer"].append({"id": c.get("id"), "name": _text(c.get("name")), "prozess": c.get("processRef")})
        elif t == "messageFlow":
            out["nachrichtenfluesse"].append({"id": c.get("id"), "name": _text(c.get("name")), "von": c.get("sourceRef"),
                                               "an": c.get("targetRef"), "nachricht": msgs.get(c.get("messageRef"), {}).get("name")})

    def prozess(p, pid, name):
        pr = {"id": pid, "name": name, "ausfuehrbar": p.get("isExecutable") == "true", "elemente": [], "fluesse": [], "anmerkungen": []}
        ext = next((c for c in p if _lokal(c.tag) == "extensionElements"), None)      # Listener des Prozesses
        lst = [x.get("type") or _c7_job(x.get("class"), x.get("delegateExpression"))
               for x in (ext.iter() if ext is not None else []) if _lokal(x.tag) == "executionListener"]
        lst = [x for x in lst if x]
        if lst:
            pr["listener"] = lst
        texte = {}

        def alle(el, eltern):                           # Elemente mit umgebendem Unterprozess (eingebettet bzw. Ereignis)
            for c in el:
                yield c, eltern
                if _lokal(c.tag) in UNTERPROZESSE:
                    yield from alle(c, c.get("id"))
                elif _lokal(c.tag) not in ARTEN:
                    yield from alle(c, eltern)
        for c, eltern in alle(p, None):
            t = _lokal(c.tag)
            if t in ARTEN:
                e = _element(c, msgs, errs)
                if eltern:
                    e["in"] = eltern
                pr["elemente"].append(e)
            elif t == "sequenceFlow":
                cond = next((x.text or "" for x in c if _lokal(x.tag) == "conditionExpression"), None)
                pr["fluesse"].append({"id": c.get("id"), "von": c.get("sourceRef"), "an": c.get("targetRef"),
                                      "name": _text(c.get("name")), "bedingung": (cond or "").strip() or None})
            elif t == "textAnnotation":
                texte[c.get("id")] = _text(" ".join((x.text or "") for x in c))
            elif t == "association" and c.get("targetRef") in texte:
                pr["anmerkungen"].append({"element": c.get("sourceRef"), "text": texte[c.get("targetRef")]})
        defaults = {c.get("id"): c.get("default") for c in p.iter() if c.get("default")}
        for f in pr["fluesse"]:
            f["standard"] = defaults.get(f["von"]) == f["id"]
        return pr

    for p in root:
        if _lokal(p.tag) == "process":
            out["prozesse"].append(prozess(p, p.get("id"), _text(p.get("name"))))
    return out


FEEL_WORTE = {"and", "or", "not", "null", "true", "false", "if", "then", "else", "for", "in", "return", "some", "every",
              "satisfies", "between", "instance", "of", "function", "date", "time", "duration", "string", "number", "count",
              "sum", "min", "max", "contains", "upper", "lower", "case", "substring", "length", "now", "today", "abs", "floor", "ceiling"}


def variablen_feel(ausdruck: str) -> list[str]:
    """Variablen eines FEEL-Ausdrucks (erster Teil von a.b, ohne Schlüsselwörter, Zeichenketten und Zahlen)."""
    ohne = re.sub(r'"(?:\\.|[^"\\])*"', " ", ausdruck or "")
    namen = re.findall(r"(?<![\w.])([A-Za-z_]\w*)(?:\.\w+)*", ohne)
    return list(dict.fromkeys(n for n in namen if n.lower() not in FEEL_WORTE and not re.fullmatch(r"\d", n)))


def lesen_dmn(datei: Path) -> dict:
    root = ET.parse(datei).getroot()
    ents = []
    for d in root.iter():
        if _lokal(d.tag) != "decision":
            continue
        tab = next((x for x in d.iter() if _lokal(x.tag) == "decisionTable"), None)
        e = {"id": d.get("id"), "name": _text(d.get("name")), "eingaben": [], "ausgaben": [], "regeln": [],
             "benoetigt": [x.get("href", "").lstrip("#") for x in d.iter() if _lokal(x.tag) == "requiredDecision" and x.get("href")]}
        if tab is not None:
            e["hit_policy"] = tab.get("hitPolicy", "UNIQUE")
            for i in _kinder(tab, "input"):
                ex = next((x for x in i.iter() if _lokal(x.tag) == "text"), None)
                ausdruck = (ex.text or "").strip() if ex is not None else ""
                e["eingaben"].append({"name": _text(i.get("label")), "ausdruck": ausdruck, "variablen": variablen_feel(ausdruck)})
            for o in _kinder(tab, "output"):
                e["ausgaben"].append({"name": _text(o.get("label") or o.get("name"))})
            for r in _kinder(tab, "rule"):
                e["regeln"].append({"wenn": [(x.findtext("{*}text") or "").strip() for x in _kinder(r, "inputEntry")],
                                    "dann": [(x.findtext("{*}text") or "").strip() for x in _kinder(r, "outputEntry")]})
        ents.append(e)
    return {"datei": str(datei), "art": "dmn", "entscheidungen": ents}


def lesen(datei: Path) -> dict:
    return lesen_dmn(datei) if datei.suffix.lower() == ".dmn" else lesen_bpmn(datei)


def dateien_aus_eingaben() -> tuple[Path | None, list[Path]]:
    f = paths.INPUT / "inputs.json"
    m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    code = m.get("code") or {}
    if not code.get("repo"):
        return None, []
    repo = Path(code["repo"])
    repo = repo if repo.is_absolute() else (paths.INPUT / repo).resolve()
    return repo, [repo / x for x in code.get("bpmn", []) + code.get("dmn", [])]


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dateien", nargs="*")
    ap.add_argument("--out", default=str(paths.OUT / "code" / "bpmn_quelle.json"))
    a = ap.parse_args(argv)
    repo, files = (None, [Path(x) for x in a.dateien]) if a.dateien else dateien_aus_eingaben()
    if not files:
        print("übersprungen: keine BPMN/DMN-Quellen (input/inputs.json code.bpmn)")
        return
    modelle = []
    for f in files:
        if not f.exists():
            print(f"fehlt: {f}")
            continue
        try:
            x = lesen(f)
        except ET.ParseError as e:                 # kaputtes XML: als Befund weitergeben, nicht abbrechen
            print(f"nicht lesbar: {f} ({e})")
            x = {"unlesbar": str(e)}
        x["datei"] = str(f.relative_to(repo)).replace("\\", "/") if repo and f.is_relative_to(repo) else f.name
        modelle.append(x)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"repo": paths.ausgabe(repo) if repo else None, "modelle": modelle}, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(m.get("prozesse", [])) for m in modelle)
    print(f"{len(modelle)} Dateien, {n} Prozesse -> {out}")


if __name__ == "__main__":
    main()
