# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Verdichtung der Feldvorkommen zu Datenelementen (Kennung des Datenelements) und Typen."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .text import display
from .wsdl_xsd import FieldOcc, SchemaSet


@dataclass
class DataElement:
    de_id: str
    name_de: str
    name_en: str
    kind: str
    xml_names: set[str] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    names_de: set[str] = field(default_factory=set)       # alle beobachteten Varianten
    messages: set[str] = field(default_factory=set)
    codelists: set[str] = field(default_factory=set)
    status: Counter = field(default_factory=Counter)
    occurrences: int = 0
    formats: set[str] = field(default_factory=set)
    # Feldgruppen, in denen das Element vorkommt: (deutsche, englische Benennung der Gruppe) -> Anzahl. Für allgemeine
    # Namen („Code“) der Kontext: „Code (Kontrollergebnis)“ (concepts._split_general)
    groups: Counter = field(default_factory=Counter)

    @property
    def label(self) -> str:
        return display(self.name_de)

    @property
    def conflict(self) -> bool:
        """Gleiche Kennung mit unterschiedlicher Bedeutung (Name oder Element/Gruppe)."""
        return len({n.casefold() for n in self.names_de}) > 1 or len(self.kinds) > 1

    kinds: set[str] = field(default_factory=set)

    def to_row(self) -> dict:
        return {
            "de_id": self.de_id, "name_de": self.name_de, "label_de": self.label,
            "name_en": self.name_en, "kind": self.kind,
            "xml_names": sorted(self.xml_names), "types": sorted(self.types),
            "names_de_variants": sorted(self.names_de), "messages": sorted(self.messages),
            "codelists": sorted(self.codelists), "status": dict(self.status),
            "occurrences": self.occurrences, "formats": sorted(self.formats),
            "conflict": self.conflict,
        }


def build_data_elements(ss: SchemaSet) -> dict[str, DataElement]:
    out: dict[str, DataElement] = {}
    for m in ss.messages.values():
        by_path = {f.path: f for f in m.fields}
        for f in m.fields:
            if f.depth == 0 or not f.de_id:
                continue  # Nachrichtenwurzel (id 50000) ist keine fachliche Angabe
            de = out.get(f.de_id)
            if de is None:
                de = out[f.de_id] = DataElement(f.de_id, f.name_de or "", f.name_en or "", f.kind)
            de.xml_names.add(f.xml_name)
            de.kinds.add(f.kind)
            if f.de_type:
                de.types.add(f.de_type)
            if f.name_de:
                de.names_de.add(f.name_de)
            de.messages.add(m.code)
            de.codelists.update(f.codelists)
            if f.status:
                de.status[f.status] += 1
            if f.format:
                de.formats.add(f.format)
            de.occurrences += 1
            parent = by_path.get(f.parent_path)
            if parent is not None and parent.depth > 0:
                de.groups[(display(parent.name_de or parent.xml_name), parent.name_en or "")] += 1
    return out


def children_index(ss: SchemaSet) -> dict[str, list[FieldOcc]]:
    idx: dict[str, list[FieldOcc]] = defaultdict(list)
    for m in ss.messages.values():
        for f in m.fields:
            if f.parent_path:
                idx[f.parent_path].append(f)
    return idx
