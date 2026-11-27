# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Befehle des Kerns schreiben auch dann, wenn die Ausgabe einen anderen Zeichensatz hat (Windows mit Umleitung:
cp1252) – ohne UnicodeEncodeError bei „↔“, „→“ oder „„…““ (kanonik.konsole)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[2]
KREDIT = Path(__file__).resolve().parents[2] / "examples" / "kreditantrag"


def _lauf(args, tmp_path):
    e = {k: v for k, v in os.environ.items() if not k.endswith("_DOMAIN")}
    e.update({"PYTHONIOENCODING": "cp1252", "KANONIK_DOMAINS": str(tmp_path / "leer"), "KANONIK_NO_MAKE_OUT": "1",
              "PYTHONPATH": os.pathsep.join([str(WURZEL), str(WURZEL / "kg")])})
    r = subprocess.run([sys.executable, *map(str, args)], cwd=WURZEL, env=e, capture_output=True, timeout=300)
    assert r.returncode in (0, 1), r.stderr.decode("utf-8", "replace")[-2000:]
    assert b"UnicodeEncodeError" not in r.stderr
    return r.stdout.decode("utf-8")


@pytest.mark.parametrize("befehl", [["-m", "kanonik.annahmen"], ["kg/kg/cli.py", "--help"], ["bpmn_code/pruefen.py", "--help"],
                                    ["bpmn_code/quelle.py", "--help"], ["quellcode/java_leser.py", "--help"],
                                    ["quellcode/schnittstellen_aus_code.py", "--help"], ["quellcode/aufrufgraph.py", "--help"]])
def test_ausgabe_cp1252(befehl, tmp_path):
    out = _lauf(befehl, tmp_path)
    assert out.strip()


def test_annahmen_mit_sonderzeichen(tmp_path):
    assert "↔" in _lauf(["-m", "kanonik.annahmen"], tmp_path)
