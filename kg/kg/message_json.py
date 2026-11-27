# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Nachrichtenstrukturen (fachliche Beschreibung, *.json) laden und mit den XSDs abgleichen.

Die JSON-Dateien kennen Feldnummern, Status und max. Wiederholungen, aber keine
Kennung des Datenelements. Die Zuordnung erfolgt strukturell: Geschwisterlisten beider Bäume werden
pro Ebene über die (normalisierten) deutschen Namen ausgerichtet.
"""
from __future__ import annotations

import difflib
import json
import zipfile
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .text import fold
from .wsdl_xsd import FieldOcc, Message


@dataclass
class JsonField:
    message: str
    feld_nr: int
    name: str
    status: str | None
    max_wdh: int | None
    is_group: bool
    path: str                       # Namenspfad, z. B. "Annahme…/AUSLEIHVORGANG/NUMMER"
    parent_nr: int | None
    children: list["JsonField"] = field(default_factory=list, repr=False)

    def flat(self):
        yield self
        for c in self.children:
            yield from c.flat()


@dataclass
class MessageDoc:
    code: str                       # technischerNachrichtenTyp, z. B. HOLDPL
    title: str                      # nachrichtenTyp
    short: str | None               # nachrichtenKuerzel, z. B. E_ACC_DEC
    context: str | None
    message_version: str | None
    document_version: str | None
    issued: str | None
    generated: str | None
    root: JsonField


def _build(node: dict, name: str, message: str, parent: JsonField | None) -> JsonField:
    jf = JsonField(
        message=message, feld_nr=node.get("feldNr"), name=name, status=node.get("status"),
        max_wdh=node.get("maxWdh"), is_group=node.get("typ") == "Gruppe" or bool(node.get("felder")),
        path=f"{parent.path}/{name}" if parent else name, parent_nr=parent.feld_nr if parent else None,
    )
    for ch in node.get("felder") or []:
        jf.children.append(_build(ch, ch["name"], message, jf))
    return jf


def parse_message_json(d: dict) -> MessageDoc:
    struct = d["nachrichtenStruktur"]
    (rname, rnode), = struct.items()
    code = d["technischerNachrichtenTyp"]
    return MessageDoc(
        code=code, title=d.get("nachrichtenTyp") or rname, short=d.get("nachrichtenKuerzel"),
        context=d.get("dokumentKontext"), message_version=d.get("nachrichtenVersion"),
        document_version=d.get("dokumentenVersion"), issued=d.get("herausgabeDatum"),
        generated=d.get("generierungsDatum"), root=_build(rnode, rname, code, None),
    )


def load_message_jsons(path: Path) -> dict[str, MessageDoc]:
    path = Path(path)
    docs: dict[str, MessageDoc] = {}
    if path.is_dir():
        it = ((f.name, f.read_text(encoding="utf-8")) for f in sorted(path.rglob("*.json")))
    else:
        zf = zipfile.ZipFile(path)
        it = ((n, zf.read(n).decode("utf-8")) for n in zf.namelist() if n.endswith(".json"))
    for _, txt in it:
        md = parse_message_json(json.loads(txt))
        docs[md.code] = md
    return docs


# ------------------------------------------------------------------- Abgleich

@dataclass
class FieldLink:
    message: str
    feld_nr: int | None
    json_name: str | None
    occ_path: str | None
    de_id: str | None
    xsd_name_de: str | None
    match: str                      # exact | renamed | json_only | xsd_only
    issues: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def _cmp(jf: JsonField, oc: FieldOcc, issues: list[str]):
    if (jf.status or None) != (oc.status or None) and jf.feld_nr != 1:
        issues.append(f"status json={jf.status} xsd={oc.status}")
    mx = oc.max_occurs if oc.max_occurs is not None else 9_999_999
    if jf.max_wdh is not None and jf.feld_nr != 1 and jf.max_wdh != mx:
        issues.append(f"maxWdh json={jf.max_wdh} xsd={oc.max_occurs or 'unbounded'}")
    if jf.is_group != (oc.kind == "group"):
        issues.append("gruppe/feld uneinheitlich")


def align(doc: MessageDoc, msg: Message) -> list[FieldLink]:
    children: dict[str, list[FieldOcc]] = {}
    for f in msg.fields:
        if f.parent_path:
            children.setdefault(f.parent_path, []).append(f)
    links: list[FieldLink] = []

    def rec(jf: JsonField, oc: FieldOcc, root=False):
        issues: list[str] = []
        _cmp(jf, oc, issues)
        same = root or fold(jf.name) == fold(oc.name_de or "")
        links.append(FieldLink(doc.code, jf.feld_nr, jf.name, oc.path, oc.de_id, oc.name_de,
                               "exact" if same else "renamed", issues))
        jc, xc = jf.children, children.get(oc.path, [])
        a = [fold(x.name) for x in jc]
        b = [fold(x.name_de or "") for x in xc]
        sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                for k in range(i2 - i1):
                    rec(jc[i1 + k], xc[j1 + k])
            else:
                for j in jc[i1:i2]:
                    for x in j.flat():
                        links.append(FieldLink(doc.code, x.feld_nr, x.name, None, None, None, "json_only"))
                for o in xc[j1:j2]:
                    for x in [f for f in msg.fields if f.path == o.path or f.path.startswith(o.path + "/")]:
                        links.append(FieldLink(doc.code, None, None, x.path, x.de_id, x.name_de, "xsd_only"))

    rec(doc.root, msg.root, root=True)
    return links
