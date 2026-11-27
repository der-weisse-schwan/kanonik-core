# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Aus dem Hauptdokument extrahierte Daten laden (sections.json, blocks.jsonl,
glossary.json, tables.json, margin_terms.json) – oder nur ein Glossar (load_glossar: CSV, YAML, JSON), wenn kein
ausgewertetes Dokument vorliegt (offener Kern: Begriffe ↔ Schnittstelle zuordnen)."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Section:
    id: str
    number: str
    title: str
    level: int
    parent: str | None
    page: int | None
    path: str


@dataclass
class Block:
    id: str
    section_id: str
    section_number: str
    absatz: int | None
    order: int
    kind: str
    text: str
    pages: list[int]
    citation: str | None
    docling_refs: list[str] = field(default_factory=list)


@dataclass
class Concept:
    id: str
    pref_label: str
    alt_labels: list[str]
    abbreviations: list[str]
    definition: str | None
    origins: list[str]
    sources: list[dict]
    categories: list[str] = field(default_factory=list)


@dataclass
class VaCodelist:
    id: str
    name: str
    codes: list[dict]
    sources: list[dict]


@dataclass
class VA:
    doc_id: str
    sections: dict[str, Section]
    blocks: list[Block]
    concepts: list[Concept]
    codelists: list[VaCodelist]
    id_structures: list[dict]
    tables: list[dict]
    margin_terms: list[dict]
    section_by_number: dict[str, Section] = field(default_factory=dict)

    def abbreviation_map(self) -> dict[str, list[str]]:
        """Abkürzung -> Langformen (ohne Klammerzusatz, Klammerzusatz als weitere Form)."""
        out: dict[str, list[str]] = {}
        for c in self.concepts:
            for a in c.abbreviations + [x for x in c.alt_labels if re.fullmatch(r"[A-ZÄÖÜ][A-Za-zÄÖÜäöü\-]{1,9}", x)]:
                forms = [c.pref_label]
                m = re.match(r"^(.*?)\s*\((.*)\)\s*$", c.pref_label)
                if m:
                    forms = [m.group(1), m.group(2)]
                out.setdefault(a, [])
                out[a] += [f for f in forms if f and f not in out[a]]
        return out


