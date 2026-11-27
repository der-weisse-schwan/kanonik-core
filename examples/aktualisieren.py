#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Regenerate the expected reports of the examples (examples/<name>/expected/…).

  python examples/aktualisieren.py          write expected/findings.md (BPMN ↔ code) resp. expected/glossary.md
  python examples/aktualisieren.py --check  compare only; exit code 1 if a report differs (used by the tests)
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
WURZEL = HIER.parent
BPMN_CODE = ["kreditantrag", "bestellung", "urlaubsantrag"]


def _env() -> dict:
    e = {k: v for k, v in os.environ.items() if not k.endswith("_DOMAIN")}
    e.update({"KANONIK_DOMAINS": tempfile.mkdtemp(), "PYTHONPATH": os.pathsep.join([str(WURZEL), str(WURZEL / "kg")]),
              "PYTHONIOENCODING": "utf-8"})
    return e


def erzeugen() -> dict[Path, str]:
    """Expected file -> freshly generated content."""
    out: dict[Path, str] = {}
    for name in BPMN_CODE:
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([sys.executable, str(WURZEL / "bpmn_code" / "pruefen.py"), "--repo", str(HIER / name), "--out", t],
                           check=True, capture_output=True, env=_env(), cwd=WURZEL)
            out[HIER / name / "expected" / "findings.md"] = Path(t, "befunde.md").read_text(encoding="utf-8")
    b = HIER / "bibliothek-schnittstelle"
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([sys.executable, "-m", "kg.cli", "run", "--wsdl", str(b / "dienste"), "--codelists", str(b / "codelisten"),
                        "--glossar", str(b / "glossar.csv"), "--out", t], check=True, capture_output=True, env=_env(), cwd=WURZEL)
        out[b / "expected" / "glossary.md"] = Path(t, "matching", "begriffe.md").read_text(encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    abweichend = []
    for f, text in erzeugen().items():
        if a.check:
            if not f.exists() or f.read_text(encoding="utf-8") != text:
                abweichend.append(str(f.relative_to(WURZEL)))
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
            print(f"written: {f.relative_to(WURZEL)}")
    for x in abweichend:
        print(f"differs: {x} (python examples/aktualisieren.py)")
    return 1 if abweichend else 0


if __name__ == "__main__":
    sys.exit(main())
