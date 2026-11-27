# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Konsolenausgabe in UTF-8 – auch unter Windows, wenn die Ausgabe umgeleitet wird (Pipe, Datei, CI, Tests).

Python schreibt dort sonst im Zeichensatz der Konsole (cp1252) und bricht bei Zeichen wie „↔“ oder „→“ mit
UnicodeEncodeError ab. Jeder Befehl des Kerns ruft utf8() am Anfang von main() auf.
"""
from __future__ import annotations

import sys


def utf8() -> None:
    """stdout und stderr auf UTF-8 umstellen, wenn sie etwas anderes verwenden (Fehler werden ersetzt, nie Abbruch)."""
    for strom in (sys.stdout, sys.stderr):
        if strom is not None and (getattr(strom, "encoding", "") or "").lower().replace("-", "") != "utf8":
            try:
                strom.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):     # kein TextIOWrapper (z. B. in Tests ersetzt)
                pass
