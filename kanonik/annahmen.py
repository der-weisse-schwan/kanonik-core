# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Annahmen der Erzeugung und des Abgleichs – sichtbar und je Domäne steuerbar (F25).

Jede Stelle, an der Kanonik ohne Beleg im Fachkonzept etwas annimmt (eine Vorgabe, eine Schwelle, eine Wortliste), steht
hier mit Bereich, Text, Vorgabe und Ort im Code. Steuerbare Annahmen setzt die Domäne in configuration/annahmen.yaml
(Schlüssel wie unten, gruppiert nach dem Teil vor dem Punkt); was dort fehlt, gilt mit der Vorgabe. Annahmen, die
nicht steuerbar sind, werden trotzdem genannt (steuerbar: false) – mit dem Grund.

  configuration/annahmen.yaml der Domäne, z. B.:
    bpmn:
      frist_vorgabe: P14D
    abgleich:
      aufgabe_min_begriffe: 3
      verben_zusatz: {quittier: [acknowledge]}
    java:
      port: 8091

  wert("abgleich.aufgabe_min_begriffe")    gültiger Wert (Domäne, sonst Vorgabe)
  uebersicht()                             alle Annahmen mit Vorgabe, Wert, Quelle, Ort; Fehler und unbekannte Schlüssel
  python -m kanonik.annahmen [--vorlage]   Übersicht als Tabelle bzw. Vorlage für configuration/annahmen.yaml
