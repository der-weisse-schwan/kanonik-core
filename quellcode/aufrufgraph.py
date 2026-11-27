#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Aufrufgraph und Datenfluss aus dem gelesenen Code (F22, Java-Code Stufe 2 Teil 2).

Eingabe out/code/java.json (quellcode/java_leser.py), Ausgabe out/code/aufrufe.json und aufrufe.md:

  aufrufe        Kanten Methode -> Methode („Dienst:Klasse.methode“). Der Empfänger eines Aufrufs wird über Feld-,
                 Parameter- und lokale Typen der aufrufenden Methode bzw. Klasse aufgelöst (this.x -> eigene Klasse und
                 ihre Oberklassen, Klasse.x -> statisch); ist der Typ eine Schnittstelle, zählen alle Klassen, die sie
                 umsetzen. Aufrufe in Bibliotheken (ohne Klasse im Repository) fallen weg.
  dienste        Kanten Dienst -> Dienst mit Art „aufruf“ (Methodenaufruf über Dienstgrenzen) bzw. „nachricht“
                 (sendet -> empfängt, je Nachricht) und der Zahl der Belege.
  variablen      Datenfluss der Prozessvariablen: je Variable die schreibenden (Map.of/put/setVariable, Rückgabe-Maps)
                 und lesenden Methoden (getVariable, @Variable/@ZeebeVariable-Parameter).
  nachrichten    Datenfluss der Nachrichten: je Nachricht die Nutzlast (Message<Typ>, sonst die Ereignisklasse), ihre
                 Felder, welche der Absender setzt (setX, Konstruktor bzw. Fabrik gilt als „alle“) und welche Empfänger
                 lesen (getX auf der Nutzlast), dazu Felder, die gesetzt, aber nie gelesen werden.
  regeln         Regeln aus dem Code (F23): Bedingungen mit Grenzwerten (Zahlen bzw. aufgelöste Zahlkonstanten) und ihre
                 Folge je Methode – Grundlage für den Abgleich mit den Regelwerten des Fachkonzepts (FR8).
  konfiguration  Spring-Konfiguration je Dienst (application*.yml/.properties, ohne Passwörter und Schlüssel) und die
                 Felder mit @Value.

Heuristisch, ohne Übersetzen: Überladungen werden über den Namen zusammengefasst, Lambdas und Methodenreferenzen
(Klasse::methode) zählen als Aufruf der benannten Methode.

  python quellcode/aufrufgraph.py                          # -> out/code/aufrufe.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # core/: kanonik auch ohne Installation
from kanonik import paths  # noqa: E402

VARIABLE_ANN = {"Variable", "ZeebeVariable", "VariablesAsType"}


def einfach(t: str | None) -> str:
    """Einfacher Typname ohne Paket, Typparameter und Feld-Klammern; Listen/Optionals: der Elementtyp."""
    t = (t or "").strip()
    m = re.match(r"^(?:[\w.]*\.)?(?:List|Set|Collection|Optional|Option|Stream|Iterable|Mono|Flux)<(.+)>$", t)
    if m:
        t = m.group(1)
    return re.sub(r"<.*", "", t).replace("[]", "").rsplit(".", 1)[-1].strip()


