# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Parser für die Codelisten (eine JSON-Datei je Codeliste, Zellen mit row/column/leaves).

Aufbau einer Datei:
  Zeile 1: "Codeliste"
  Zeile 2: Nummer <ID> | Name | <Name>
  Zeile 3: Bemerkung | "Verfahrensbereich: <Bereich> ..." [+ Hinweis auf externe Veröffentlichung]
  Zeile 5: Kopf  Code | Qualifikator | Bedeutung | Bemerkung | ÄKZ
  ab 6   : Codes
Codelisten ohne Kopfzeile verweisen auf extern veröffentlichte Werte.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
import zipfile


@dataclass
class Code:
    code: str
    qualifier: str | None
    meaning: str
    remark: str | None
    change_flag: str | None   # ÄKZ


@dataclass
class Codelist:
    id: str
    name: str
    remark: str
    procedure_areas: list[str]          # Verfahrensbereiche (aus der Bemerkung)
    external: bool                       # Werte nur extern veröffentlicht
    codes: list[Code] = field(default_factory=list)
    source_file: str = ""

    @property
    def family(self) -> str:
        """Präfix der Kennung (Buchstaben vor der Nummer, z. B. A, C, CL)."""
        return re.match(r"[A-Z]+", self.id).group()

    def to_dict(self):
        return asdict(self)


def _join(leaves: list[str]) -> str:
    """Zeilenumbrüche aus der PDF-Extraktion zusammenführen (Silbentrennung beachten)."""
    out = ""
    for part in leaves:
        part = part.strip()
        if not part:
            continue
        if out.endswith("-") and part[:1].islower():
            out = out[:-1] + part
        else:
            out = f"{out} {part}" if out else part
    return out


def parse_codelist(cells: list[dict], source: str = "") -> Codelist:
    rows: dict[int, dict[int, list[str]]] = defaultdict(dict)
    for c in cells:
        rows[c["row"]][c["column"]] = c.get("leaves") or []
    num_cell = rows[2].get(1, [])
    cid = num_cell[1].strip() if len(num_cell) > 1 else ""
    name = _join(rows[2].get(3, []))
    remark_lines = rows[3].get(2, [])
    remark = _join(remark_lines)
    areas: list[str] = []
    m = re.search(r"Verfahrensbereich:\s*([A-Za-z ]+?)(?:$|\s{2,}|Die |\|)", " ".join(remark_lines[:1]) + " ")
    if m:
        areas = m.group(1).split()
    external = "zulässigen Werte" in remark and "veröffentlicht" in remark
    cl = Codelist(id=cid, name=name, remark=remark, procedure_areas=areas,
                  external=external, source_file=source)
    header = next((r for r in sorted(rows) if _join(rows[r].get(1, [])) == "Code"), None)
    if header is not None:
        cols = {_join(v): k for k, v in rows[header].items()}
        def g(r, col):
            k = cols.get(col)
            v = _join(rows[r].get(k, [])) if k else ""
            return v or None
        in_header = False
        for r in sorted(x for x in rows if x > header):
            first = _join(rows[r].get(1, []))
            # Seitenumbruch: Kopfblock (Codeliste/Nummer/Bemerkung/./Code) wiederholt sich
            if first == "Codeliste":
                in_header = True
                continue
            if in_header:
                if first == "Code":
                    in_header = False
                continue
            code = g(r, "Code")
            if code is None:
                # über den Seitenumbruch fortgesetzte Bedeutung
                if cl.codes and g(r, "Bedeutung"):
                    cl.codes[-1].meaning = f"{cl.codes[-1].meaning} {g(r, 'Bedeutung')}".strip()
                continue
            cl.codes.append(Code(code=code, qualifier=g(r, "Qualifikator"),
                                 meaning=g(r, "Bedeutung") or "", remark=g(r, "Bemerkung"),
                                 change_flag=g(r, "ÄKZ")))
    return cl


def load_codelists(path: Path) -> dict[str, Codelist]:
    """Verzeichnis oder ZIP mit *_simplified.json-Dateien."""
    path = Path(path)
    items: list[tuple[str, list]] = []
    if path.is_dir():
        for f in sorted(path.rglob("*.json")):
            items.append((f.name, json.loads(f.read_text(encoding="utf-8"))))
    else:
        with zipfile.ZipFile(path) as zf:
            for n in zf.namelist():
                if n.endswith(".json"):
                    items.append((Path(n).name, json.loads(zf.read(n).decode("utf-8"))))
    out: dict[str, Codelist] = {}
    for name, cells in items:
        cl = parse_codelist(cells, name)
        if cl.id:
            out[cl.id] = cl
    return out
