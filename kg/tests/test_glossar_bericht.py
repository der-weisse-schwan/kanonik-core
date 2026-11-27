# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Bericht Begriffe ↔ Schnittstelle auf Englisch (Standard) und Deutsch."""
from kg.glossar_bericht import markdown

B = {"zahlen": {"begriffe": 2, "zugeordnet": 1, "felder_zugeordnet": 1, "terme_ohne_begriff": 0},
     "begriffe": [{"begriff": "Signatur", "zuordnungen": [{"term": "Signatur", "felder": ["BIB-0011"], "verfahren": "exact",
                                                            "bewertung": 1.0, "sicherheit": "sicher"}]}],
     "ohne_gegenstueck": ["Leser"], "felder_ohne_begriff": []}


def test_englisch_standard():
    t = markdown(B)
    assert t.startswith("# Glossary ↔ interface\n\n1 of 2 terms found")
    assert "| Signatur | Signatur | BIB-0011 | exact (1.0) | certain |" in t
    assert "## Terms not found in the interface\n\n- Leser" in t and t.rstrip().endswith("- none")


def test_deutsch():
    t = markdown(B, "de")
    assert t.startswith("# Begriffe ↔ Schnittstelle\n\n1 von 2 Begriffen zugeordnet")
    assert "| sicher |" in t and t.rstrip().endswith("- keine")
