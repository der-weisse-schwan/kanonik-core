# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Text: Stammformen, Schlüssel, Komposita (erfundene Wörter einer Bibliothek). Tests mit echten Schnittstellen
(WSDL-Satz, Nachrichtenstrukturen, Codelisten einer Domäne) stehen außerhalb des offenen Kerns
(tools/tests/test_kg_echte_daten.py)."""
from __future__ import annotations

import pytest

from kg.lexicon import Splitter
from kg.text import fold, key, stem


# ------------------------------------------------------------------ Text
@pytest.mark.parametrize("a,b,same", [
    ("Besteller", "Bestellers", True), ("Besteller", "Bestellung", False),
    ("Sicherheit", "Sicherheiten", True), ("Ausleihe", "Ausleiher", False),
    ("ergänzende", "ergänzenden", True), ("Zweigstelle", "Zweigstellen", True),
])
def test_stem(a, b, same):
    assert (stem(fold(a)) == stem(fold(b))) is same


def test_key_ignores_function_words():
    assert key("Datum der Annahme") == key("Datum Annahme")


def test_compound_split():
    sp = Splitter({"ausleih", "zweigstelle", "kontroll", "ergebnis"})
    assert sp.split("ausleihzweigstelle") == ["ausleih", "zweigstelle"]
    assert sp.split("kontrollergebnis") == ["kontroll", "ergebnis"]
