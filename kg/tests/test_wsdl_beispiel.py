# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""WSDL/XSD mit einem erfundenen Archiv (examples/bibliothek-schnittstelle: Bibliothek mit zwei Services, drei Nachrichten, zwei
Codelisten): Parser, Anordnungen als Ordner, ZIP je Service und Sammel-ZIP, Inventar, SHACL mit erzeugten Instanzen
und Verstößen, Gesamtlauf mit Glossar. Ersetzt für den offenen Kern die Tests mit echten Schnittstellen."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from rdflib import Literal
from rdflib.namespace import XSD

from kg.codelists import load_codelists
from kg.shacl import IF, ShaclBuilder
from kg.wsdl_xsd import load_service_archives

from instance import build_instance

HIER = Path(__file__).resolve().parent
BSP = HIER.parents[1] / "examples" / "bibliothek-schnittstelle"
DIENSTE, CODELISTEN = BSP / "dienste", BSP / "codelisten"
AUSLEIHE, MAHNUNG = "de.beispiel.bibliothek.service.Ausleihe1", "de.beispiel.bibliothek.service.ProcessMahnung1"


@pytest.fixture(scope="module")
def ss():
    return load_service_archives([DIENSTE])


@pytest.fixture(scope="module")
def cls():
    return load_codelists(CODELISTEN)


@pytest.fixture(scope="module")
def shapes(ss, cls):
    pytest.importorskip("pyshacl")
    return ShaclBuilder(ss, cls, python_regex=True).build()


def test_services_und_operationen(ss):
    assert set(ss.services) == {AUSLEIHE, MAHNUNG}
    a, m = ss.services[AUSLEIHE], ss.services[MAHNUNG]
    assert [(o.name, o.message_code, o.mep) for o in a.operations] == [
        ("leiheAnmelden", "BIBLEA", "requestResponseMEP"), ("rueckgabeMelden", "BIBRUE", "requestResponseMEP")]
    assert a.direction == "teilnehmer_an_system" and m.direction == "system_an_teilnehmer"
    assert m.operations[0].mep == "fireAndForgetMEP" and all(o.output_empty for o in a.operations + m.operations)
    assert a.message_files == ["BIBLEA", "BIBRUE"] and m.message_files == ["BIBMAH"]       # über schemaLocation
    assert a.artefakt_version == "1.0.0" and "Medien" in a.documentation


def test_felder_mit_annotation(ss):
    m = ss.messages["BIBLEA"]
    f = {x.path: x for x in m.fields}
    assert f["BIBLEA/Ausweisnummer"].de_id == "BIB-0001" and f["BIBLEA/Ausweisnummer"].name_en == "Library card number"
    assert f["BIBLEA/Ausweisnummer"].patterns == ["[A-Z]{2}[0-9]{6}"] and f["BIBLEA/Ausweisnummer"].format == "an8"
    assert f["BIBLEA/Medium"].kind == "group" and f["BIBLEA/Medium"].max_occurs is None
    assert f["BIBLEA/Medium/Medienart"].codelists == ["CL0001"] and f["BIBLEA/Medium/Medienart"].facets == {"length": "2"}
    assert f["BIBLEA/Leihfrist"].facets == {"minInclusive": "1", "maxInclusive": "90"}
    for x in m.fields[1:]:
        assert (x.status == "R") == (x.min_occurs >= 1), x.path


def test_codelisten_vorhanden(ss, cls):
    assert {k: [c.code for c in v.codes] for k, v in cls.items()} == {"CL0001": ["BU", "ZS", "DV"], "CL0002": ["1", "2", "3"]}
    assert {c for m in ss.messages.values() for f in m.fields for c in f.codelists} <= set(cls)


def test_inventar(ss):
    st = {r["file"]: (r["kind"], r["status"]) for r in ss.inventory}
    assert st["LIESMICH.txt"] == ("txt", "ignoriert") and st["mahnung/BIBMAH.xsd"] == ("message_xsd", "verwendet")
    assert all(s == "verwendet" for k, s in st.values() if k in ("wsdl", "message_xsd"))


def _zip(ziel: Path, dateien: dict[str, Path]) -> Path:
    with zipfile.ZipFile(ziel, "w") as z:
        for name, p in dateien.items():
            z.write(p, name)
    return ziel


