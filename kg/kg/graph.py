# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Graphmodell aufbauen und als CSV + Cypher (LOAD CSV) exportieren bzw. direkt nach Neo4j laden.

Knoten (Label: Schlüssel id)
  Service, Operation, Message, Field, DataElement, DataType, Codelist, Code, Term,
  Section, TextBlock, Concept, DocumentCodelist, IdentifierStructure
Beziehungen
  (Service)-[:HAS_OPERATION]->(Operation)-[:RECEIVES]->(Message)
  (Message)-[:HAS_FIELD {root: true}]->(Field)-[:HAS_FIELD {order}]->(Field) ; (Field)-[:IN_MESSAGE]->(Message)
  (Field)-[:INSTANCE_OF]->(DataElement) ; (Field)-[:OF_TYPE]->(DataType)
  (Field)-[:USES_CODELIST]->(Codelist)-[:HAS_CODE]->(Code) ; (Code)-[:DENOTES]->(Message)
  (DataElement|Message|Codelist|Code|Service)-[:HAS_LABEL]->(Term)
  (Term)-[:MATCHES {method, relation, score, status}]->(Concept|Section|IdentifierStructure)
  (Term)-[:MENTIONED_IN {method, score, count, status}]->(TextBlock|Section)
  nur va_mode shared (concepts.py) statt Term: (DataElement|Message|Service|Codelist|Code)-[:MEANS]->(Concept),
  (Concept)-[:EXACT_MATCH|BROADER|RELATED {status}]->(Concept), (Concept)-[:MENTIONED_IN|MATCHES]->(TextBlock|Section)
  (Codelist)-[:CORRESPONDS_TO]->(DocumentCodelist) ; (Code)-[:LITERAL_IN]->(TextBlock)
  (Message)-[:DESCRIBED_IN {method, rank, score}]->(Section)
  (Section)-[:CONTAINS]->(Section)-[:CONTAINS {order}]->(TextBlock)
  optional: (TextBlock)-[:DERIVED_FROM]->(:DocumentPart {ref}) aus dem Docling-Import
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

LIST_SEP = "¦"   # nicht "|": kommt in Regex-Mustern vor

# va_mode = "shared": die VA-Knoten sind dieselben Knoten wie aus va_pipeline/load_neo4j.py.
# Label der Schnittstelle -> (Schlüssel-Label mit Eindeutigkeit auf id, zusätzlich gesetzte Labels).
# Die IDs sind identisch, weil beide Projekte dieselben Dateien (sections.json, blocks.jsonl,
# glossary.json) lesen. Vorhandene Eigenschaften werden nicht überschrieben (coalesce).
# Schlüssel sind die Gruppen des GraphBuilder (Dateiname nodes_<Gruppe>.csv); im eigenen Graphen (own) ist die Gruppe
# zugleich das Label. InterfaceConcept ist nur eine Gruppe: Begriffe der Begriffsschicht (concepts.py) sind in Neo4j
# :Knowledge:Concept mit quelle = schnittstelle (bzw. Ergänzungen an Begriffen aus dem Dokument).
SHARED_VA = {
    "Section": ("DocumentPart", ("Section",)),
    "TextBlock": ("DocumentPart", ("TextBlock",)),
    "Concept": ("Knowledge", ("Concept",)),
    "DocumentCodelist": ("Knowledge", ("DocumentCodelist",)),
    "IdentifierStructure": ("Knowledge", ("IdentifierStructure",)),
    "InterfaceConcept": ("Knowledge", ("Concept",)),
}
# Bei diesen Gruppen werden Listen vereinigt (statt nur gesetzt, wenn sie fehlen): Benennungen aus der Schnittstelle
# ergänzen die Benennungen aus dem Dokument.
SHARED_UNION = {"InterfaceConcept"}
SHARED_CONSTRAINT = {"DocumentPart": "documentpart_id", "Knowledge": "knowledge_id"}   # wie va_pipeline


@dataclass
class NodeSet:
    label: str
    rows: list[dict] = field(default_factory=list)
    types: dict[str, str] = field(default_factory=dict)   # prop -> int|float|bool|list|str


@dataclass
class RelSet:
    rel: str
    src_label: str
    dst_label: str
    rows: list[dict] = field(default_factory=list)        # src, dst, + props
    key: tuple[str, ...] = ()                              # zusätzliche MERGE-Schlüssel
    types: dict[str, str] = field(default_factory=dict)
    keep_curated: bool = False                             # status einer kuratierten Kante (x.curated) nicht überschreiben

    @property
    def name(self) -> str:
        return f"{self.src_label}_{self.rel}_{self.dst_label}"


