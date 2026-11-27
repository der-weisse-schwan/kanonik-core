# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Namensräume der erzeugten IRIs (Turtle, SHACL) – gesetzt vom Aufrufer, nicht fest im Paket (Kanonik G3).

  KG_IRI_WURZEL          Wurzel der Schnittstelle, z. B. urn:bsp: -> urn:bsp:codelist:…  (Standard urn:kanonik:kg:)
  KG_IRI_SCHNITTSTELLE   Teilbaum der Elemente, Shapes und Begriffe (Standard: die Wurzel)
  KG_IRI_ANNOTATION      Annotationen der XSD in den Shapes (Standard: Wurzel + annotation:)
  KG_IRI_BEGRIFFE   Namensraum der Begriffe aus den Dokumenten (Standard urn:kanonik:begriffe:)

kanonik-kg run setzt beide aus --iri-wurzel/--iri-begriffe, bevor die übrigen Module geladen werden; mit einer
Domäne kommen die Werte aus domain.yaml (iri).
"""
from __future__ import annotations

import os

WURZEL = os.environ.get("KG_IRI_WURZEL") or "urn:kanonik:kg:"
BEGRIFFE = os.environ.get("KG_IRI_BEGRIFFE") or "urn:kanonik:begriffe:"
SCHNITTSTELLE = os.environ.get("KG_IRI_SCHNITTSTELLE") or WURZEL      # eine Domäne kann ihren bisherigen Teilbaum behalten
ANNOTATION = os.environ.get("KG_IRI_ANNOTATION") or WURZEL + "annotation:"
