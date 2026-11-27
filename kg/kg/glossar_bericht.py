# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Bericht Begriffe ↔ Schnittstelle (offener Kern): je Begriff des Glossars die Felder der Schnittstelle, die ihn
tragen (über Terme und den Begriffsabgleich in matching.py), mit Verfahren, Bewertung und Sicherheit; dazu Begriffe
ohne Gegenstück und Felder ohne Begriff. Schreibt matching/begriffe.json und matching/begriffe.md
(Sprache des Berichts: en bzw. de, kanonik-kg run --sprache).

Sicherheit: sicher ab Bewertung 0.9 (gleich, Abkürzung, gleiches Kompositum), wahrscheinlich ab 0.6, sonst unsicher
(Wortnähe) – die Bewertung je Verfahren steht in matching.METHOD_SCORE.
"""
from __future__ import annotations

import json
from pathlib import Path


def sicherheit(score: float) -> str:
    return "sicher" if score >= 0.9 else "wahrscheinlich" if score >= 0.6 else "unsicher"


def berechnen(m, va) -> dict:
    """m: Matcher nach run(); va: VA bzw. Glossar (load_glossar)."""
    terme = {t.id: t for t in m.terms.values()}               # m.terms: Schlüssel -> Term; Verweise über die ID
    je_begriff: dict[str, list] = {c.id: [] for c in va.concepts}
    belegt = set()
    for l in m.links:
        if l.rel != "MATCHES" or l.target_type != "Concept" or l.target_id not in je_begriff:
            continue
        t = terme.get(l.source_id)
        felder = sorted({s["id"] for s in (t.sources if t else []) if s.get("type") == "DataElement"})
        belegt.add(l.source_id)
        je_begriff[l.target_id].append({"term": l.source_label, "felder": felder, "verfahren": l.method, "bewertung": l.score,
                                        "sicherheit": sicherheit(l.score), "beleg": l.evidence})
    begriffe = []
    for c in va.concepts:
        z = sorted(je_begriff[c.id], key=lambda x: -x["bewertung"])
        begriffe.append({"id": c.id, "begriff": c.pref_label, "synonyme": c.alt_labels, "abkuerzungen": c.abbreviations,
                         "zuordnungen": z, "felder": sorted({f for x in z for f in x["felder"]})})
    ohne_begriff = sorted(({"term": t.label, "felder": sorted({s["id"] for s in t.sources if s.get("type") == "DataElement"})}
                           for tid, t in terme.items() if tid not in belegt and not t.generic
                           and any(s.get("type") == "DataElement" for s in t.sources)), key=lambda x: x["term"])
    return {"begriffe": begriffe, "ohne_gegenstueck": [b["begriff"] for b in begriffe if not b["zuordnungen"]],
            "felder_ohne_begriff": ohne_begriff,
            "zahlen": {"begriffe": len(begriffe), "zugeordnet": sum(1 for b in begriffe if b["zuordnungen"]),
                       "felder_zugeordnet": len({f for b in begriffe for f in b["felder"]}),
                       "terme_ohne_begriff": len(ohne_begriff)}}


TEXTE = {
    "de": {"titel": "Begriffe ↔ Schnittstelle",
           "zahlen": "{zugeordnet} von {begriffe} Begriffen zugeordnet · {felder_zugeordnet} Felder mit Begriff · "
                     "{terme_ohne_begriff} Benennungen der Schnittstelle ohne Begriff",
           "kopf": "| Begriff | Benennung in der Schnittstelle | Felder | Verfahren | Sicherheit |",
           "ohne_gegenstueck": "Begriffe ohne Gegenstück in der Schnittstelle", "keine": "keine",
           "ohne_begriff": "Benennungen der Schnittstelle ohne Begriff",
           "sicherheit": {"sicher": "sicher", "wahrscheinlich": "wahrscheinlich", "unsicher": "unsicher"}},
    "en": {"titel": "Glossary ↔ interface",
           "zahlen": "{zugeordnet} of {begriffe} terms found · {felder_zugeordnet} fields with a term · "
                     "{terme_ohne_begriff} names in the interface without a term",
           "kopf": "| Term | Name in the interface | Fields | Method | Confidence |",
           "ohne_gegenstueck": "Terms not found in the interface", "keine": "none",
           "ohne_begriff": "Names in the interface without a term",
           "sicherheit": {"sicher": "certain", "wahrscheinlich": "likely", "unsicher": "uncertain"}},
}


def markdown(b: dict, sprache: str = "en") -> str:
    """Bericht als Markdown; sprache en (Standard) oder de. Schlüssel in begriffe.json bleiben gleich."""
    t = TEXTE.get(sprache, TEXTE["en"])
    L = ["# " + t["titel"], "", t["zahlen"].format(**b["zahlen"]), "", t["kopf"], "|---|---|---|---|---|"]
    for x in b["begriffe"]:
        for y in x["zuordnungen"]:
            L.append(f"| {x['begriff']} | {y['term']} | {', '.join(y['felder'][:4])}{' …' if len(y['felder']) > 4 else ''} | "
                     f"{y['verfahren']} ({y['bewertung']}) | {t['sicherheit'][y['sicherheit']]} |")
    L += ["", "## " + t["ohne_gegenstueck"], ""] + ([f"- {x}" for x in b["ohne_gegenstueck"]] or ["- " + t["keine"]])
    L += ["", "## " + t["ohne_begriff"], ""] + \
         ([f"- {x['term']}: {', '.join(x['felder'][:4])}" for x in b["felder_ohne_begriff"]] or ["- " + t["keine"]])
    return "\n".join(L) + "\n"


def schreiben(m, va, ordner: Path, sprache: str = "en") -> dict:
    b = berechnen(m, va)
    ordner.mkdir(parents=True, exist_ok=True)
    (ordner / "begriffe.json").write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    (ordner / "begriffe.md").write_text(markdown(b, sprache), encoding="utf-8")
    return b
