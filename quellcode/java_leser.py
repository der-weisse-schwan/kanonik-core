#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Adapter Java-Code (F14, Stufe 1 und 2): Struktur und fachliche Spuren aus Java-Quellen lesen – ohne Übersetzen,
mit einem schlanken Zerleger (Kommentare, Zeichenketten, Klammerebenen).

Je Klasse: Paket, Art (class/interface/enum/record), Annotationen, Oberklasse, Felder (Typ, Name, Annotationen,
Startwert), Methoden (Annotationen mit Argumenten, Parameter, Aufrufe, Zeichenketten). Daraus abgeleitete Spuren:

  sendet          Nachrichtentypen, die die Klasse verschickt (new Message<…>("Typ", …), send("Typ"))
  empfaengt       Nachrichtentypen, auf die ein Listener reagiert ("Typ".equals(messageType), case "Typ")
  worker          Job-Typen von Zeebe-/Camunda-Workern (@ZeebeWorker/@JobWorker(type = "…"), @Component("…"))
  startet         Prozesse, die gestartet werden (bpmnProcessId("…"), startProcessInstanceByKey("…"))
  korreliert      Nachrichten an Prozesse (messageName(…))
  setzt           Setter-Aufrufe (.setX(…))
  liest_variablen / schreibt_variablen   Prozessvariablen (getVariablesAsMap().get("…") bzw. put/singletonMap/Map.of("…"));
                  Parameter mit @ZeebeVariable stehen bei den Parametern
  rest            REST-Endpunkte (@GetMapping/@PostMapping/@PutMapping/@RequestMapping)
  ereignisse      Domänenereignisse, die eine Methode erzeugt (Stufe 2): Klassen, die von DomainEvent/ApplicationEvent
                  bzw. einem *Event-Typ des Repositorys abstammen, erzeugt mit new X(…), X.fabrik(…) oder einer statisch
                  importierten Fabrikmethode; sie zählen zu sendet. @EventListener-Methoden empfangen den Typ ihres Parameters.
  Konstanten (Stufe 2): Enum-Konstanten NAME("Wert") und static final String werden in startet/korreliert/sendet/
                  empfaengt aufgelöst (messageName(ProcessMessage.SEATS_VERIFIED.getName()) -> SeatsVerifiedByCustomer).
  ungenutzte_parameter, literale_aufrufe   Hinweise auf feste Werte statt Eingaben
  regeln (F23)    Bedingungen der Methode (if, while, Ternär, return mit Vergleich): Text, Vergleiche mit Zahlen bzw.
                  aufgelösten Zahlkonstanten (MAX_NUMBER_OF_HOLDS -> 5) und die Folge (throw X, return, Aufruf)
  worker (F23)    Camunda 7: JavaDelegate bzw. Execution-/TaskListener (Bean-Name aus @Component/@Named bzw. Klassenname
                  klein) an execute bzw. notify,
                  @ExternalTaskSubscription("topic"); Camunda 8 über @JobWorker/@ZeebeWorker
  Spring (F23)    application*.yml/.properties des Moduls -> konfiguration je Dienst; Felder mit @Value("${key:std}")
                  tragen konfiguration (Schlüssel), standard und wert (aus der Konfiguration)
  aufrufe, lokale, liest (F22)   Aufrufe „Empfänger.methode“ (this.methode für eigene), lokale Variablen „name:Typ“,
                  Getter-Aufrufe (.getX()) – Grundlage für den Aufrufgraphen und den Datenfluss (quellcode/aufrufgraph.py)

Tests (UC13): Testquellen der Module (src/test, Java, Groovy/Spock, Kotlin) -> tests: je Testklasse Datei, Paket, Dienst,
Testfälle (@Test-Methoden, Spock def "…", Kotlin fun `…`) und verweise (Klassen des Hauptcodes, die der Test nennt) –
Grundlage der Spalte Test in der Traceability-Matrix (kanonik/traceability.py).

Dienste: input/inputs.json → code.services {Dienst: Pfad}; Ergebnis: out/code/java.json.

  python quellcode/java_leser.py                       # -> out/code/java.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # core/: kanonik auch ohne Installation
from kanonik import paths  # noqa: E402

KW = {"if", "for", "while", "switch", "catch", "return", "new", "throw", "else", "try", "do", "synchronized"}
MOD = r"(?:(?:public|protected|private|static|final|abstract|default|synchronized|transient|volatile|native|sealed)\s+)*"
ANN = r"@[\w.]+(?:\s*\((?:[^()]|\([^()]*\))*\))?"


def ohne_kommentare(src: str) -> str:
    """Kommentare entfernen, Zeichenketten erhalten."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c == '"' or c == "'":
            j = i + 1
            if src.startswith('"""', i):
                j = src.find('"""', i + 3) + 3
                out.append(src[i:j] if j > 2 else src[i:])
                i = j if j > 2 else n
                continue
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1])
            i = j + 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            out.append("\n" * src.count("\n", i, n if j < 0 else j) or " ")    # Zeilen erhalten (Zeilennummern)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _maskiert(s: str) -> str:
    """Zeichenketten durch gleich lange Platzhalter ersetzen (für Klammerzählung)."""
    return re.sub(r'"(?:\\.|[^"\\])*"', lambda m: '"' + "_" * (len(m.group(0)) - 2) + '"', s)