def slug(s: str) -> str:   # identisch zu va_pipeline/load_neo4j.slug (gleiche Konzept-IDs)
    s = unicodedata.normalize("NFKD", s.replace("ß", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:80]


def merge_expert(va: "VA", path: Path | None) -> dict:
    """Begriffe aus dem Fachwissen (expert_knowledge.json) in die Begriffsliste übernehmen.

    Wie in va_pipeline/load_neo4j.py: nur exakte Treffer (Benennung, Abkürzung, Synonym, ohne Groß-/Kleinschreibung)
    erweitern einen VA-Begriff; sonst entsteht ein eigener Begriff mit der ID <doc>:concept:<slug>. Herkunft 'fachexperte'.
    """
    stats = {"merged": 0, "added": 0}
    if not path or not Path(path).exists():
        return stats
    ek = json.loads(Path(path).read_text(encoding="utf-8"))
    src = {"kind": "fachexperte", **{k: v for k, v in ek.get("source", {}).items() if k in ("name", "date", "note")}}
    idx = {}
    for c in va.concepts:
        for lab in [c.pref_label, *c.alt_labels, *c.abbreviations]:
            if lab:
                idx.setdefault(lab.lower(), c)
    for e in ek.get("concepts", []):
        labels = [e["label"], *e.get("abbreviations", []), *e.get("altLabels", [])]
        hit = next((idx[x.lower()] for x in labels if x and x.lower() in idx), None)
        if hit is None:
            hit = Concept(f"{va.doc_id}:concept:{slug(e['label'])}", e["label"], [], [], e.get("definition"), [], [])
            va.concepts.append(hit)
            stats["added"] += 1
        else:
            stats["merged"] += 1
        hit.abbreviations += [a for a in e.get("abbreviations", []) if a not in hit.abbreviations]
        hit.alt_labels += [a for a in e.get("altLabels", []) + ([e["label"]] if e["label"] != hit.pref_label else [])
                           if a not in hit.alt_labels and a != hit.pref_label]
        hit.categories += [c for c in e.get("categories", []) if c not in hit.categories]
        if "fachexperte" not in hit.origins:
            hit.origins.append("fachexperte")
        hit.sources.append(src)
        for x in labels:
            idx.setdefault(x.lower(), hit)
    return stats


def load_va(folder: Path, expert_knowledge: Path | None = None) -> VA:
    folder = Path(folder)
    report = json.loads((folder / "report.json").read_text(encoding="utf-8")) if (folder / "report.json").exists() else {}
    sections = {}
    for s in json.loads((folder / "sections.json").read_text(encoding="utf-8")):
        sections[s["id"]] = Section(s["id"], s["number"], s["title"], s["level"], s["parent"],
                                    s.get("page"), s.get("path") or "")
    blocks = []
    with open(folder / "blocks.jsonl", encoding="utf-8") as fh:
        for line in fh:
            b = json.loads(line)
            blocks.append(Block(b["id"], b["section_id"], b["section_number"], b.get("absatz"),
                                b.get("order", 0), b["kind"], b.get("text") or "", b.get("pages") or [],
                                b.get("citation"), b.get("docling_refs") or []))
    g = json.loads((folder / "glossary.json").read_text(encoding="utf-8"))
    concepts = [Concept(c["id"], c["prefLabel"], c.get("altLabels") or [], c.get("abbreviations") or [],
                        c.get("definition"), c.get("origins") or [], c.get("sources") or [],
                        list(c.get("categories") or []))
                for c in g.get("concepts", [])]
    cls = [VaCodelist(c["id"], c["name"], c.get("codes") or [], c.get("sources") or [])
           for c in g.get("codelists", [])]
    tables = json.loads((folder / "tables.json").read_text(encoding="utf-8")) if (folder / "tables.json").exists() else []
    margin = json.loads((folder / "margin_terms.json").read_text(encoding="utf-8")) if (folder / "margin_terms.json").exists() else []
    va = VA(report.get("doc_id", "va"), sections, blocks, concepts, cls, g.get("id_structures", []),
            tables, margin)
    va.section_by_number = {s.number: s for s in sections.values()}
    va.expert_stats = merge_expert(va, expert_knowledge)
    return va


GLOSSAR_SPALTEN = {"begriff": ("begriff", "term", "preflabel", "benennung", "name"),
                   "englisch": ("englisch", "english", "en", "preflabelen"),
                   "synonyme": ("synonyme", "synonym", "synonyms", "altlabels", "alternativ"),
                   "abkuerzungen": ("abkürzungen", "abkuerzungen", "abkürzung", "abbreviations", "abbreviation"),
                   "definition": ("definition", "beschreibung", "description")}


def _liste(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[|;,]", str(v or "")) if x.strip()]


def load_glossar(path: Path, doc_id: str = "glossar") -> VA:
    """Glossar ohne Dokument: CSV (Trennzeichen ; oder ,), YAML oder JSON mit je Begriff Benennung, englischer
    Benennung, Synonymen, Abkürzungen und Definition (Spaltennamen deutsch oder englisch, siehe GLOSSAR_SPALTEN; Listen
    in einer Zelle mit | , oder ; getrennt). Ergebnis: VA ohne Kapitel und Absätze – der Abgleich mit der Schnittstelle
    nutzt dann nur die Begriffe."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() in (".yaml", ".yml", ".json"):
        import yaml
        d = yaml.safe_load(text) or []
        zeilen = d.get("begriffe") or d.get("concepts") or [] if isinstance(d, dict) else d
    else:
        import csv
        dialekt = csv.Sniffer().sniff(text.splitlines()[0], delimiters=";,\t") if text.strip() else csv.excel
        zeilen = list(csv.DictReader(text.splitlines(), dialect=dialekt))
    def feld(z: dict, name: str):
        for k, v in z.items():
            if str(k or "").strip().lower() in GLOSSAR_SPALTEN[name]:
                return v
        return None
    concepts, gesehen = [], set()
    for z in zeilen:
        pref = str(feld(z, "begriff") or "").strip()
        if not pref or pref.lower() in gesehen:
            continue
        gesehen.add(pref.lower())
        en = _liste(feld(z, "englisch"))
        alt = [x for x in _liste(feld(z, "synonyme")) + en if x != pref]
        concepts.append(Concept(f"{doc_id}:concept:{slug(pref)}", pref, list(dict.fromkeys(alt)), _liste(feld(z, "abkuerzungen")),
                                (str(feld(z, "definition") or "").strip() or None), ["glossar"],
                                [{"kind": "glossar", "datei": path.name}]))
    va = VA(doc_id, {}, [], concepts, [], [], [], [])
    va.expert_stats = {"merged": 0, "added": 0}
    return va
