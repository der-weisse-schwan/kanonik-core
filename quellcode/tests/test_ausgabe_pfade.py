# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Erzeugte Dateien ohne absolute Pfade (kanonik.paths.ausgabe, Befund 30.12.2026): java.json und bpmn_quelle.json
nannten das Code-Repository mit absolutem Pfad – unter Windows mit dem Benutzernamen."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import java_leser as J  # noqa: E402
from kanonik import paths  # noqa: E402


def test_ausgabe_nie_absolut(tmp_path, monkeypatch):
    dom = tmp_path / "domaenen" / "shop"
    (dom / "out").mkdir(parents=True)
    monkeypatch.setattr(paths, "BASE", dom)
    assert paths.ausgabe(dom / "out" / "code") == "out/code"
    assert paths.ausgabe(tmp_path / "repos" / "shop") == "../../repos/shop"     # wie code.repo in input/inputs.json
    assert paths.ausgabe(None) is None
    for p in (dom, tmp_path / "x" / "y.json"):
        assert not Path(paths.ausgabe(p)).is_absolute()
    assert paths.aus_ausgabe("../../repos/shop") == (tmp_path / "repos" / "shop").resolve()
    assert paths.aus_ausgabe(str(tmp_path)) == tmp_path                         # ältere Dateien: absolut bleibt gültig


def test_java_json_ohne_absoluten_pfad(tmp_path, monkeypatch):
    dom = tmp_path / "domaenen" / "shop"
    dom.mkdir(parents=True)
    repo = tmp_path / "repos" / "shop"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "A.java").write_text("package de.x;\npublic class A {}\n", encoding="utf-8")
    monkeypatch.setattr(paths, "BASE", dom)
    ziel = tmp_path / "java.json"
    J.main(["--repo", str(repo), "--out", str(ziel)])
    x = json.loads(ziel.read_text(encoding="utf-8"))
    assert x["repo"] == "../../repos/shop"
    assert str(tmp_path) not in ziel.read_text(encoding="utf-8").replace("\\\\", "\\")