def _block(s: str, m: str, start: int) -> int:
    """Index der schließenden Klammer zur öffnenden bei start (in der maskierten Zeichenkette m)."""
    tiefe = 0
    for i in range(start, len(m)):
        if m[i] == "{":
            tiefe += 1
        elif m[i] == "}":
            tiefe -= 1
            if tiefe == 0:
                return i
    return len(m) - 1


def _annotationen(text: str) -> list[dict]:
    out = []
    for a in re.finditer(r"@([\w.]+)(?:\s*\(((?:[^()]|\([^()]*\))*)\))?", text):
        args = a.group(2) or ""
        kv = dict(re.findall(r'(\w+)\s*=\s*("[^"]*"|[\w.]+)', args))
        if args and not kv and args.strip():                  # @Header("type"), @Min(1), @StreamListener(Sink.INPUT)
            kv = {"value": args.strip()}
        out.append({"name": a.group(1).rsplit(".", 1)[-1], "args": {k: v.strip('"') for k, v in kv.items()}})
    return out


def typ_text(t: str) -> str:
    """Java-Typ ohne Modifizierer und Typparameter-Deklaration, Leerzeichen vereinheitlicht ("Either<A,B>")."""
    t = re.sub(r"\b(?:public|protected|private|static|final|abstract|default|synchronized|native)\b", " ", t or "")
    t = re.sub(r"^\s*<(?:[^<>]|<[^<>]*>)*>\s*", "", t.strip())
    return re.sub(r"\s*([<>,\[\]])\s*", r"\1", re.sub(r"\s+", " ", t)).strip()


def _enumwerte(seg: str) -> list[str]:
    """Konstanten am Anfang eines enum-Rumpfs (bis zum ersten ';')."""
    kopf, tiefe, i = [], 0, 0
    for c in seg:
        if c in "({":
            tiefe += 1
        elif c in ")}":
            tiefe -= 1
        elif c == ";" and tiefe == 0:
            break
        kopf.append(c if tiefe == 0 else " ")
    return re.findall(r"(?:^|,)\s*(?:@\w+\s*)*([A-Z][A-Za-z0-9_]*)\b", "".join(kopf))


def _map_schluessel(body: str) -> list[str]:
    """Schlüssel in Map.of(k1, v1, k2, v2 …) bzw. put(k, …), singletonMap(k, …), setVariable(k, …): Zeichenketten und
    Konstanten (ProcessVariables.SEATS.getName() – aufgelöst in stufe2)."""
    out = []
    for m in re.finditer(r"(Map\.of|singletonMap|\.put|setVariable)\s*\(", body):
        i, tiefe, teil, args = m.end(), 1, [], []
        while i < len(body) and tiefe:
            c = body[i]
            tiefe += c in "([{"
            tiefe -= c in ")]}"
            if (c == "," and tiefe == 1) or tiefe == 0:
                args.append("".join(teil).strip())
                teil = []
            else:
                teil.append(c)
            i += 1
        schl = args[0::2] if m.group(1) == "Map.of" else args[:1]
        for s in schl:
            k = re.fullmatch(r'"(\w+)"|([A-Z][\w.]*(?:\.(?:getName|name|getValue|value)\(\))?)', s)
            if k:
                out.append(k.group(1) or k.group(2))
    return out


VERGLEICH = re.compile(r"([\w.()\[\]]+(?:\(\))?)\s*(<=|>=|==|!=|<|>)\s*([\w.()\[\]\-]+(?:\(\))?)")


VERGLEICH_METHODE = {"isGreaterThan": ">", "isLessThan": "<", "isAfter": ">", "isBefore": "<", "isEqualTo": "=="}


def _klammer(s: str, i: int) -> int:
    """Index der schließenden runden Klammer zur öffnenden bei i (Zeichenketten maskiert)."""
    m, tiefe = _maskiert(s), 0
    for j in range(i, len(m)):
        tiefe += m[j] == "("
        tiefe -= m[j] == ")"
        if tiefe == 0:
            return j
    return len(s) - 1