class Graph:
    def __init__(self, java: dict):
        self.klassen: dict[str, list[tuple[str, dict]]] = defaultdict(list)    # einfacher Name -> [(Dienst, Klasse)]
        for d, x in (java.get("dienste") or {}).items():
            for k in x.get("klassen") or []:
                self.klassen[einfach(k["name"])].append((d, k))
        self.umsetzer: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        for kl in self.klassen.values():
            for d, k in kl:
                for i in [k.get("erbt"), *(k.get("implementiert") or [])]:
                    if i:
                        self.umsetzer[einfach(i)].append((d, k))

    @staticmethod
    def kennung(d: str, k: dict, m: str) -> str:
        return f"{d}:{k['name']}.{m}"

    def klasse(self, typ: str, dienst: str) -> list[tuple[str, dict]]:
        """Klassen zu einem Typnamen (gleicher Dienst bevorzugt); Schnittstelle bzw. Oberklasse -> Umsetzungen."""
        n = einfach(typ)
        treffer = self.klassen.get(n) or []
        gleich = [x for x in treffer if x[0] == dienst]
        treffer = gleich or treffer
        out = []
        for d, k in treffer:
            out.append((d, k))
            if k["art"] == "interface" or any(a["name"] == "abstract" for a in k.get("annotationen") or []):
                out += self.umsetzer.get(n, [])
        return out

    def methode_in(self, d: str, k: dict, name: str, tiefe: int = 0) -> list[tuple[str, dict]]:
        """Klasse(n), in denen die Methode steht: die Klasse selbst, sonst ihre Oberklassen."""
        if any(m["name"] == name for m in k["methoden"]):
            return [(d, k)]
        if tiefe < 5 and k.get("erbt"):
            for d2, k2 in self.klasse(k["erbt"], d):
                if k2 is not k:
                    r = self.methode_in(d2, k2, name, tiefe + 1)
                    if r:
                        return r
        return []

    def aufrufe(self) -> list[dict]:
        kanten = {}
        for kl in self.klassen.values():
            for d, k in kl:
                felder = {f["name"]: f["typ"] for f in k.get("felder") or []}
                for m in k["methoden"]:
                    typen = {**felder, **{p["name"]: p["typ"] for p in m.get("parameter") or []},
                             **dict(x.split(":", 1) for x in m.get("lokale") or [] if ":" in x)}
                    for a in m.get("aufrufe") or []:
                        recv, _, name = a.rpartition(".")
                        if recv == "this":
                            ziele = self.methode_in(d, k, name)
                        elif recv in typen:
                            ziele = [z for d2, k2 in self.klasse(typen[recv], d) for z in self.methode_in(d2, k2, name)]
                        elif recv[:1].isupper():
                            ziele = [z for d2, k2 in self.klasse(recv, d) for z in self.methode_in(d2, k2, name)]
                        else:
                            ziele = []
                        for d2, k2 in ziele:
                            von, nach = self.kennung(d, k, m["name"]), self.kennung(d2, k2, name)
                            if von != nach:
                                kanten[(von, nach)] = {"von": von, "nach": nach, "zeile": m.get("zeile"),
                                                       "datei": k.get("datei")}
        return sorted(kanten.values(), key=lambda x: (x["von"], x["nach"]))

    def dienste(self, aufrufe: list[dict]) -> list[dict]:
        z = defaultdict(lambda: {"belege": 0, "nachrichten": set()})
        for a in aufrufe:
            v, n = a["von"].split(":", 1)[0], a["nach"].split(":", 1)[0]
            if v != n:
                z[(v, n, "aufruf")]["belege"] += 1
        sender, empf = defaultdict(set), defaultdict(set)
        for kl in self.klassen.values():
            for d, k in kl:
                for m in k["methoden"]:
                    for x in m.get("sendet") or []:
                        sender[x].add(d)
                    for x in m.get("empfaengt") or []:
                        empf[x].add(d)
        for msg in sender:
            for v in sender[msg]:
                for n in empf.get(msg, ()):
                    if v != n:
                        z[(v, n, "nachricht")]["belege"] += 1
                        z[(v, n, "nachricht")]["nachrichten"].add(msg)
        return [{"von": v, "nach": n, "art": a, "belege": x["belege"], **({"nachrichten": sorted(x["nachrichten"])}
                                                                          if x["nachrichten"] else {})}
                for (v, n, a), x in sorted(z.items())]

    def variablen(self) -> dict:
        out: dict[str, dict] = defaultdict(lambda: {"schreiben": set(), "lesen": set()})
        for kl in self.klassen.values():
            for d, k in kl:
                for m in k["methoden"]:
                    kenn = self.kennung(d, k, m["name"])
                    for v in m.get("schreibt_variablen") or []:
                        out[v]["schreiben"].add(kenn)
                    for v in m.get("liest_variablen") or []:
                        out[v]["lesen"].add(kenn)
                    for p in m.get("parameter") or []:
                        if any(a["name"] in VARIABLE_ANN for a in p.get("annotationen") or []):
                            out[p["name"]]["lesen"].add(kenn)
        return {v: {"schreiben": sorted(x["schreiben"]), "lesen": sorted(x["lesen"]),
                    **({"nie_geschrieben": True} if not x["schreiben"] else {}),
                    **({"nie_gelesen": True} if not x["lesen"] else {})} for v, x in sorted(out.items())}

    def felder_von(self, typ: str) -> list[str]:
        for _d, k in self.klassen.get(einfach(typ)) or []:
            return [f["name"] for f in k.get("felder") or [] if not f.get("statisch")]
        return []

    def _liest(self, aufrufe: list[dict]) -> dict[str, set]:
        """Gelesene Felder (getX) je Methode – Überladungen vereint, dazu was ihre Hilfsmethoden in derselben Klasse
        lesen (bis zwei Schritte)."""
        direkt: dict[str, set] = defaultdict(set)
        for kl in self.klassen.values():
            for d, k in kl:
                for m in k["methoden"]:
                    direkt[self.kennung(d, k, m["name"])] |= {s[:1].lower() + s[1:] for s in m.get("liest") or []}
        nach = defaultdict(set)
        for a in aufrufe:
            if a["von"].rsplit(".", 1)[0] == a["nach"].rsplit(".", 1)[0]:
                nach[a["von"]].add(a["nach"])
        out = {}
        for kenn, s in direkt.items():
            s, rand = set(s), {kenn}
            for _ in range(2):
                rand = {z for r in rand for z in nach.get(r, ())}
                s |= {f for r in rand for f in direkt.get(r, ())}
            out[kenn] = s
        return out

    def nachrichten(self, aufrufe: list[dict] | None = None) -> dict:
        out: dict[str, dict] = {}
        liest = self._liest(aufrufe if aufrufe is not None else self.aufrufe())
        for kl in self.klassen.values():
            for d, k in kl:
                for m in k["methoden"]:
                    kenn = self.kennung(d, k, m["name"])
                    nutz = dict(x.split(":", 1) for x in m.get("sendet_mit") or [])
                    for msg in m.get("sendet") or []:
                        typ = nutz.get(msg) or (msg if msg in self.klassen else None)
                        e = out.setdefault(msg, {"nutzlast": None, "felder": [], "absender": {}, "empfaenger": {}})
                        if typ and not e["nutzlast"]:
                            e["nutzlast"], e["felder"] = einfach(typ), self.felder_von(typ)
                        gesetzt = [s[:1].lower() + s[1:] for s in m.get("setzt") or []]
                        konstruiert = typ and (einfach(typ) in (m.get("neu") or []) or einfach(typ) in " ".join(m.get("aufrufe") or []))
                        e["absender"][kenn] = sorted(set(gesetzt) & set(e["felder"])) if gesetzt and not konstruiert else ["*"]
                    for msg in m.get("empfaengt") or []:
                        e = out.setdefault(msg, {"nutzlast": None, "felder": [], "absender": {}, "empfaenger": {}})
                        e["empfaenger"][kenn] = sorted(liest.get(kenn, set()))
        for e in out.values():
            if not e["felder"]:
                continue
            gelesen = {f for v in e["empfaenger"].values() for f in v} & set(e["felder"])
            for v in e["empfaenger"]:
                e["empfaenger"][v] = sorted(set(e["empfaenger"][v]) & set(e["felder"]))
            gesetzt = set(e["felder"]) if any("*" in v for v in e["absender"].values()) else \
                {f for v in e["absender"].values() for f in v}
            e["nie_gelesen"] = sorted(gesetzt - gelesen) if e["empfaenger"] else []
            e["nie_gesetzt"] = sorted(set(e["felder"]) - gesetzt) if e["absender"] else []
        return dict(sorted(out.items()))


    def regeln(self) -> list[dict]:
        out = []
        for kl in self.klassen.values():
            for d, k in kl:
                for m in k["methoden"]:
                    for r in m.get("regeln") or []:
                        werte = {w: v for x in r.get("vergleiche") or [] for w, v in (x.get("werte") or {}).items()}
                        if werte:
                            out.append({"methode": self.kennung(d, k, m["name"]), "datei": k.get("datei"),
                                        "zeile": m.get("zeile"), "bedingung": r["bedingung"], "werte": werte,
                                        **({"folge": r["folge"]} if r.get("folge") else {})})
        return sorted(out, key=lambda x: (x["methode"], x["bedingung"]))


