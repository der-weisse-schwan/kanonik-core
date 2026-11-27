# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Texte der Domäne (Stufe G2): Prompts der Sprachmodelle, kurze Textbausteine und Sprache kommen aus der Domäne.

  prompt(name, standard)   Prompt-Vorlage: configuration/prompts/<name>.txt der Domäne (bzw. des Kerns), sonst
                           standard (neutrale Fassung im Code). Platzhalter ${…} werden aus domain.yaml → texte
                           gefüllt (string.Template, fehlende bleiben stehen); {…} bleibt für .format() der Aufrufer.
  text(key, standard)      kurzer Baustein aus domain.yaml → texte (z. B. system, dokumentart, fachgebiet)
  werte()                  alle Bausteine (Vorgaben des Kerns, überschrieben durch die Domäne)
  sprache()                Hauptsprache der Domäne (domain.yaml → sprachen[0], Standard de)
  iri(key)                 Namensräume der Domäne (begriffe, schnittstelle, bpmn, dokument)
  schema(datei, kern)      JSON-Schema der Extraktion: wörtlich aus der Domäne bzw. Kern-Datei mit ${…}

Eine Domäne, die ihre Prompts wörtlich festlegen will, legt sie als Dateien ab; neue Domänen kommen mit den
neutralen Vorlagen und ein paar Bausteinen in domain.yaml aus.
"""
from __future__ import annotations

from pathlib import Path
from string import Template

from kanonik import config, domain

STANDARD = {
    "system": "das IT-System",                 # Name des Zielsystems (z. B. Shop)
    "systemrolle": "System",                   # Rollenbenennung für systemgesteuerte Schritte: „<system> (System)“
    "fachgebiet": "das Fachgebiet der Domäne",
    "dokumentart": "Fachdokument",             # Fachkonzept, Handbuch …
    "organisation": "die Organisation",        # z. B. Shop-Betreiber
    "teilnehmer": "Teilnehmer",                # die andere Seite (Wirtschaftsbeteiligte, Kunde …)
    "teilnehmer_software": "Software des Teilnehmers",
    "projekt": "Kanonik",                      # Name im Chat („Wissensgraph des Projekts …“)
}


def werte() -> dict:
    t = dict(STANDARD)
    t.update({k: str(v) for k, v in ((domain.info().get("texte") or {}).items()) if isinstance(v, (str, int, float))})
    return t


def iri(key: str) -> str:
    """Namensraum (IRI-Präfix) der Domäne: domain.yaml → iri (begriffe, schnittstelle_wurzel, schnittstelle (Teilbaum der
    Elemente und Shapes, Standard = Wurzel), annotation (Annotationen der XSD in den Shapes), bpmn, dokument), sonst
    urn:kanonik:<domäne>:… – ändern nur zusammen mit allem, was die IRIs schon verwendet (Turtle, SKOS, SHACL)."""
    i = domain.info()
    n = i.get("name") or "domaene"
    eig = i.get("iri") or {}
    wurzel = str(eig.get("schnittstelle_wurzel") or f"urn:kanonik:{n}:if:")
    std = {"begriffe": f"urn:kanonik:{n}:", "schnittstelle_wurzel": wurzel, "schnittstelle": wurzel,
           "annotation": wurzel + "annotation:",
           "bpmn": f"urn:kanonik:{n}:bpmn:", "dokument": f"urn:kanonik:{n}:dok:"}
    return str(eig.get(key) or std[key])


def text(key: str, standard: str | None = None) -> str:
    w = werte()
    return w.get(key, standard if standard is not None else "")


def sprache() -> str:
    s = domain.info().get("sprachen") or ["de"]
    return str(s[0])


def _datei(name: str) -> str | None:
    for d in config.directories():
        f = d / "prompts" / f"{name}.txt"
        if f.exists():
            t = f.read_text(encoding="utf-8")
            return t[:-1] if t.endswith("\n") else t
    return None


def schema(datei: str, kern: Path) -> dict:
    """JSON-Schema einer Extraktion: configuration/prompts/<datei> der Domäne (wörtlich), sonst die Datei des Kerns
    (kern) mit ${…} aus werte() – Beispiele und Systemnamen passen so zur Domäne."""
    import json
    for d in config.directories():
        f = d / "prompts" / datei
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return json.loads(Template(kern.read_text(encoding="utf-8")).safe_substitute(werte()))


def prompt(name: str, standard: str, **extra) -> str:
    """Vorlage der Domäne bzw. standard; ${…} aus werte() und extra."""
    vorlage = _datei(name)
    return Template(standard if vorlage is None else vorlage).safe_substitute({**werte(), **extra})