def _regeln(body: str) -> list[dict]:
    """Bedingungen mit ihrer Folge (F23); Zahlkonstanten löst stufe2 auf."""
    out = []
    for m in re.finditer(r"\b(if|while)\s*\(|\breturn\s+(?=[^;]*(?:<=|>=|==|!=|<|>))", body):
        if m.group(1):
            a = m.end() - 1
            e = _klammer(body, a)
            bed = body[a + 1:e]
            rest = body[e + 1:e + 200].lstrip(" \n{")
        else:
            e = body.find(";", m.end())
            bed, rest = body[m.end():e], "return"
        bed = re.sub(r"\s+", " ", bed).strip()
        if not bed or len(bed) > 200:
            continue
        folge = (re.match(r"throw\s+new\s+(\w+)", rest) or re.match(r"return\s+([\w.]+)", rest) or
                 re.match(r"([\w.]+)\s*\(", rest))
        vgl = [{"links": l_, "op": o, "rechts": r_} for l_, o, r_ in VERGLEICH.findall(bed) if "->" not in l_]
        vgl += [{"links": l_, "op": VERGLEICH_METHODE[o], "rechts": r_}
                for l_, o, r_ in re.findall(r"([\w.]+)\s*\.\s*(isGreaterThan|isLessThan|isAfter|isBefore|isEqualTo)\s*\(\s*([\w.\-]+)\s*\)", bed)]
        out.append({"art": m.group(1) or "return", "bedingung": bed,
                    **({"vergleiche": vgl} if vgl else {}),
                    **({"folge": ("throw " if rest.startswith("throw") else "") + folge.group(1)} if folge and m.group(1) else {})})
    for m in re.finditer(r"([^;{}=?]+?(?:<=|>=|==|!=|<|>)[^;{}?]+?)\s*\?", body):     # Ternär
        bed = re.sub(r"\s+", " ", m.group(1)).strip()
        if 0 < len(bed) <= 200 and not bed.startswith(("if", "return", "while")):
            vgl = [{"links": l_, "op": o, "rechts": r_} for l_, o, r_ in VERGLEICH.findall(bed)]
            out.append({"art": "ternaer", "bedingung": bed, **({"vergleiche": vgl} if vgl else {})})
    return out[:30]


def _spuren(body: str) -> dict:
    # lokale Zeichenketten-Konstanten (final String id = "x"; var id = "x";) – für startet, korreliert, Job- und Entscheidungstypen
    lokal = dict(re.findall(r'(?:final\s+)?(?:String|var)\s+(\w+)\s*=\s*"([^"\n]+)"\s*;', body))

    def L(xs, nur_text=False):
        """Text bzw. lokale Konstante; nur_text: Bezeichner, die hier nicht aufgelöst sind, mit § kennzeichnen
        (stufe2 löst Klassenkonstanten auf und verwirft den Rest – Parameter, Felder, Abfragen)."""
        out = []
        for x in xs:
            if x.startswith('"') or x in lokal or not nur_text:
                out.append(lokal.get(x.strip('"'), x.strip('"')))
            else:
                out.append("§" + x)
        return out
    sp = {
        "sendet": re.findall(r'new\s+Message\s*<[^>]*>\s*\(\s*"(\w+)"', body) + re.findall(r'\.send\s*\(\s*"(\w+)"', body),
        "sendet_mit": [f"{n}:{t}" for t, n in re.findall(r'new\s+Message\s*<\s*([\w.]+)\s*>\s*\(\s*"(\w+)"', body)],
        "empfaengt": re.findall(r'"(\w+)"\s*\.equals\s*\(\s*\w*[Tt]ype\w*\s*\)', body) + re.findall(r'case\s+"(\w+)"\s*:', body),
        "startet": L(re.findall(r'(?:bpmnProcessId|startProcessInstanceByKey|createProcessInstanceByKey|processDefinitionKey)\s*\(\s*("[\w.-]+"|[\w.]+(?:\(\))?)\s*[,)]', body), True),
        "korreliert": L(re.findall(r'messageName\s*\(\s*"?([\w.]+(?:\(\))?)"?\s*\)', body)),
        # Worker der Java-Clients ohne Spring: client.newWorker().jobType("x"); Entscheidung aus dem Code auswerten
        "client_worker": L(re.findall(r'\.jobType\s*\(\s*("[^"\n]+"|[\w.]+)\s*\)', body), True),
        "entscheidet": L(re.findall(r'\.(?:decisionId|evaluateDecisionTableByKey|evaluateDecisionByKey)\s*\(\s*("[^"\n]+"|[\w.]+)\s*[,)]', body), True),
        "setzt": re.findall(r"\.set([A-Z]\w*)\s*\(", body),
        "liest_variablen": re.findall(r'get(?:VariablesAsMap\(\)\.get|Variable)\s*\(\s*"(\w+)"', body),
        "schreibt_variablen": _map_schluessel(body),
        "ohne_daten": re.findall(r'new\s+Message\s*<[^>]*>\s*\([^;]*?,\s*null\s*\)', body)[:1],
        "ruft": re.findall(r"\.(\w+)\s*\(", body),
        "aufrufe": [f"{a}.{b}" for a, b in re.findall(r"(?<![\w.])(\w+)\s*\.\s*(\w+)\s*\(", body) if a not in KW]
                   + [f"this.{x}" for x in re.findall(r"(?<![\w.])([a-z]\w*)\s*\(", body) if x not in KW]
                   + [f"{a}.{b}" for a, b in re.findall(r"(\w+)::(\w+)", body) if b != "new"],
        "lokale": [f"{n}:{typ_text(t_)}" for t_, n in re.findall(
            r"(?:^|[;{(]\s*)(?:final\s+)?([A-Z][\w.]*(?:<(?:[^<>]|<[^<>]*>)*>)?(?:\[\])?)\s+([a-z]\w*)\s*[=:;]", body, re.M)],
        "liest": re.findall(r"\.get([A-Z]\w*)\s*\(\s*\)", body),
        "_neu": re.findall(r"\bnew\s+([A-Z]\w*)\s*[(<]", body),
        "_statisch": [f"{a}.{b}" for a, b in re.findall(r"\b([A-Z]\w*)\.([a-z]\w*)\s*\(", body)],
        "_direkt": [x for x in re.findall(r"(?<![\w.])([a-z]\w*)\s*\(", body) if x not in KW],
        "zeichenketten": [x for x in re.findall(r'"((?:\\.|[^"\\]){2,80})"', body)][:40],
        "regeln": _regeln(body),
    }
    return {k: (v if k == "regeln" else list(dict.fromkeys(v))) for k, v in sp.items() if v}


