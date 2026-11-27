# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Allgemeine Wörter: Benennungen, die im Dokument allgemein gebraucht werden und kein Fachbegriff sind („Code“,
„Art“, „Kennnummer“). Sie dürfen weder Datenelemente mit spezifischer Bedeutung („Control result code“) noch Begriffe
anderer Dokumente über die Benennung an sich ziehen.

Zwei Quellen:
  configuration/generic_terms.yaml  allgemein: {de: [...], en: [...]}   – Benennungen (ganze Benennung, Kleinschreibung)
  Curator                           Feld „Allgemeines Wort“ (allgemein) am Begriff – im Protokoll knowledge/curations.jsonl,
                                    daher schon vor dem Einspielen bekannt (Schnittstelle, Sprachabgleich, Begriffsabgleich)

Wirkung (siehe Aufrufer):
  kg/concepts.py      Datenelemente mit allgemeinem deutschen Namen: mit eigenem englischen Namen eigener Begriff
                          („Code (Control result code)“), sonst Zuordnung zum allgemeinen Begriff nur als Vorschlag;
                          keine englischen Synonyme aus den Datenelementen
  link_languages.py       keine Vorschläge aus englischer Benennung, Datenelement oder Abkürzung
  link_terms.py           keine Vorschläge (gleiche Benennung, Embedding …) mit allgemeinen Begriffen
  rule_anchors.py         Regeln nicht über ein allgemeines Wort an Begriffe binden
"""
from __future__ import annotations

import json
import re

from kanonik import config, paths

FIELD = "allgemein"
_CUR: dict = {}


def norm(s) -> str:
    s = re.sub(r"[\s_]+", " ", str(s or "")).strip().casefold()
    return re.sub(r"^(the|a|an|der|die|das|ein|eine) ", "", s).strip()


def words(lang: str | None = None) -> set[str]:
    """Allgemeine Benennungen aus configuration/generic_terms.yaml (allgemein.de/en)."""
    d = (config.load("generic_terms") or {}).get(FIELD) or {}
    langs = [lang] if lang else list(d)
    return {norm(w) for k in langs for w in (d.get(k) or [])}


def curated(path=None) -> dict[str, bool]:
    """Knoten-ID -> allgemein (letzter Stand im Kurationsprotokoll); zwischengespeichert bis zur Änderung der Datei."""
    f = path or paths.CURATIONS
    try:
        key = (str(f), f.stat().st_mtime_ns)
    except OSError:
        return {}
    if _CUR.get("key") != key:
        out = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            ch = (e.get("changes") or {}).get(FIELD)
            if e.get("node_id") and ch is not None:
                out[e["node_id"]] = bool(ch.get("new"))
        _CUR.update({"key": key, "data": out})
    return _CUR["data"]


def is_general(node_id: str | None, props: dict | None = None) -> bool:
    """Allgemeines Wort: im Curator so markiert (Eigenschaft bzw. Protokoll) oder Benennung in der Konfiguration."""
    p = props or {}
    if node_id and node_id in curated():
        return curated()[node_id]
    if p.get(FIELD) is not None:
        return bool(p.get(FIELD))
    label = p.get("prefLabel") or p.get("label") or p.get("name")
    return bool(label) and norm(label) in words()


def label_general(label: str, node_id: str | None = None) -> bool:
    """Für die Schnittstelle: deutscher Name eines Datenelements bzw. der Begriff, auf den er zeigt."""
    if node_id and curated().get(node_id) is not None:
        return curated()[node_id]
    return norm(label) in words("de") or norm(label) in words()


def why(node_id: str | None, props: dict | None = None) -> str | None:
    """Warum allgemein: 'curator' (markiert) bzw. 'konfiguration' (configuration/generic_terms.yaml); sonst None."""
    p = props or {}
    if node_id and node_id in curated():
        return "curator" if curated()[node_id] else None
    if p.get(FIELD) is not None:
        return "curator" if p.get(FIELD) else None
    label = p.get("prefLabel") or p.get("label") or p.get("name")
    return "konfiguration" if label and norm(label) in words() else None