class GraphBuilder:
    def __init__(self, va_mode: str = "own"):
        if va_mode not in ("own", "shared"):
            raise ValueError("va_mode muss 'own' oder 'shared' sein")
        self.va_mode = va_mode
        self.nodes: dict[str, NodeSet] = {}
        self.rels: dict[str, RelSet] = {}
        self._seen: dict[str, set] = defaultdict(set)
        self.post: list[str] = []          # Cypher nach dem Laden aller Beziehungen (z. B. überholte Kanten entfernen)

    # ------------------------------------------------------- Label-Abbildung
    def _shared(self, label: str):
        return SHARED_VA.get(label) if self.va_mode == "shared" else None

    def key_label(self, label: str) -> str:
        """Label, über das ein Knoten per id gefunden wird."""
        sh = self._shared(label)
        return sh[0] if sh else label

    def _constraints(self) -> list[str]:
        out, done = [], set()
        for ns in self.nodes.values():
            kl = self.key_label(ns.label)
            if kl in done:
                continue
            done.add(kl)
            name = SHARED_CONSTRAINT.get(kl) if self._shared(ns.label) else f"{kl.lower()}_id"
            out.append(f"CREATE CONSTRAINT {name} IF NOT EXISTS FOR (n:{kl}) REQUIRE n.id IS UNIQUE")
        return out

    def _node_merge(self, label: str, props: list[str], value, types: dict | None = None) -> str:
        """MERGE-Klausel für einen Knoten; value(p) liefert den Ausdruck für Eigenschaft p."""
        sh = self._shared(label)
        if not sh:
            sets = ", ".join(f"n.{p} = {value(p)}" for p in props)
            return f"MERGE (n:{label} {{id: {value('id')}}})" + (f"\nSET {sets}" if sets else "")
        types = types or {}

        def one(p):
            if label in SHARED_UNION and types.get(p) == "list":
                return (f"n.{p} = coalesce(n.{p}, []) + [x IN coalesce({value(p)}, []) "
                        f"WHERE NOT x IN coalesce(n.{p}, [])]")
            return f"n.{p} = coalesce(n.{p}, {value(p)})"
        sets = ", ".join(one(p) for p in props)
        return (f"MERGE (n:{sh[0]} {{id: {value('id')}}})\nSET n:{':'.join(sh[1])}"
                + (f", {sets}" if sets else ""))

    def node(self, label: str, row: dict, types: dict | None = None):
        # Neo4j Browser wählt die Beschriftung nach captionPrioOrder:
        # ^name$, ^title$, ^label$, …name$, …description$, sonst irgendeine Eigenschaft.
        # Jeder Knoten bekommt deshalb ein sprechendes "name" (siehe check_captions).
        if not str(row.get("name") or "").strip():
            raise ValueError(f"{label} {row.get('id')}: Eigenschaft 'name' fehlt (Beschriftung im Neo4j Browser)")
        ns = self.nodes.setdefault(label, NodeSet(label))
        if types:
            ns.types.update(types)
        if row["id"] in self._seen[label]:
            return
        self._seen[label].add(row["id"])
        ns.rows.append(row)

    def rel(self, rel: str, src_label: str, src: str, dst_label: str, dst: str,
            props: dict | None = None, key: tuple[str, ...] = (), types: dict | None = None, keep_curated: bool = False):
        k = f"{src_label}_{rel}_{dst_label}"
        rs = self.rels.setdefault(k, RelSet(rel, src_label, dst_label, key=key, keep_curated=keep_curated))
        if types:
            rs.types.update(types)
        rs.rows.append({"src": src, "dst": dst, **(props or {})})

    # ------------------------------------------------------------------ CSV
    def write_csv(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        for ns in self.nodes.values():
            _write(folder / f"nodes_{ns.label}.csv", ns.rows)
        for rs in self.rels.values():
            _write(folder / f"rels_{rs.name}.csv", rs.rows)

    # --------------------------------------------------------------- Cypher
    def cypher_load_csv(self, base_url: str = "file:///kg") -> str:
        out = ["// Erzeugt von kg – Dateien nach <NEO4J_HOME>/import/kg kopieren",
               "// Ausführen z. B. mit: cypher-shell -f load.cypher",
               f"// VA-Knoten: {'gemeinsam mit va_pipeline (DocumentPart/Knowledge)' if self.va_mode == 'shared' else 'eigene Dokumentknoten (Section, TextBlock …)'}",
               ""]
        out += [c + ";" for c in self._constraints()]
        out.append("")
        for ns in self.nodes.values():
            props = [p for p in _columns(ns.rows) if p != "id"]
            merge = self._node_merge(ns.label, props, lambda p, ns=ns: "r.id" if p == "id" else _conv("r." + p, ns.types.get(p)),
                                     ns.types)
            out.append(f"LOAD CSV WITH HEADERS FROM '{base_url}/nodes_{ns.label}.csv' AS r\n{merge};")
        out.append("")
        for rs in self.rels.values():
            props = [p for p in _columns(rs.rows) if p not in ("src", "dst")]
            keyp = ", ".join(f"{p}: {_conv('r.' + p, rs.types.get(p))}" for p in rs.key)
            rest = [p for p in props if p not in rs.key]
            sets = ", ".join((f"x.{p} = CASE WHEN x.curated THEN x.{p} ELSE {_conv('r.' + p, rs.types.get(p))} END"
                              if rs.keep_curated and p == "status" else f"x.{p} = {_conv('r.' + p, rs.types.get(p))}")
                             for p in rest)
            out.append(
                f"LOAD CSV WITH HEADERS FROM '{base_url}/rels_{rs.name}.csv' AS r\n"
                f"MATCH (a:{self.key_label(rs.src_label)} {{id: r.src}}) MATCH (b:{self.key_label(rs.dst_label)} {{id: r.dst}})\n"
                f"MERGE (a)-[x:{rs.rel}" + (f" {{{keyp}}}" if keyp else "") + "]->(b)"
                + (f"\nSET {sets}" if sets else "") + ";")
        if self.post:
            out += ["", "// Nachlauf"] + [q + ";" for q in self.post]
        if self.va_mode == "own":
            out += ["", "// Optional: VA-Absätze mit den Knoten aus dem Docling-Import verbinden",
                    "// MATCH (b:TextBlock) UNWIND b.docling_refs AS ref",
                    "// MATCH (e:DocumentPart {ref: ref}) WHERE e.id STARTS WITH $docId",
                    "// MERGE (b)-[:DERIVED_FROM]->(e);", ""]
        return "\n".join(out)

    # ----------------------------------------------------------- Direktladen
    def load(self, uri: str, user: str, password: str, database: str | None = None, batch: int = 2000):
        GraphDatabase = neo4j_treiber()
        drv = GraphDatabase.driver(uri, auth=(user, password))
        with drv.session(database=database) as s:
            for c in self._constraints():
                s.run(c)
            for ns in self.nodes.values():
                if self._shared(ns.label):
                    props = [p for p in _columns(ns.rows) if p != "id"]
                    q = "UNWIND $rows AS r " + self._node_merge(ns.label, props, lambda p: f"r.{p}", ns.types)
                else:
                    q = f"UNWIND $rows AS r MERGE (n:{ns.label} {{id: r.id}}) SET n += r"
                for i in range(0, len(ns.rows), batch):
                    s.run(q, rows=[_clean(x) for x in ns.rows[i:i + batch]])
            for rs in self.rels.values():
                keyp = ", ".join(f"{p}: r.props.{p}" for p in rs.key)
                q = (f"UNWIND $rows AS r MATCH (a:{self.key_label(rs.src_label)} {{id: r.src}}) "
                     f"MATCH (b:{self.key_label(rs.dst_label)} {{id: r.dst}}) "
                     f"MERGE (a)-[x:{rs.rel}" + (f" {{{keyp}}}" if keyp else "") + "]->(b) "
                     + ("WITH x, r, x.status AS old, x.curated AS cur SET x += r.props "
                        "SET x.status = CASE WHEN cur THEN old ELSE x.status END" if rs.keep_curated else "SET x += r.props"))
                for i in range(0, len(rs.rows), batch):
                    rows = [{"src": x["src"], "dst": x["dst"],
                             "props": _clean({k: v for k, v in x.items() if k not in ("src", "dst")})}
                            for x in rs.rows[i:i + batch]]
                    s.run(q, rows=rows)
            for q in self.post:
                s.run(q)
        drv.close()


CAPTION_PRIO = [r"^name$", r"^title$", r"^label$", r"name$", r"description$", r"^.+"]


def caption_property(props: list[str]) -> str | None:
    """Eigenschaft, die der Neo4j Browser als Beschriftung verwendet (GraphStyle.ts, captionPrioOrder)."""
    import re
    for rx in CAPTION_PRIO:
        for p in props:
            if re.search(rx, p, re.I):
                return p
    return None


def _columns(rows: list[dict]) -> list[str]:
    cols: dict[str, None] = {}
    for r in rows:
        for k in r:
            cols.setdefault(k, None)
    return list(cols)


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple, set)):
        return LIST_SEP.join(str(x) for x in v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v


def _write(path: Path, rows: list[dict]):
    cols = _columns(rows)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: _cell(r.get(k)) for k in cols})


def _conv(expr: str, t: str | None) -> str:
    """LOAD CSV liefert leere Felder als null."""
    if t == "int":
        return f"toInteger({expr})"
    if t == "float":
        return f"toFloat({expr})"
    if t == "bool":
        return f"({expr} = 'true')"
    if t == "list":
        return f"CASE WHEN {expr} IS NULL THEN [] ELSE split({expr}, '{LIST_SEP}') END"
    return expr


def _clean(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        if isinstance(v, set):
            v = sorted(v)
        if isinstance(v, dict):
            v = json.dumps(v, ensure_ascii=False)
        out[k] = v
    return out


NEO4J_HINWEIS = 'Laden nach Neo4j braucht den Treiber (optional): pip install "kanonik-core[neo4j]"'


def neo4j_treiber():
    """GraphDatabase aus dem Neo4j-Treiber; der Treiber ist eine optionale Abhängigkeit (Extra neo4j)."""
    try:
        from neo4j import GraphDatabase
    except ImportError as e:
        raise RuntimeError(NEO4J_HINWEIS) from e
    return GraphDatabase