def lesen_datei(f: Path) -> list[dict]:
    src = ohne_kommentare(f.read_text(encoding="utf-8", errors="replace"))
    m = _maskiert(src)
    pkg = (re.search(r"^\s*package\s+([\w.]+)\s*;", src, re.M) or [None, ""])[1]
    klassen = []

    def klassen_in(s0: int, s1: int, aussen: str | None):
        pos = s0
        rx = re.compile(rf"((?:{ANN}\s*)*){MOD}(class|interface|enum|record)\s+(\w+)([^{{]*)\{{")
        while True:
            k = rx.search(m, pos, s1)
            if not k:
                return
            ende = _block(src, m, k.end() - 1)
            kopf = k.group(4) or ""
            kl = {"datei": None, "paket": pkg, "name": k.group(3) if not aussen else f"{aussen}.{k.group(3)}", "art": k.group(2),
                  "zeile": src.count("\n", 0, k.start(3)) + 1,
                  "annotationen": _annotationen(src[k.start():k.start() + len(k.group(1))]),
                  "erbt": (re.search(r"extends\s+([\w.<>]+)", kopf) or [None, None])[1],
                  "implementiert": re.findall(r"[\w.]+", (re.search(r"implements\s+([^{]+)", kopf) or [None, ""])[1]),
                  "felder": [], "methoden": []}
            if k.group(2) == "record":
                kl["felder"] = [{"typ": t, "name": n, "annotationen": []} for t, n in re.findall(r"([\w.<>\[\], ]+?)\s+(\w+)\s*(?:,|$)", kopf.strip("() "))]
            if k.group(2) == "enum":
                kl["werte"] = _enumwerte(m[k.end():ende])
            mitglieder(k.end(), ende, kl)
            klassen.append(kl)
            klassen_in(k.end(), ende, kl["name"]) if False else None
            pos = ende + 1

    def mitglieder(b0: int, b1: int, kl: dict):
        i = b0
        while i < b1:
            # nächstes Mitglied: bis ';' (Feld) oder '{' (Methode/innere Klasse) auf Ebene 1
            j = i
            while j < b1 and m[j] not in ";{}":
                j += 1
            if j >= b1:
                return
            kopf = src[i:j].strip()
            kopf_start = len(src[i:j]) - len(src[i:j].lstrip())
            if m[j] == "}":
                i = j + 1
                continue
            if m[j] == "{":
                ende = _block(src, m, j)
                inner = re.search(rf"(class|interface|enum|record)\s+(\w+)", kopf)
                rest = re.sub(rf"^(?:\s*{ANN})+", " ", kopf).strip()       # nur die Annotationen vor der Methode
                meth = None if inner or re.search(r"=\s*[^=]", rest.split("(")[0]) else \
                    re.search(r"([\w<>\[\],.? ]+?)\s+(\w+)\s*\(((?:[^()]|\([^()]*\))*)\)\s*(?:throws[\w.,\s]+)?$", rest, re.S)
                if inner:
                    ik = kopf[inner.end():]
                    sub = {"datei": None, "paket": pkg, "name": f"{kl['name']}.{inner.group(2)}", "art": inner.group(1),
                           "zeile": src.count("\n", 0, i + kopf_start + inner.start(2)) + 1,
                           "annotationen": _annotationen(kopf), "erbt": (re.search(r"extends\s+([\w.<>]+)", ik) or [None, None])[1],
                           "implementiert": re.findall(r"[\w.]+", (re.search(r"implements\s+([^{]+)", ik) or [None, ""])[1]),
                           "felder": [], "methoden": []}
                    if inner.group(1) == "enum":
                        sub["werte"] = _enumwerte(m[j + 1:ende])
                    mitglieder(j + 1, ende, sub)
                    klassen.append(sub)
                elif meth and meth.group(2) not in KW:
                    body = src[j + 1:ende]
                    ann = _annotationen(kopf)
                    params = [{"typ": typ_text(p[1]), "name": p[2], "annotationen": _annotationen(p[0])}
                              for p in re.findall(rf"((?:{ANN}\s*)*)(?:final\s+)?([\w<>\[\].?, ]+?)\s+(\w+)\s*(?:,|$)", meth.group(3))]
                    ungenutzt = [p_["name"] for p_ in params if not re.search(rf"\b{re.escape(p_['name'])}\b", body)]
                    literale = re.findall(r'\w+\s*\(\s*"[^"]*"\s*,\s*(?:-?\d+|"[^"]*")', body)
                    kl["methoden"].append({"name": meth.group(2), "zeile": src.count("\n", 0, i + kopf_start + kopf.rfind(meth.group(2) + "(") if meth.group(2) + "(" in kopf else j) + 1,
                                           "rueckgabe": typ_text(meth.group(1)),
                                           "annotationen": ann, "parameter": params, **_spuren(body),
                                           **({"ungenutzte_parameter": ungenutzt} if ungenutzt else {}),
                                           **({"literale_aufrufe": len(literale)} if literale else {})})
                elif "=" in kopf or kopf.endswith(")"):        # Feld mit Initialisierer in Klammern, z. B. new X() {…}
                    lam = re.search(r"(\w+)\s*=\s*(?:\([^)]*\)|\w+)\s*->\s*$", rest)
                    if lam:                                    # Feld mit Lambda (Policy = (a, b) -> {…}): wie eine Methode
                        kl["methoden"].append({"name": lam.group(1), "lambda": True, "rueckgabe": "", "annotationen": [],
                                               "parameter": [], "zeile": src.count("\n", 0, i + kopf_start) + 1,
                                               **_spuren(src[j + 1:ende])})
                i = ende + 1
                continue
            # Feld bzw. Konstante
            fm = re.match(rf"((?:{ANN}\s*)*){MOD}([\w<>\[\],.? ]+?)\s+(\w+)\s*(=\s*(.+))?$", kopf, re.S)
            if fm and "(" not in (fm.group(2) or "") and fm.group(3) not in KW:
                kl["felder"].append({"typ": typ_text(fm.group(2)), "name": fm.group(3), "annotationen": _annotationen(fm.group(1)),
                                     "zeile": src.count("\n", 0, i + kopf_start + fm.start(3)) + 1,
                                     **({"statisch": True} if re.search(r"\bstatic\b", kopf[:fm.start(3)]) else {}),
                                     **({"wert": re.sub(r"\s+", " ", fm.group(5).strip())[:200]} if fm.group(5) else {})})
            i = j + 1

    klassen_in(0, len(m), None)
    for kl in klassen:
        kl["datei"] = str(f)
    konst = {}
    if re.search(r"\benum\s+\w+", m):
        konst.update(dict(re.findall(r'(?m)^\s*([A-Z][A-Z0-9_]*)\s*\(\s*"([^"]*)"', src)))
    konst.update(dict(re.findall(r'(?:static\s+final|final\s+static)\s+String\s+(\w+)\s*=\s*"([^"]*)"', src)))
    if konst and klassen:
        klassen[0]["konstanten"] = konst
    zahlen = dict(re.findall(r"\bstatic\s+(?:final\s+)?(?:int|long|double|float|short|Integer|Long|Double)\s+(\w+)\s*=\s*(-?[\d_]+(?:\.\d+)?)[LlDdFf]?\s*;", src))
    if zahlen and klassen:
        klassen[0]["zahlkonstanten"] = {k: v.replace("_", "") for k, v in zahlen.items()}
    return klassen