"""
from __future__ import annotations

import argparse
from fractions import Fraction
from pathlib import Path

from kanonik import config

DATEI = "annahmen.yaml"

# Schlüssel -> Bereich, Text, Vorgabe, Ort im Code, steuerbar (bzw. Grund, warum nicht)
ANNAHMEN: dict[str, dict] = {
    # ---------------------------------------------------------------- BPMN-Ableitung (bpmn/derive.py, compose.py)
    "bpmn.frist_vorgabe": {"bereich": "bpmn", "vorgabe": "P30D", "wo": "bpmn/derive.py _duration",
                           "text": "Dauer einer Frist, deren Text keine Dauer nennt (ISO-8601); das Element ist als Annahme markiert"},
    "bpmn.frist_einheiten": {"bereich": "bpmn", "vorgabe": {"Tag": "D", "Woche": "W", "Monat": "M"}, "wo": "bpmn/derive.py _duration",
                             "text": "Wörter für Dauern im Text einer Frist (Wortanfang -> ISO-Einheit; Uhrzeit-Einheiten mit T, z. B. Stunde: TH), „14 Tage“ -> P14D"},
    "bpmn.prozess_akteure": {"bereich": "bpmn", "vorgabe": "System der Domäne", "steuerbar": "knowledge/process_model.yaml ausfuehrung.prozess_akteure",
                             "wo": "bpmn/domaene.py im_prozess",
                             "text": "Wessen Aktivitäten Tasks werden; Aktivitäten anderer (Teilnehmer, Stellen ohne IT) werden überbrückt"},
    "bpmn.zusammensetzung": {"bereich": "bpmn", "vorgabe": "Lebenszyklus und Verträge", "steuerbar": "knowledge/process_model.yaml (status, bausteine, hauptprozesse)",
                             "wo": "bpmn/compose.py", "text": "Welche Bausteine ein Hauptprozess aufruft, in welcher Folge, was jederzeit möglich ist"},
    "bpmn.bedingungen": {"bereich": "bpmn", "vorgabe": "Platzhalter bed_…", "steuerbar": "knowledge/flow_formal/<Kapitel>.json conditions",
                         "wo": "bpmn/derive.py _wire",
                         "text": "Bedingungen an Verzweigungen, die nicht formalisiert sind, werden Platzhalter (im Bericht gemeldet)"},
    # ---------------------------------------------------------------- Abgleich (abgleich/drei_sichten.py)
    "abgleich.wortanfang_begriff": {"bereich": "abgleich", "vorgabe": 7, "wo": "abgleich/drei_sichten.py gleich",
                                    "text": "Wörter gelten als gleich, wenn sie bis auf Plural gleich sind oder in so vielen Anfangsbuchstaben übereinstimmen (seats ~ seat; reservation ≠ reserve)"},
    "abgleich.wortanfang_nachricht": {"bereich": "abgleich", "vorgabe": 5, "wo": "abgleich/drei_sichten.py deckt",
                                      "text": "Gemeinsamer Wortanfang beim Vergleich von Nachrichtennamen mit Stellen im Code (verify ~ verified)"},
    "abgleich.wortanfang_partner": {"bereich": "abgleich", "vorgabe": 6, "wo": "abgleich/drei_sichten.py gleicher_partner",
                                    "text": "Gemeinsamer Wortanfang beim Vergleich von Sendern und Empfängern (Pools, Dienste)"},
    "abgleich.wortteile_anteil": {"bereich": "abgleich", "vorgabe": "2/3", "wo": "abgleich/drei_sichten.py deckt",
                                  "text": "Anteil der Wortteile einer Nachricht, die an einer Stelle im Code vorkommen müssen, damit sie als gedeckt gilt"},
    "abgleich.aufgabe_min_begriffe": {"bereich": "abgleich", "vorgabe": 2, "wo": "abgleich/drei_sichten.py _aufgabe_treffer",
                                      "text": "Gleiche Begriffe (englische Benennung aus dem Glossar), ab denen eine Aufgabe des vorhandenen BPMN als Gegenstück gilt (sonst Verb und ein Begriff)"},
    "abgleich.sicher_ab_begriffen": {"bereich": "abgleich", "vorgabe": 3, "wo": "abgleich/drei_sichten.py _grund_aufgabe",
                                     "text": "Gleiche Begriffe, ab denen eine Aufgaben-Zuordnung als „sicher“ gilt (darunter „wahrscheinlich“)"},
    "abgleich.schreibfehler_min_laenge": {"bereich": "abgleich", "vorgabe": 8, "wo": "abgleich/drei_sichten.py aehnlich",
                                          "text": "Mindestlänge eines Nachrichtennamens, damit ein fast gleicher Name als Schreibfehler gilt"},
    "abgleich.schreibfehler_zeichen_je": {"bereich": "abgleich", "vorgabe": 12, "wo": "abgleich/drei_sichten.py aehnlich",
                                          "text": "Ein abweichendes Zeichen je so vielen Zeichen gilt als Schreibfehler (MaximumNumberOhHoldsReached)"},
    "abgleich.anforderungen_max_treffer": {"bereich": "abgleich", "vorgabe": 6, "wo": "abgleich/drei_sichten.py anforderungen",
                                           "text": "Ein Begriff, der in mehr Anforderungen vorkommt, ist zu allgemein, um einer Lücke Anforderungen zuzuordnen"},
    "abgleich.platzhalter_muster": {"bereich": "abgleich", "vorgabe": "does nothing|todo|dummy|placeholder|platzhalter", "wo": "abgleich/drei_sichten.py platzhalter",
                                    "text": "Textanmerkungen im BPMN, die einen Schritt als Platzhalter kennzeichnen (regulärer Ausdruck, ohne Groß/klein)"},
    "abgleich.connector_muster": {"bereich": "abgleich", "vorgabe": r"^io\.camunda(\.[\w-]+)*:", "wo": "bpmn_code/pruefen.py connector",
                                  "text": "Job-Typen von Connectoren (regulärer Ausdruck): laufen in der Connector-Laufzeit, brauchen keinen Worker im Code (Elemente mit Element-Vorlage ebenso)"},
    "abgleich.platzhalter_jobs": {"bereich": "abgleich", "vorgabe": ["noop"], "wo": "abgleich/drei_sichten.py platzhalter",
                                  "text": "Job-Typen, die keine Fachlogik ausführen"},
    "abgleich.kapitel_nachrichten": {"bereich": "abgleich", "vorgabe": "7", "wo": "abgleich/drei_sichten.py Sichten",
                                     "text": "Kapitel der Nachrichtentabelle, wenn die Schnittstelle es nicht nennt"},
    "abgleich.kapitel_domaenenmodell": {"bereich": "abgleich", "vorgabe": "8", "wo": "abgleich/drei_sichten.py Sichten",
                                        "text": "Kapitel des Domänenmodells, wenn keine Tabelle mit Spalte „Aggregat“ es zeigt"},
    "abgleich.aufruf_tiefe": {"bereich": "abgleich", "vorgabe": 3, "wo": "abgleich/drei_sichten.py ueber_aufrufe",
                              "text": "So viele Aufrufe tief gilt eine Methode als Sender bzw. Empfänger einer Nachricht (Aufrufgraph)"},
    "abgleich.verben_zusatz": {"bereich": "abgleich", "vorgabe": {}, "wo": "abgleich/drei_sichten.py VERBEN",
                               "text": "Weitere fachneutrale Verben: deutscher Wortanfang -> englische Wortteile (ergänzt die eingebaute Liste)"},
    "abgleich.stoppwoerter_zusatz": {"bereich": "abgleich", "vorgabe": [], "wo": "abgleich/drei_sichten.py STOP",
                                     "text": "Weitere Wörter ohne Bedeutung für den Vergleich (ergänzt die eingebaute Liste)"},
    "abgleich.zuordnungen": {"bereich": "abgleich", "vorgabe": "Vorschlag des Abgleichs", "steuerbar": "knowledge/bpmn_zuordnung.yaml (Curator: Zuordnung)",
                             "wo": "abgleich/drei_sichten.py _zuordnen", "text": "Gegenstücke im vorhandenen BPMN – Entscheidungen der Fachleute gehen vor"},
    # ---------------------------------------------------------------- Code-Generierung (ddd/gen_java.py)
    "java.spring_boot_version": {"bereich": "java", "vorgabe": "3.3.5", "wo": "ddd/gen_java.py POM", "text": "Spring-Boot-Version im erzeugten Maven-Projekt"},
    "java.java_version": {"bereich": "java", "vorgabe": "21", "wo": "ddd/gen_java.py POM", "text": "Java-Version im erzeugten Maven-Projekt"},
    "java.port": {"bereich": "java", "vorgabe": 8090, "wo": "ddd/gen_java.py APP_PROPS",
                  "text": "Port der erzeugten Anwendung (nicht 8080 – dort läuft Camunda 8 Run); zur Laufzeit APP_PORT"},
    "java.text_laenge_ohne_format": {"bereich": "java", "vorgabe": 255, "wo": "ddd/gen_java.py parse_format",
                                     "text": "Länge eines Textfelds ohne erkennbares Format (varchar)"},
    "java.namen": {"bereich": "java", "vorgabe": "aus dem Domänennamen", "steuerbar": "configuration/java.yaml (paket, gruppe, artefakt, datenbank …)",
                   "wo": "ddd/code_domaene.py", "text": "Java-Paket, Maven-Koordinaten, Datenbank und Namensräume"},
    "java.datum_zeit": {"bereich": "java", "vorgabe": "LocalDateTime", "steuerbar": False, "wo": "ddd/gen_java.py parse_format",
                        "text": "Datum mit Uhrzeit wird LocalDateTime ohne Zeitzone (wie das XSD-Muster JJJJ-MM-TTThh:mm:ss)",
                        "grund": "folgt dem Format der Schnittstelle; eine Zeitzone gäbe es in den Nachrichten nicht"},
    "java.codeliste_fehlt": {"bereich": "java", "vorgabe": "nicht prüfen", "steuerbar": False, "wo": "ddd/gen_java.py CodeList",
                             "text": "Fehlt die Codeliste eines Attributs, prüft der erzeugte Code den Wert nicht (statt jeden Wert abzulehnen)",
                             "grund": "ohne Liste gibt es keine erlaubten Werte; der Fall steht im Bericht der Erzeugung"},
    "java.bezeichner_max": {"bereich": "java", "vorgabe": 63, "steuerbar": False, "wo": "ddd/gen_java.py sql_ident",
                            "text": "Längere Tabellen- und Spaltennamen werden gekürzt und mit Prüfsumme eindeutig gemacht",
                            "grund": "Grenze von PostgreSQL"},
}
BEREICHE = {"bpmn": "BPMN-Ableitung", "abgleich": "Abgleich Fachkonzept ↔ BPMN ↔ Code", "java": "Code-Generierung (Java)"}


def _gesetzt() -> dict:
    """Werte der Domäne aus configuration/annahmen.yaml als flache Schlüssel (bereich.name)."""
    d = config.load(DATEI) or {}
    out = {}
    for g, werte in d.items():
        if isinstance(werte, dict):
            for k, v in werte.items():
                out[f"{g}.{k}"] = v
        else:
            out[str(g)] = werte
    return out


def _steuerbar(a: dict) -> bool:
    return a.get("steuerbar", True) is True


def _pruefen(key: str, v):
    """Wert gegen die Art der Vorgabe prüfen; Rückgabe (Wert, Fehler)."""
    std = ANNAHMEN[key]["vorgabe"]
    if key == "abgleich.wortteile_anteil":
        try:
            f = Fraction(str(v))
            return (v, None) if 0 < f <= 1 else (std, "zwischen 0 und 1 erwartet")
        except (ValueError, ZeroDivisionError):
            return std, "Zahl oder Bruch wie 2/3 erwartet"
    if isinstance(std, bool):
        return (v, None) if isinstance(v, bool) else (std, "ja/nein erwartet")
    if isinstance(std, int):
        return (v, None) if isinstance(v, int) and not isinstance(v, bool) else (std, "ganze Zahl erwartet")
    if isinstance(std, dict):
        return (v, None) if isinstance(v, dict) else (std, "Zuordnung erwartet")
    if isinstance(std, list):
        return (v, None) if isinstance(v, list) else (std, "Liste erwartet")
    if isinstance(std, str):
        return (str(v), None) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else (std, "Text erwartet")
    return v, None


def wert(key: str):
    """Gültiger Wert einer steuerbaren Annahme: aus configuration/annahmen.yaml der Domäne, sonst die Vorgabe."""
    a = ANNAHMEN[key]
    if not _steuerbar(a):
        return a["vorgabe"]
    g = _gesetzt()
    return _pruefen(key, g[key])[0] if key in g else a["vorgabe"]


def anteil(key: str = "abgleich.wortteile_anteil") -> Fraction:
    return Fraction(str(wert(key)))


def uebersicht() -> dict:
    """Alle Annahmen mit Vorgabe, gültigem Wert, Quelle (Vorgabe | Domäne | anderswo) und Ort; dazu unbekannte Schlüssel
    und ungültige Werte der Datei."""
    g = _gesetzt()
    f = config.file(DATEI)
    liste, fehler = [], []
    for key, a in ANNAHMEN.items():
        e = {"schluessel": key, "bereich": a["bereich"], "bereich_text": BEREICHE[a["bereich"]], "text": a["text"], "wo": a["wo"],
             "vorgabe": a["vorgabe"]}
        if not _steuerbar(a):
            st = a.get("steuerbar", True)
            e.update(steuerbar=False if st is False else st, wert=a["vorgabe"], quelle="fest" if st is False else "anderswo",
                     **({"grund": a["grund"]} if a.get("grund") else {}))
        elif key in g:
            w, err = _pruefen(key, g[key])
            e.update(steuerbar=True, wert=w, quelle="vorgabe" if err else "domaene", **({"fehler": err, "gesetzt": g[key]} if err else {}))
            if err:
                fehler.append(f"{key}: {err} (gesetzt: {g[key]!r}, gilt: {w!r})")
        else:
            e.update(steuerbar=True, wert=a["vorgabe"], quelle="vorgabe")
        liste.append(e)
    unbekannt = sorted(k for k in g if k not in ANNAHMEN)
    fehler += [f"{k}: unbekannte Annahme (wird nicht verwendet)" for k in unbekannt]
    from kanonik import paths
    datei = paths.rel(f) if f else None
    if datei and Path(datei).is_absolute():               # außerhalb von Domäne und Kern: nur der Dateiname (keine lokalen Pfade)
        datei = f"configuration/{Path(datei).name}"
    return {"datei": datei, "annahmen": liste, "fehler": fehler, "bereiche": BEREICHE}


def vorlage() -> str:
    """Vorlage für configuration/annahmen.yaml: alle steuerbaren Annahmen mit Vorgabe (auskommentiert) und Text."""
    import json
    zeilen = ["# Annahmen der Domäne (kanonik.annahmen): nur setzen, was von der Vorgabe abweichen soll.", ""]
    for b, titel in BEREICHE.items():
        zeilen.append(f"# {titel}")
        zeilen.append(f"# {b}:")
        for key, a in ANNAHMEN.items():
            if a["bereich"] != b or not _steuerbar(a):
                continue
            zeilen.append(f"#   {key.split('.', 1)[1]}: {json.dumps(a['vorgabe'], ensure_ascii=False)}    # {a['text']}")
        zeilen.append("")
    return "\n".join(zeilen)


def markdown() -> str:
    u = uebersicht()
    zeilen = [f"# Annahmen ({u['datei'] or 'keine configuration/annahmen.yaml – alle Vorgaben'})", ""]
    for b, titel in BEREICHE.items():
        zeilen += [f"## {titel}", "", "| Schlüssel | Annahme | Wert | Quelle | Ort |", "|---|---|---|---|---|"]
        for e in u["annahmen"]:
            if e["bereich"] == b:
                q = {"vorgabe": "Vorgabe", "domaene": "Domäne", "fest": f"fest – {e.get('grund', '')}",
                     "anderswo": f"steuerbar in {e['steuerbar']}"}[e["quelle"]]
                zeilen.append(f"| {e['schluessel']} | {e['text']} | {e['wert']} | {q} | {e['wo']} |")
        zeilen.append("")
    if u["fehler"]:
        zeilen += ["## Fehler", ""] + [f"- {x}" for x in u["fehler"]]
    return "\n".join(zeilen) + "\n"


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vorlage", action="store_true", help="Vorlage für configuration/annahmen.yaml ausgeben")
    a = ap.parse_args(argv)
    print(vorlage() if a.vorlage else markdown())


if __name__ == "__main__":
    main()
