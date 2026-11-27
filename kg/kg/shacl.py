# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""SHACL-Regeln aus den XSD-Nachrichtenstrukturen erzeugen.

Abbildungskonvention XML -> RDF (für die Validierung von Instanzdaten):
  * jedes XML-Element mit Kindern wird eine Ressource vom Typ  if:<Typ der Annotation>
    (Nachrichtenwurzel: if:<Nachrichtencode>, z. B. if:ORDREQ)
  * jedes Kindelement wird über die Eigenschaft  if:<xmlName>  angehängt
  * Blätter werden Literale (xsd:string, xsd:integer, xsd:decimal, xsd:date, xsd:dateTime)

Erzeugt werden
  * eine NodeShape je Gruppentyp (Typ der Annotation; bei abweichender Struktur je Variante),
  * je Kind eine PropertyShape mit Kardinalität, Datentyp, Länge, Muster, Werteliste
    (XSD-Enumeration, sonst Codeliste mit veröffentlichten Werten), Wertebereich,
  * die gemeinsame Basisregel ie:alpha als eigene Shape (sh:node),
  * Annotationen (Präfix anno, Namensraum namen.ANNOTATION): id, status, format, pcre, list, Lücke bei "D".
"""
from __future__ import annotations

import hashlib
from collections import Counter

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, RDFS, SH, XSD

from .codelists import Codelist
from .model import children_index
from .wsdl_xsd import FieldOcc, SchemaSet

from . import namen  # noqa: E402
IF = Namespace(namen.SCHNITTSTELLE)               # Präfix „if“ in den Shapes
SHP = Namespace(namen.SCHNITTSTELLE + "shape:")
ANNO = Namespace(namen.ANNOTATION)
CLNS = Namespace(namen.WURZEL + "codelist:")

ALPHA_PATTERN = r"^[^\p{Cc}\p{Z}]([^\p{Cc}]*[^\p{Cc}\p{Z}])?$"

# Für Python-basierte Validatoren (pyshacl nutzt das re-Modul ohne Unicode-Eigenschaften)
_Z = r" \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
_CC = r"\x00-\x1f\x7f-\x9f"


def python_regex(p: str) -> str:
    """Übersetzt die in den XSDs vorkommenden Unicode-Klassen in re-kompatible Klassen."""
    p = p.replace(r"[^\p{Cc}\p{Z}]", f"[^{_CC}{_Z}]").replace(r"[^\p{Cc}]", f"[^{_CC}]")
    p = p.replace(r"\P{Z}", f"[^{_Z}]").replace(r"\p{Z}", f"[{_Z}]").replace(r"\p{Cc}", f"[{_CC}]")
    return p

DATATYPES = {"xs:integer": XSD.integer, "xs:decimal": XSD.decimal, "xs:date": XSD.date,
             "xs:dateTime": XSD.dateTime, "xs:string": XSD.string, "ie:alpha": XSD.string}


def _num(v: str, base: str | None):
    if base == "xs:integer":
        return Literal(int(v), datatype=XSD.integer)
    if base == "xs:decimal":
        return Literal(v, datatype=XSD.decimal)
    return Literal(v)


def _typed(v: str, base: str | None) -> Literal:
    """Werte in sh:in mit demselben Datentyp wie sh:datatype (sonst ist "0" ≠ "0"^^xsd:string)."""
    if base == "xs:integer":
        return Literal(int(v), datatype=XSD.integer)
    if base == "xs:decimal":
        return Literal(v, datatype=XSD.decimal)
    return Literal(v, datatype=XSD.string)


def _signature(occ: FieldOcc, kids: list[FieldOcc]) -> str:
    sig = "|".join(f"{k.xml_name}:{k.de_type}:{k.min_occurs}:{k.max_occurs}:{','.join(k.patterns)}:"
                   f"{','.join(k.enumeration)}:{sorted(k.facets.items())}:{','.join(k.codelists)}:{k.status}:"
                   f"{k.base}" for k in kids)
    return hashlib.sha1(sig.encode()).hexdigest()[:8]


class ShaclBuilder:
    def __init__(self, ss: SchemaSet, codelists: dict[str, Codelist], python_regex: bool = False):
        self.ss, self.cl = ss, codelists
        self.rx = python_regex
        self.kids = children_index(ss)
        self.g = Graph()
        for p, ns in (("sh", SH), ("xsd", XSD), ("if", IF), ("shape", SHP), ("anno", ANNO),
                      ("cl", CLNS), ("rdfs", RDFS)):
            self.g.bind(p, ns)
        self.shape_for_type: dict[tuple[str, str], URIRef] = {}
        self.stats = Counter()
        self.findings: list[dict] = []
        self.rule_rows: list[dict] = []
        self._alpha()

    # gemeinsame Basisregel
    def _alpha(self):
        a = SHP["alpha"]
        self.g.add((a, RDF.type, SH.NodeShape))
        self.g.add((a, SH.pattern, Literal(self._rx(ALPHA_PATTERN))))
        self.g.add((a, RDFS.comment, Literal("XSD-Basistyp ie:alpha: keine Steuerzeichen, "
                                             "kein führendes/abschließendes Leerzeichen", lang="de")))

    def _rx(self, p: str) -> str:
        return python_regex(p) if self.rx else p

    def _class(self, occ: FieldOcc) -> URIRef:
        return IF[occ.de_type or occ.xml_name]

    def node_shape(self, occ: FieldOcc) -> URIRef:
        kids = self.kids.get(occ.path, [])
        key = (occ.de_type or occ.path, _signature(occ, kids))
        if key in self.shape_for_type:
            return self.shape_for_type[key]
        variants = sum(1 for k in self.shape_for_type if k[0] == key[0])
        name = (occ.de_type or occ.xml_name) + (f"__v{variants + 1}" if variants else "")
        if variants:
            self.findings.append({"kind": "type_structure_variant", "de_type": occ.de_type,
                                  "path": occ.path, "variant": variants + 1})
        s = SHP[name]
        self.shape_for_type[key] = s
        g = self.g
        g.add((s, RDF.type, SH.NodeShape))
        if occ.depth == 0:
            # nur die Nachrichtenwurzel ist Ziel; Gruppen werden über sh:node der jeweiligen
            # Variante geprüft (gleicher Typ kann je Nachricht andere Codelisten haben)
            g.add((s, SH.targetClass, self._class(occ)))
        g.add((s, RDFS.label, Literal(occ.name_de or occ.xml_name, lang="de")))
        if occ.name_en:
            g.add((s, RDFS.label, Literal(occ.name_en, lang="en")))
        if occ.de_id:
            g.add((s, ANNO.id, Literal(occ.de_id)))
        g.add((s, SH.closed, Literal(True)))
        ign = BNode(); Collection(g, ign, [RDF.type]); g.add((s, SH.ignoredProperties, ign))
        self.stats["node_shapes"] += 1
        for k in kids:
            g.add((s, SH.property, self.property_shape(s, k)))
        return s

    def property_shape(self, parent: URIRef, k: FieldOcc) -> URIRef:
        g = self.g
        p = URIRef(f"{parent}-{k.xml_name}")
        g.add((p, RDF.type, SH.PropertyShape))
        g.add((p, SH.path, IF[k.xml_name]))
        g.add((p, SH.name, Literal(k.name_de or k.xml_name, lang="de")))
        if k.name_en:
            g.add((p, SH.name, Literal(k.name_en, lang="en")))
        g.add((p, SH.order, Literal(k.order)))
        for tag, val in (("id", k.de_id), ("status", k.status), ("format", k.format),
                         ("pcre", k.pcre), ("type", k.de_type)):
            if val:
                g.add((p, ANNO[tag], Literal(val)))
        for c in k.codelists:
            g.add((p, ANNO.list, CLNS[c]))

        def rule(kind, value, sev="Violation"):
            self.stats[f"rule:{kind}"] += 1
            self.rule_rows.append({"shape": str(p), "path": k.path, "message": k.message,
                                   "de_id": k.de_id, "rule": kind, "value": value, "severity": sev})

        if k.min_occurs and k.min_occurs > 0:
            g.add((p, SH.minCount, Literal(k.min_occurs))); rule("minCount", k.min_occurs)
        if k.max_occurs is not None:
            g.add((p, SH.maxCount, Literal(k.max_occurs))); rule("maxCount", k.max_occurs)
        if k.status == "D":
            g.add((p, RDFS.comment, Literal(
                "Bedingtes Feld (Status D): Bedingung ist nicht im Schema enthalten, "
                "fachliche Regel aus Merkblatt/EDI-Handbuch ergänzen.", lang="de")))
            rule("conditional_unspecified", None, "Info")

        if k.kind == "group":
            g.add((p, SH["class"], self._class(k)))
            g.add((p, SH.node, self.node_shape(k)))
            return p

        dt = DATATYPES.get(k.base)
        if dt is not None:
            g.add((p, SH.datatype, dt)); rule("datatype", str(dt))
        if k.base == "ie:alpha":
            g.add((p, SH.node, SHP["alpha"])); rule("alpha", "ie:alpha")
        f = k.facets
        if "length" in f:
            g.add((p, SH.minLength, Literal(int(f["length"]))))
            g.add((p, SH.maxLength, Literal(int(f["length"])))); rule("length", f["length"])
        if "minLength" in f:
            g.add((p, SH.minLength, Literal(int(f["minLength"])))); rule("minLength", f["minLength"])
        if "maxLength" in f:
            g.add((p, SH.maxLength, Literal(int(f["maxLength"])))); rule("maxLength", f["maxLength"])
        for fac, pred in (("minInclusive", SH.minInclusive), ("maxInclusive", SH.maxInclusive),
                          ("minExclusive", SH.minExclusive), ("maxExclusive", SH.maxExclusive)):
            if fac in f:
                g.add((p, pred, _num(f[fac], k.base))); rule(fac, f[fac])
        if "totalDigits" in f:
            g.add((p, ANNO.totalDigits, Literal(int(f["totalDigits"]))))
        if "fractionDigits" in f:
            g.add((p, ANNO.fractionDigits, Literal(int(f["fractionDigits"]))))
        if k.patterns:
            pat = k.patterns[0] if len(k.patterns) == 1 else "|".join(f"(?:{x})" for x in k.patterns)
            g.add((p, SH.pattern, Literal(self._rx(f"^(?:{pat})$")))); rule("pattern", pat)

        values, source = None, None
        if k.enumeration:
            values, source = k.enumeration, "xsd:enumeration"
        for c in k.codelists:
            cl = self.cl.get(c)
            if cl is None:
                self.findings.append({"kind": "codelist_missing", "codelist": c, "path": k.path})
                continue
            codes = [x.code for x in cl.codes]
            if k.enumeration and codes:
                extra = sorted(set(k.enumeration) - set(codes))
                if extra:
                    self.findings.append({"kind": "enumeration_not_in_codelist", "codelist": c,
                                          "path": k.path, "values": extra})
            if values is None and codes and not cl.external:
                values, source = codes, f"codelist:{c}"
        if values:
            lst = BNode()
            Collection(g, lst, [_typed(v, k.base) for v in values])
            g.add((p, SH["in"], lst))
            rule("in", f"{source} ({len(values)} Werte)")
        elif k.codelists:
            ext = [c for c in k.codelists if self.cl.get(c) and self.cl[c].external]
            if ext:
                g.add((p, RDFS.comment, Literal(
                    f"Werte der Codeliste(n) {', '.join(ext)} nur extern veröffentlicht.", lang="de")))
                rule("codelist_external", ",".join(ext), "Info")
        return p

    def build(self) -> Graph:
        for m in self.ss.messages.values():
            self.node_shape(m.root)
        return self.g