def _einfach(t: str | None) -> str:
    return re.sub(r"<.*", "", (t or "")).rsplit(".", 1)[-1].strip()


EREIGNIS_WURZELN = {"DomainEvent", "ApplicationEvent"}
FABRIK_ALLGEMEIN = {"now", "of", "from", "create", "build", "with", "copy", "valueOf", "empty"}
LISTENER = ("EventListener", "TransactionalEventListener")
WORKER_ANN = ("ZeebeWorker", "JobWorker")


def stufe2(klassen: list[dict]) -> None:
    """Konstanten auflösen, Domänenereignisse erkennen (über alle Dienste; ändert die Methoden an Ort und Stelle)."""
    konst = {}
    for k in klassen:
        for n, v in (k.get("konstanten") or {}).items():
            konst[n] = v
            konst[f"{_einfach(k['name'])}.{n}"] = v

    zkonst = {}
    for k in klassen:
        for n, v in (k.get("zahlkonstanten") or {}).items():
            zkonst.setdefault(n, v)
            zkonst[f"{_einfach(k['name'])}.{n}"] = v

    def aufloesen(x: str) -> str:
        y = re.sub(r"\.(?:getName|name|getValue|value|toString)\(\)$", "", x.lstrip("§"))
        teile = y.split(".")
        for i in range(len(teile)):
            if ".".join(teile[i:]) in konst:
                return konst[".".join(teile[i:])]
        return x
    # Ereignistypen: Abstammung über das ganze Repository
    eltern = {}
    for k in klassen:
        eltern.setdefault(_einfach(k["name"]), set()).update(_einfach(t) for t in [k.get("erbt"), *k.get("implementiert", [])] if t)
    art = {_einfach(k["name"]): k["art"] for k in klassen}
    wurzeln = EREIGNIS_WURZELN | {n for n, a in art.items() if a == "interface" and n.endswith("Event")}

    def ist_ereignis(n, seen=()):
        return any(p in wurzeln or (p not in seen and ist_ereignis(p, (*seen, n))) for p in eltern.get(n, ()))
    ereignis = {n for n, a in art.items() if a in ("class", "record") and ist_ereignis(n)}
    fabrik = {}
    for k in klassen:
        n = _einfach(k["name"])
        if n in ereignis:
            for me in k["methoden"]:
                if _einfach(me.get("rueckgabe")) == n and me["name"] != n:
                    fabrik.setdefault(me["name"], set()).add(n)
    fabrik = {f: next(iter(t)) for f, t in fabrik.items() if len(t) == 1 and f not in FABRIK_ALLGEMEIN}
    voll = {k["name"] for k in klassen if _einfach(k["name"]) in ereignis}
    for k in klassen:
        in_ereignis = any(k["name"] == v or k["name"].startswith(v + ".") for v in voll)
        for me in k["methoden"]:
            for feld in ("startet", "korreliert", "sendet", "empfaengt", "schreibt_variablen", "client_worker", "entscheidet"):
                if me.get(feld):
                    neu_ = []
                    for x in me[feld]:
                        y = aufloesen(x)
                        if x.startswith("§") and y == x.lstrip("§"):       # Bezeichner ohne bekannten Wert: verwerfen
                            continue
                        neu_.append(y)
                    if neu_:
                        me[feld] = list(dict.fromkeys(neu_))
                    else:
                        del me[feld]
            if me.get("schreibt_variablen"):                   # nicht aufgelöste Konstanten (HashMap-Schlüssel) weglassen
                me["schreibt_variablen"] = [x for x in me["schreibt_variablen"] if not re.match(r"^[A-Z][\w]*\.", x)]
                if not me["schreibt_variablen"]:
                    del me["schreibt_variablen"]
            neu, st, di = me.pop("_neu", []), me.pop("_statisch", []), me.pop("_direkt", [])
            if neu:
                me["neu"] = neu                                # erzeugte Klassen (F22: Nutzlast per Konstruktor)
            if ereignis and not in_ereignis:
                erz = [t for t in neu if t in ereignis] + [s.split(".")[0] for s in st if s.split(".")[0] in ereignis] + \
                      [fabrik[f] for f in di if f in fabrik]
                if erz:
                    me["ereignisse"] = sorted(set(erz))
                    me["sendet"] = list(dict.fromkeys(me.get("sendet", []) + me["ereignisse"]))
            for r in me.get("regeln") or []:
                for v in r.get("vergleiche") or []:
                    for seite in ("links", "rechts"):
                        w = v[seite]
                        if re.fullmatch(r"-?\d+(?:\.\d+)?[LlDdFf]?", w):
                            v.setdefault("werte", {})[w] = w.rstrip("LlDdFf")
                        else:
                            teile = w.split(".")
                            for i in range(len(teile)):
                                if ".".join(teile[i:]) in zkonst:
                                    v.setdefault("werte", {})[w] = zkonst[".".join(teile[i:])]
                                    break
            impl = {_einfach(i) for i in k.get("implementiert") or []}
            if (me["name"] == "execute" and "JavaDelegate" in impl) or (me["name"] == "notify" and impl & {"ExecutionListener", "TaskListener"}):
                ann = {a["name"]: a["args"] for a in k.get("annotationen") or []}
                bean = (ann.get("Component") or ann.get("Named") or ann.get("Service") or {}).get("value")
                einf = _einfach(k["name"])
                me["worker"] = list(dict.fromkeys([bean or einf[:1].lower() + einf[1:], einf]))
                if me["name"] == "notify":
                    me["listener"] = True                     # erfüllt Listener im Modell; ohne Modell kein Befund
            klassen_ann = (k.get("annotationen") or []) if me["name"] == "execute" else []
            for a in [*me["annotationen"], *klassen_ann]:
                if a["name"] == "ExternalTaskSubscription" and (a["args"].get("topicName") or a["args"].get("value")):
                    me["worker"] = [(a["args"].get("topicName") or a["args"]["value"]).strip('"')]
            for a in me["annotationen"]:                      # Camunda 8 (Spring): Job-Typ, sonst der Methodenname
                if a["name"] in WORKER_ANN:
                    typ = a["args"].get("type") or a["args"].get("value") or me["name"]
                    feld = "worker_aus" if str(a["args"].get("enabled", "")).strip('"').lower() == "false" else "worker"
                    me[feld] = list(dict.fromkeys(me.get(feld, []) + [typ]))
            if me.get("client_worker"):
                me["worker"] = list(dict.fromkeys(me.get("worker", []) + me["client_worker"]))
            if any(a["name"] in LISTENER for a in me["annotationen"]):
                emp = [_einfach(p_["typ"]) for p_ in me.get("parameter", []) if _einfach(p_["typ"]) in ereignis]
                if emp:
                    me["empfaengt"] = list(dict.fromkeys(me.get("empfaengt", []) + emp))