def test_anordnungen_als_zip(tmp_path, ss):
    """ZIP je Service und ein Sammel-ZIP mit diesen ZIPs ergeben dieselben Services und Nachrichten wie der Ordner."""
    a = _zip(tmp_path / f"{AUSLEIHE}.zip", {f"{AUSLEIHE}.wsdl": DIENSTE / f"{AUSLEIHE}.wsdl",
                                             "BIBLEA.xsd": DIENSTE / "BIBLEA.xsd", "BIBRUE.xsd": DIENSTE / "BIBRUE.xsd"})
    m = _zip(tmp_path / f"{MAHNUNG}.zip", {f"{MAHNUNG}.wsdl": DIENSTE / "mahnung" / f"{MAHNUNG}.wsdl",
                                            "BIBMAH.xsd": DIENSTE / "mahnung" / "BIBMAH.xsd"})
    for quelle in ([a, m], [_zip(tmp_path / "alle.zip", {a.name: a, m.name: m})]):
        x = load_service_archives(quelle)
        assert {k: v.message_files for k, v in x.services.items()} == {k: v.message_files for k, v in ss.services.items()}
        assert {k: v.sha1 for k, v in x.messages.items()} == {k: v.sha1 for k, v in ss.messages.items()}


@pytest.mark.parametrize("optional", [False, True], ids=["pflicht", "alle_felder"])
@pytest.mark.parametrize("code", ["BIBLEA", "BIBRUE", "BIBMAH"])
def test_erzeugte_instanz_gueltig(ss, cls, shapes, code, optional):
    from pyshacl import validate
    g, _ = build_instance(ss.messages[code], cls, optional=optional)
    ok, _, txt = validate(g, shacl_graph=shapes)
    assert ok, txt[:3000]


@pytest.mark.parametrize("mutation", ["pflicht_fehlt", "muster", "zu_lang", "unbekannt", "codeliste", "aufzaehlung",
                                      "bereich"])
def test_verstoesse_erkannt(ss, cls, shapes, mutation):
    from pyshacl import validate
    code = {"aufzaehlung": "BIBRUE"}.get(mutation, "BIBLEA")
    g, n = build_instance(ss.messages[code], cls, optional=True)
    wurzel, medium = n[code], n[f"{code}/Medium"]
    if mutation == "pflicht_fehlt":
        g.remove((wurzel, IF["Ausweisnummer"], None))
    elif mutation == "muster":
        g.set((wurzel, IF["Ausweisnummer"], Literal("12AB", datatype=XSD.string)))
    elif mutation == "zu_lang":
        g.set((medium, IF["Signatur"], Literal("S" * 30, datatype=XSD.string)))
    elif mutation == "unbekannt":
        g.add((wurzel, IF["unbekannt"], Literal("x")))
    elif mutation == "codeliste":
        g.set((medium, IF["Medienart"], Literal("XX", datatype=XSD.string)))
    elif mutation == "aufzaehlung":
        g.set((wurzel, IF["Zustand"], Literal("9", datatype=XSD.string)))
    elif mutation == "bereich":
        g.set((wurzel, IF["Leihfrist"], Literal(365, datatype=XSD.integer)))
    ok, _, _ = validate(g, shacl_graph=shapes)
    assert not ok


def test_gesamtlauf_mit_glossar(tmp_path):
    """kanonik-kg run mit WSDL-Ordner, Codelisten und Glossar: Begriffe ↔ Felder der Schnittstelle."""
    glossar = tmp_path / "glossar.csv"
    glossar.write_text("Begriff;Englisch;Synonyme;Abkürzungen;Definition\n"
                       "Ausweisnummer;Library card number;Lesernummer;;Kennung des Bibliotheksausweises\n"
                       "Signatur;Shelf mark;;;Standort im Regal\n"
                       "Vormerkung;Reservation;;;Reservierung eines ausgeliehenen Mediums\n", encoding="utf-8")
    env = {**os.environ, "KANONIK_DOMAINS": str(tmp_path / "leer"),
           "PYTHONPATH": os.pathsep.join([str(HIER.parent), str(HIER.parents[1]), os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-m", "kg.cli", "run", "--wsdl", str(DIENSTE), "--codelists", str(CODELISTEN),
                        "--glossar", str(glossar), "--out", str(tmp_path / "out"), "--focus", AUSLEIHE],
                       capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    b = json.loads((tmp_path / "out" / "matching" / "begriffe.json").read_text(encoding="utf-8"))
    felder = {x["begriff"]: x["felder"] for x in b["begriffe"]}
    assert felder["Ausweisnummer"] == ["BIB-0001"] and felder["Signatur"] == ["BIB-0011"]
    assert "Vormerkung" in json.dumps(b["ohne_gegenstueck"], ensure_ascii=False)
    assert (tmp_path / "out" / "shacl").is_dir() and (tmp_path / "out" / "schema" / "inventory.csv").exists()