def berechnen(java: dict) -> dict:
    g = Graph(java)
    auf = g.aufrufe()
    konf = {d: {"dateien": x["konfiguration"],
                "value_felder": [{"klasse": k["name"], "feld": f["name"], "schluessel": f["konfiguration"],
                                  **{s: f[s] for s in ("standard", "wert_konfiguration") if s in f}}
                                 for k in x.get("klassen") or [] for f in k.get("felder") or [] if f.get("konfiguration")]}
            for d, x in (java.get("dienste") or {}).items() if x.get("konfiguration")}
    return {"aufrufe": auf, "dienste": g.dienste(auf), "variablen": g.variablen(), "nachrichten": g.nachrichten(auf),
            "regeln": g.regeln(), "konfiguration": konf}


def bericht(x: dict) -> str:
    L = ["# Aufrufgraph und Datenfluss (F22)", "",
         f"{len(x['aufrufe'])} Aufrufe zwischen Methoden, {len(x['dienste'])} Beziehungen zwischen Diensten, "
         f"{len(x['variablen'])} Prozessvariablen, {len(x['nachrichten'])} Nachrichten.", "",
         "## Dienste", "", "| von | nach | Art | Belege | Nachrichten |", "|---|---|---|---|---|"]
    L += [f"| {d['von']} | {d['nach']} | {d['art']} | {d['belege']} | {', '.join(d.get('nachrichten', []))} |" for d in x["dienste"]]
    L += ["", "## Prozessvariablen", "", "| Variable | schreiben | lesen |", "|---|---|---|"]
    L += [f"| {v} | {', '.join(y['schreiben']) or '–'} | {', '.join(y['lesen']) or '–'} |" for v, y in x["variablen"].items()]
    L += ["", "## Nachrichten", "", "| Nachricht | Nutzlast | gesetzt, nie gelesen | nie gesetzt |", "|---|---|---|---|"]
    L += [f"| {n} | {y['nutzlast'] or '–'} | {', '.join(y.get('nie_gelesen') or []) or '–'} | {', '.join(y.get('nie_gesetzt') or []) or '–'} |"
          for n, y in x["nachrichten"].items()]
    L += ["", "## Regeln aus dem Code (Grenzwerte)", "", "| Methode | Bedingung | Werte | Folge |", "|---|---|---|---|"]
    L += [f"| {r['methode']} | `{r['bedingung'].replace('|', '¦')}` | {', '.join(f'{k} = {v}' if k != v else v for k, v in r['werte'].items())} "
          f"| {r.get('folge', '')} |" for r in x.get("regeln") or []]
    L += ["", "## Konfiguration", ""]
    for d, k in (x.get("konfiguration") or {}).items():
        L += [f"- **{d}**: {', '.join(k['dateien'])}"]
        L += [f"  - {f['klasse']}.{f['feld']} ← `{f['schluessel']}`" + (f" = {f['wert_konfiguration']}" if "wert_konfiguration" in f else
                                                                       f" (Standard {f['standard']})" if "standard" in f else "")
              for f in k["value_felder"]]
    return "\n".join(L) + "\n"


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--java", default=str(paths.OUT / "code" / "java.json"))
    ap.add_argument("--out", default=str(paths.OUT / "code" / "aufrufe.json"))
    a = ap.parse_args(argv)
    if not Path(a.java).exists():
        print("übersprungen: out/code/java.json fehlt (quellcode/java_leser.py)")
        return
    x = berechnen(json.loads(Path(a.java).read_text(encoding="utf-8")))
    out = Path(a.out)
    out.write_text(json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(bericht(x), encoding="utf-8")
    print(f"{len(x['aufrufe'])} Aufrufe, {len(x['dienste'])} Dienst-Beziehungen, {len(x['variablen'])} Variablen, "
          f"{len(x['nachrichten'])} Nachrichten -> {out}")


if __name__ == "__main__":
    main()