def dienste_aus_eingaben() -> tuple[Path | None, dict]:
    f = paths.INPUT / "inputs.json"
    code = (json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}).get("code") or {}
    if not code.get("repo"):
        return None, {}
    repo = Path(code["repo"])
    repo = repo if repo.is_absolute() else (paths.INPUT / repo).resolve()
    return repo, {k: repo / v for k, v in (code.get("services") or {}).items()}


def _flach(d, praefix="") -> dict:
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flach(v, f"{praefix}{k}."))
    elif isinstance(d, list):
        out[praefix[:-1]] = ", ".join(map(str, d))
    else:
        out[praefix[:-1]] = "" if d is None else str(d)
    return out


def konfiguration(dienst: Path, repo: Path | None) -> dict:
    """Spring-Konfiguration des Moduls (F23): application*.yml/.yaml/.properties unter src/main/resources des nächsten
    Ordners über dem Dienst, der eines hat (Modul) -> {Datei: {schlüssel: wert}}."""
    d = dienst.resolve()
    grenze = repo.resolve() if repo else None
    while True:
        res = d / "src" / "main" / "resources"
        if res.is_dir():
            break
        if d.parent == d or (grenze and d == grenze):
            return {}
        d = d.parent
    out = {}
    for f in sorted(res.glob("application*")):
        try:
            if f.suffix in (".yml", ".yaml"):
                import yaml
                werte = {}
                for teil in yaml.safe_load_all(f.read_text(encoding="utf-8")):
                    werte.update(_flach(teil or {}))
            elif f.suffix == ".properties":
                werte = dict(re.findall(r"(?m)^\s*([^#!\s=:][^=:]*?)\s*[=:]\s*(.*?)\s*$", f.read_text(encoding="utf-8", errors="replace")))
            else:
                continue
        except Exception:  # noqa: BLE001 – fehlerhafte Datei: überspringen
            continue
        name = str(f.relative_to(repo) if repo and f.is_relative_to(repo) else f).replace("\\", "/")
        out[name] = {k: v for k, v in werte.items() if not re.search(r"(?i)pass(word)?|secret|token|credential|key$", k)}
    return out


