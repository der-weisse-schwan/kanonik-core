# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Ausgaben für CI: SARIF 2.1.0 (Regeln, Stellen mit Zeile, Fingerabdruck) und GitHub-Anmerkungen, Zusammenfassung und
Ausgaben (--github) – am Beispiel Urlaubsantrag (Camunda 7)."""
import json
import os
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
URLAUB = WURZEL / "examples" / "urlaubsantrag"


def _lauf(tmp_path, *extra):
    env = {k: v for k, v in os.environ.items() if not k.endswith("_DOMAIN")}
    env.update({"KANONIK_DOMAINS": str(tmp_path / "leer"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
                "GITHUB_OUTPUT": str(tmp_path / "output.txt"), "PYTHONPATH": os.pathsep.join([str(WURZEL), str(WURZEL / "kg")])})
    return subprocess.run([sys.executable, str(WURZEL / "bpmn_code" / "pruefen.py"), "--repo", ".", "--out", str(tmp_path / "b"), *extra],
                          cwd=URLAUB, env=env, capture_output=True, text=True, timeout=300)


def test_sarif(tmp_path):
    assert _lauf(tmp_path).returncode == 0
    s = json.loads((tmp_path / "b" / "befunde.sarif").read_text(encoding="utf-8"))
    run = s["runs"][0]
    assert s["version"] == "2.1.0" and run["tool"]["driver"]["name"] == "Kanonik Core"
    regeln = [r["id"] for r in run["tool"]["driver"]["rules"]]
    assert "job_ohne_worker" in regeln and "variable_abweichend" in regeln
    orte = {(r["ruleId"], l["physicalLocation"]["artifactLocation"]["uri"], l["physicalLocation"]["region"]["startLine"])
            for r in run["results"] for l in r["locations"]}
    assert ("job_ohne_worker", "src/main/resources/urlaubsantrag.bpmn", 12) in orte              # Element im Modell
    assert ("start_ohne_modell", "src/main/java/de/beispiel/urlaub/UrlaubController.java", 19) in orte   # Methode im Code
    assert all(r["partialFingerprints"]["kanonikKey/v1"] and r["level"] in ("error", "warning") for r in run["results"])
    assert all(regeln[r["ruleIndex"]] == r["ruleId"] for r in run["results"])


def test_github_anmerkungen_und_ausgaben(tmp_path):
    r = _lauf(tmp_path, "--github", "--streng")
    assert r.returncode == 1                                                                     # --streng: Befunde -> 1
    zeilen = [z for z in r.stdout.splitlines() if z.startswith("::")]
    assert len(zeilen) == 4 and sum(z.startswith("::error ") for z in zeilen) == 3
    assert any(z.startswith("::error file=src/main/resources/urlaubsantrag.bpmn,line=12,title=Job without worker%3A") for z in zeilen)
    aus = dict(z.split("=", 1) for z in (tmp_path / "output.txt").read_text(encoding="utf-8").splitlines())
    assert aus["findings"] == "4" and aus["errors"] == "3" and aus["sarif"].endswith("befunde.sarif")
    assert (tmp_path / "summary.md").read_text(encoding="utf-8").startswith("# BPMN ↔ code: findings")


def test_maskieren():
    sys.path.insert(0, str(WURZEL))
    from bpmn_code.pruefen import _gh
    assert _gh("a%b\nc") == "a%25b%0Ac" and _gh("x: y, z", True) == "x%3A y%2C z"
