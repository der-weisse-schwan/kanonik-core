# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Die Beispiele (examples/) liefern genau ihre erwarteten Berichte (expected/) – jede Änderung an Regeln oder Texten
fällt hier auf; neu schreiben mit python examples/aktualisieren.py."""
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]


def test_erwartete_berichte():
    r = subprocess.run([sys.executable, str(WURZEL / "examples" / "aktualisieren.py"), "--check"], capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_jedes_beispiel_dokumentiert():
    for d in (WURZEL / "examples").iterdir():
        if d.is_dir() and not d.name.startswith((".", "_")):
            assert (d / "README.md").is_file() and any((d / "expected").glob("*.md")), d.name