FREMD = {".go": "go", ".cs": "csharp", ".ts": "typescript", ".js": "javascript", ".py": "python", ".kt": "kotlin"}
_FREMD_JOB = re.compile(r"""(?:\.|\b)(?:JobType|jobType|job_type|task_type|taskType)\s*[(=:]\s*(?:["']([^"'\n]+)["']|([A-Za-z_]\w*)\s*[),])""")
_FREMD_KONST = re.compile(r"""\b([A-Za-z_]\w*)\s*:?=\s*["']([^"'\n]+)["']""")
_FREMD_SKIP = ("/test/", "/tests/", "/node_modules/", "/bin/", "/obj/", "/target/", "/dist/", "/.git/")


def fremde_worker(d: Path, repo: Path | None) -> list[dict]:
    """Job-Worker in anderen Sprachen (Go NewJobWorker().JobType("x"), C# .JobType("x"), Node/TS taskType: "x",
    pyzeebe @worker(task_type="x")) – nur der Job-Typ, damit die Prüfung in mehrsprachigen Projekten nicht fehlalarmiert."""
    out = []
    for f in sorted(d.rglob("*")):
        sp = FREMD.get(f.suffix)
        if not sp or not f.is_file() or any(x in "/" + f.relative_to(d).as_posix() for x in _FREMD_SKIP):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        konst = dict(_FREMD_KONST.findall(text))          # Konstanten der Datei (C# static readonly, Go const …)
        for m in _FREMD_JOB.finditer(text):
            typ = m.group(1) or konst.get(m.group(2) or "")
            if not typ:
                continue
            out.append({"typ": typ, "sprache": sp, "zeile": text.count("\n", 0, m.start()) + 1,
                        "datei": str(f.relative_to(repo) if repo and f.is_relative_to(repo) else f).replace("\\", "/")})
    return out


def lesen(repo: Path | None, dienste: dict) -> dict:
    out = {"repo": paths.ausgabe(repo) if repo else None, "dienste": {}}   # nie absolut (Benutzername)
    je = {}
    for name, d in dienste.items():
        klassen = je.setdefault(name, [])
        for f in sorted(Path(d).rglob("*.java")):
            if "/src/test/" in f.as_posix() or "/target/" in f.as_posix():
                continue
            for kl in lesen_datei(f):
                kl["datei"] = str(f.relative_to(repo) if repo and f.is_relative_to(repo) else f).replace("\\", "/")
                klassen.append(kl)
    stufe2([k for ks in je.values() for k in ks])
    for name, d in dienste.items():
        klassen = je[name]
        sp = {k: sorted({x for kl in klassen for me in kl["methoden"] for x in me.get(k, [])})
              for k in ("sendet", "empfaengt", "startet", "korreliert")}
        fremd = fremde_worker(Path(d), repo)
        sp["worker"] = sorted({w for kl in klassen for me in kl["methoden"] for w in me.get("worker") or []}
                              | {x["typ"] for x in fremd})
        if fremd:
            sp["fremde_worker"] = fremd
        konf = konfiguration(Path(d), repo)
        if konf:
            sp["konfiguration"] = konf
            werte = {k_: v for f_ in konf.values() for k_, v in f_.items()}
            for kl in klassen:
                for fe in kl["felder"]:
                    a = next((a for a in fe["annotationen"] if a["name"] == "Value"), None)
                    mm = re.fullmatch(r"\$\{([^:}]+)(?::([^}]*))?\}", (a or {}).get("args", {}).get("value", "").strip('"'))
                    if mm:
                        fe["konfiguration"] = mm.group(1)
                        if mm.group(2) is not None:
                            fe["standard"] = mm.group(2)
                        if mm.group(1) in werte:
                            fe["wert_konfiguration"] = werte[mm.group(1)]
        sp["rest"] = sorted({f"{a['name'].removesuffix('Mapping').upper()} {a['args'].get('path') or a['args'].get('value') or ''}".strip()
                             for kl in klassen for me in kl["methoden"] for a in me["annotationen"]
                             if a["name"] in ("GetMapping", "PostMapping", "PutMapping", "DeleteMapping", "RequestMapping")})
        out["dienste"][name] = {"pfad": str(Path(d).relative_to(repo) if repo else d).replace("\\", "/"), "klassen": klassen, **sp}
    out["tests"] = tests_lesen(repo, dienste, je)
    return out


