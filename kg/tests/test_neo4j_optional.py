# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Neo4j-Treiber ist optional (Extra neo4j): ohne ihn bricht --neo4j-uri vor dem Lauf mit Hinweis ab."""
import sys

import pytest


def test_ohne_treiber(monkeypatch, tmp_path, capsys):
    from kg import cli
    from kg.graph import NEO4J_HINWEIS, neo4j_treiber
    monkeypatch.setitem(sys.modules, "neo4j", None)          # import neo4j -> ImportError
    with pytest.raises(SystemExit) as e:
        cli.main(["run", "--api", str(tmp_path / "x.yaml"), "--glossar", str(tmp_path / "g.csv"), "--out", str(tmp_path / "o"),
                  "--neo4j-uri", "bolt://localhost:7687"])
    assert e.value.code == 2 and 'pip install "kanonik-core[neo4j]"' in capsys.readouterr().err
    assert not (tmp_path / "o").exists()                       # vor dem Lauf abgebrochen
    with pytest.raises(RuntimeError, match="kanonik-core\\[neo4j\\]"):
        neo4j_treiber()
    assert "neo4j" in NEO4J_HINWEIS
