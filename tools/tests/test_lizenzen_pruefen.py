# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""tools/lizenzen_pruefen.py: SPDX-Ausdrücke, Regeln, Ausnahmen, Vorbereitung der Pakete, Bewertung einer ScanCode-Ausgabe
(ohne ScanCode). Gleiche Datei in kanonik und kanonik-core."""
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("lizenzen_pruefen", Path(__file__).resolve().parents[1] / "lizenzen_pruefen.py")
LP = importlib.util.module_from_spec(spec)
spec.loader.exec_module(LP)

REGELN = """
eigene: [mein-paket]
erlaubt: [MIT, BSD-3-Clause, Apache-2.0, "GPL-3.0-or-later WITH GCC-exception-3.1"]
pruefen: [LGPL-*, LicenseRef-scancode-free-unknown]
verboten: [GPL-*, AGPL-*]
ignorieren: [LicenseRef-scancode-unknown-license-reference]
ausnahmen:
  gebuendelt: {grund: "Laufzeitbibliothek mit Ausnahme", lizenzen: [GPL-3.0-only]}
  bestaetigt_paket: {grund: "geprüft", bestaetigt: true}
  "muster-*": {grund: "Muster"}
"""


@pytest.fixture
def regeln(tmp_path):
    f = tmp_path / "regeln.yaml"
    f.write_text(REGELN, encoding="utf-8")
    return LP.regeln_laden(f)


def test_ausdruecke(regeln):
    st = lambda a: LP.bewerten(LP.zerlegen(a), regeln)  # noqa: E731
    assert st("MIT") == 0 and st("MIT OR GPL-3.0-only") == 0 and st("MIT AND GPL-3.0-only") == 3
    assert st("GPL-3.0-or-later WITH GCC-exception-3.1") == 0                 # genauere Regel vor „GPL-*“
    assert st("GPL-2.0-only WITH Unbekannt-exception") == 3                    # unbekannte Ausnahme: wie die Lizenz
    assert st("(Apache-2.0 OR LGPL-3.0-only) AND BSD-3-Clause") == 0
    assert st("LicenseRef-scancode-unknown-license-reference") == LP.NEUTRAL
    assert st("MIT AND LicenseRef-scancode-unknown-license-reference") == 0
    assert st("Erfunden-1.0") == LP.RANG["unbekannt"] and st("lgpl-2.1-only") == 1   # Groß-/Kleinschreibung egal
    assert LP.ursachen(LP.zerlegen("MIT AND (LGPL-2.1-only OR GPL-2.0-only)"), regeln) == ["LGPL-2.1-only"]
    assert LP.blaetter(LP.zerlegen("(A AND B) OR C WITH D")) == ["A", "B", "C WITH D"]
    assert LP.ausnahme_zu("Muster_Eins", regeln)["grund"] == "Muster" and LP.ausnahme_zu("gebuendelt", regeln)["lizenzen"]
    assert LP.ausnahme_zu("anderes", regeln) is None
    for falsch in ("(MIT AND BSD-3-Clause", "MIT AND", "MIT BSD-3-Clause"):
        with pytest.raises(ValueError):
            LP.zerlegen(falsch)
    assert LP.zerlegen("") is None


def test_regeln_ausnahme_ohne_grund(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text("ausnahmen:\n  x: {bestaetigt: true}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        LP.regeln_laden(f)


def test_vorbereiten(tmp_path):
    d = tmp_path / "site" / "Ein_Paket-1.0.dist-info"
    (d / "licenses" / "sub").mkdir(parents=True)
    (d / "METADATA").write_text("Metadata-Version: 2.4\nName: Ein_Paket\nLicense: Zeile 1\n        Zeile 2\n"
                                "Description: lang\n        GPL im Text\nLicense-Expression: MIT\n\n# README\nGPL-3.0\n", encoding="utf-8")
    (d / "LICENSE.txt").write_text("MIT", encoding="utf-8")
    (d / "licenses" / "sub" / "COPYING").write_text("BSD", encoding="utf-8")
    (d / "RECORD").write_text("x", encoding="utf-8")
    ziel = tmp_path / "ziel"
    o = LP.vorbereiten([{"name": "Ein_Paket", "version": "1.0", "pfad": d}], ziel)
    assert list(o) == ["ein-paket-1.0.dist-info"]
    p = ziel / "ein-paket-1.0.dist-info"
    assert sorted(str(x.relative_to(p)) for x in p.rglob("*") if x.is_file()) == [
        "LICENSE-EXPRESSION.spdx", "LICENSE.txt", "METADATA", "licenses/sub/COPYING"]
    assert (p / "LICENSE-EXPRESSION.spdx").read_text(encoding="utf-8") == "SPDX-License-Identifier: MIT\n"
    meta = (p / "METADATA").read_text(encoding="utf-8")
    assert "Zeile 2" in meta and "License-Expression: MIT" in meta and "GPL" not in meta and "README" not in meta


def test_kurze_treffer_sind_erwaehnungen():
    f = {"license_detections": [{"matches": [
        {"license_expression_spdx": "PSF-2.0", "matched_length": 300, "matcher": "2-aho"},
        {"license_expression_spdx": "GPL-1.0-or-later", "matched_length": 3, "matcher": "2-aho"},
        {"license_expression_spdx": "MIT OR Apache-2.0", "matched_length": 5, "matcher": "1-spdx-id"}]}]}
    assert LP.datei_ausdruck(f) == ("PSF-2.0 AND (MIT OR Apache-2.0)", ["GPL-1.0-or-later"])
    assert LP.datei_ausdruck({"detected_license_expression_spdx": "MIT"}) == ("MIT", [])


def scan(*pakete):
    """ScanCode-Ausgabe im Format 4.x: je Paket (ordner, deklariert, {datei: ausdruck})."""
    pk, files = [], []
    for ordner, dekl, dateien in pakete:
        name, version = ordner.rsplit(".dist-info", 1)[0].rsplit("-", 1)
        pk.append({"name": name, "version": version, "declared_license_expression_spdx": dekl,
                   "datafile_paths": [f"{ordner}/METADATA"]})
        files.append({"path": f"{ordner}/METADATA", "type": "file", "detected_license_expression_spdx": dekl})
        files += [{"path": f"{ordner}/{n}", "type": "file", "detected_license_expression_spdx": a} for n, a in dateien.items()]
    return {"headers": [{"tool_version": "33.0.0"}], "packages": pk, "files": files}


def test_auswerten_und_main(regeln, tmp_path, capsys):
    s = scan(("frei-1.0.dist-info", "MIT AND LicenseRef-scancode-unknown-license-reference", {"licenses/LICENSE": "MIT"}),
             ("gebuendelt-2.0.dist-info", "BSD-3-Clause", {"LICENSE.txt": "BSD-3-Clause AND GPL-3.0-only"}),
             ("feld-1.0.dist-info", "LicenseRef-scancode-unknown", {"LICENSE": "MIT"}),      # Lizenzdatei entscheidet
             ("leer-1.0.dist-info", "LicenseRef-scancode-unknown", {}),
             ("schwach-1.0.dist-info", "LGPL-2.1-only", {}),
             ("bestaetigt_paket-1.0.dist-info", "AGPL-3.0-only", {}),
             ("streng-1.0.dist-info", "MIT", {"COPYING": "GPL-2.0-only"}),
             ("mein-paket-0.1.dist-info", "GPL-3.0-only", {}))
    erg = {r["paket"]: r for r in LP.auswerten(s, regeln)}
    assert "mein-paket" not in erg
    assert {k: v["urteil"] for k, v in erg.items()} == {
        "frei": "ok", "gebuendelt": "ausnahme", "feld": "ok", "leer": "unbekannt", "schwach": "pruefen",
        "bestaetigt_paket": "ausnahme", "streng": "verboten"}
    assert erg["gebuendelt"]["bestaetigt"] is False and erg["bestaetigt_paket"]["bestaetigt"] is True
    assert erg["streng"]["kritisch"] == ["GPL-2.0-only"] and erg["frei"]["lizenzen"] == ["MIT"]
    r = tmp_path / "regeln.yaml"
    r.write_text(REGELN, encoding="utf-8")
    f = tmp_path / "scan.json"
    f.write_text(json.dumps(s), encoding="utf-8")
    notice = tmp_path / "NOTICE"
    notice.write_text("frei MIT\ngebuendelt BSD\nschwach, bestaetigt_paket und streng\n", encoding="utf-8")
    assert LP.main(["--regeln", str(r), "--scan", str(f), "--bericht", str(tmp_path / "b"), "--notice", str(notice)]) == 1
    md = (tmp_path / "b" / "lizenzen.md").read_text(encoding="utf-8")
    assert "| streng | 1.0 | verboten |" in md and "Ausnahme (unbestätigt)" in md and "Nicht in NOTICE genannt: leer, feld" in md
    j = json.loads((tmp_path / "b" / "lizenzen.json").read_text(encoding="utf-8"))
    assert j["scancode"] == "33.0.0" and len(j["pakete"]) == 7 and sorted(j["nicht_in_notice"]) == ["feld", "leer"]
    # ohne verbotene und unbekannte: 0, mit --streng scheitern auch Warnungen
    s2 = scan(("frei-1.0.dist-info", "MIT", {}), ("schwach-1.0.dist-info", "LGPL-2.1-only", {}))
    f.write_text(json.dumps(s2), encoding="utf-8")
    assert LP.main(["--regeln", str(r), "--scan", str(f), "--bericht", str(tmp_path / "c")]) == 0
    assert LP.main(["--regeln", str(r), "--scan", str(f), "--bericht", str(tmp_path / "c"), "--streng", "--github"]) == 1
    assert "::error title=Lizenz schwach::" in capsys.readouterr().out
    assert LP.main(["--regeln", str(tmp_path / "fehlt.yaml"), "--scan", str(f)]) == 2


def test_drittanbieter(regeln, tmp_path):
    """Unterlagen für die Auslieferung: Hinweise mit Lizenz, Copyright und Pflichten, Original-Lizenztexte, SBOM."""
    pakete = tmp_path / "pakete"
    (pakete / "frei-1.0.dist-info" / "licenses").mkdir(parents=True)
    (pakete / "frei-1.0.dist-info" / "licenses" / "LICENSE").write_text("MIT License …", encoding="utf-8")
    (pakete / "frei-1.0.dist-info" / "METADATA").write_text("Name: frei\n", encoding="utf-8")
    (pakete / "gebuendelt-2.0.dist-info").mkdir()
    s = scan(("frei-1.0.dist-info", "MIT", {"licenses/LICENSE": "MIT"}), ("gebuendelt-2.0.dist-info", "BSD-3-Clause", {}))
    s["files"][1]["copyrights"] = [{"copyright": "Copyright (c) 2026  Beispiel GmbH"}]
    f = tmp_path / "scan.json"
    f.write_text(json.dumps(s), encoding="utf-8")
    r = tmp_path / "regeln.yaml"
    r.write_text(REGELN.replace('gebuendelt: {grund: "Laufzeitbibliothek mit Ausnahme", lizenzen: [GPL-3.0-only]}',
                                'gebuendelt: {grund: "Laufzeitbibliothek", lizenzen: [GPL-3.0-only], pflichten: "Lizenztext beilegen"}'),
                 encoding="utf-8")
    sbom = tmp_path / "sbom.json"
    sbom.write_text('{"bomFormat": "CycloneDX"}', encoding="utf-8")
    ziel = tmp_path / "dritt"
    assert LP.main(["--regeln", str(r), "--scan", str(f), "--pakete", str(pakete), "--sbom", str(sbom), "--drittanbieter", str(ziel),
                    "--bericht", str(tmp_path / "b"), "--titel", "Beispiel"]) == 0
    t = (ziel / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
    assert "THIRD-PARTY-NOTICES – Beispiel" in t and "frei 1.0\n  Lizenz: MIT" in t and "Copyright (c) 2026 Beispiel GmbH" in t
    assert "Hinweis: Lizenztext beilegen" in t and "THIRD-PARTY-LICENSES/frei-1.0/ (licenses/LICENSE)" in t
    assert (ziel / "THIRD-PARTY-LICENSES" / "frei-1.0" / "licenses" / "LICENSE").read_text(encoding="utf-8") == "MIT License …"
    assert not (ziel / "THIRD-PARTY-LICENSES" / "frei-1.0" / "METADATA").exists()
    assert "keine eigene Lizenzdatei" in (ziel / "THIRD-PARTY-LICENSES" / "gebuendelt-2.0" / "LICENSE-AUS-METADATEN.txt").read_text(encoding="utf-8")
    assert json.loads((ziel / "THIRD-PARTY-SBOM.json").read_text(encoding="utf-8"))["bomFormat"] == "CycloneDX"