TEST_ENDUNGEN = (".java", ".groovy", ".kt")
_TESTFALL = [re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest)\b[^;{]*?\b(?:void|fun)\s+`?([\w ]+?)`?\s*\("),   # JUnit
             re.compile(r"\bdef\s+[\"']([^\"']+)[\"']\s*\("),                                               # Spock
             re.compile(r"\bfun\s+`([^`]+)`\s*\(")]                                                            # Kotlin


def _modulwurzel(d: Path) -> Path:
    """Modul eines Dienstpfads: der Teil vor /src/ (…/lending/src/main/java/… -> …/lending), sonst der Pfad selbst."""
    s = d.as_posix()
    return Path(s.split("/src/")[0]) if "/src/" in s else d


def tests_lesen(repo: Path | None, dienste: dict, klassen: dict[str, list]) -> list[dict]:
    """Testklassen der Module: Testfälle und Klassen des Hauptcodes, die sie nennen (je Dienst über das Paket)."""
    namen = {k["name"] for ks in klassen.values() for k in ks}
    pakete = sorted(((k.get("paket") or "", d) for d, ks in klassen.items() for k in ks if k.get("paket")), key=lambda x: -len(x[0]))
    wurzeln = sorted({_modulwurzel(Path(d)) for d in dienste.values()}, key=lambda p: p.as_posix())
    gesehen, out = set(), []
    for w in wurzeln:
        test = w / "src" / "test"
        if not test.is_dir():
            continue
        for f in sorted(test.rglob("*")):
            if f.suffix not in TEST_ENDUNGEN or not f.is_file() or f in gesehen:
                continue
            gesehen.add(f)
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            ohne = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
            paket = (re.search(r"^\s*package\s+([\w.]+)", ohne, re.M) or [None, ""])[1]
            faelle = list(dict.fromkeys(m.group(1).strip() for rx in _TESTFALL for m in rx.finditer(ohne)))
            if not faelle:
                continue                                    # Hilfsklassen (Fixtures) ohne Testfall
            verweise = sorted((set(re.findall(r"\b[A-Z][A-Za-z0-9_]+\b", ohne)) & namen) - {f.stem})
            dienst = next((d for p, d in pakete if paket == p or paket.startswith(p + ".")), None) or \
                next((d for d, pfad in dienste.items() if _modulwurzel(Path(pfad)) == w), None)
            out.append({"datei": str(f.relative_to(repo) if repo and f.is_relative_to(repo) else f).replace("\\", "/"),
                        "klasse": f.stem, "paket": paket, "dienst": dienst, "testfaelle": faelle, "verweise": verweise})
    return out


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(paths.OUT / "code" / "java.json"))
    ap.add_argument("--repo", type=Path, default=None, help="Code-Repository ohne Domäne (statt input/inputs.json code.repo)")
    ap.add_argument("--dienst", action="append", default=[], metavar="NAME=PFAD",
                    help="Dienst und Ordner relativ zu --repo (mehrfach); ohne: das ganze Repository als ein Dienst")
    a = ap.parse_args(argv)
    if a.repo:                                            # ohne Domäne (offener Kern): Repository und Dienste angeben
        repo = a.repo.resolve()
        dienste = {n: repo / p for n, _, p in (x.partition("=") for x in a.dienst)} or {repo.name: repo}
    else:
        repo, dienste = dienste_aus_eingaben()
    if not dienste:
        print("übersprungen: keine Dienste (input/inputs.json code.services)")
        return
    x = lesen(repo, dienste)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(d["klassen"]) for d in x["dienste"].values())
    print(f"{len(x['dienste'])} Dienste, {n} Klassen, {len(x['tests'])} Testklassen -> {out}")
    from quellcode import aufrufgraph                     # F22: Aufrufgraph und Datenfluss -> out/code/aufrufe.json
    aufrufgraph.main(["--java", str(out), "--out", str(out.parent / "aufrufe.json")])


if __name__ == "__main__":
    main()
