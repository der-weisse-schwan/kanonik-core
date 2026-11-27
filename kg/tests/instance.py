# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Erzeugt eine minimale, gültige RDF-Instanz einer Nachricht aus dem XSD-Baum
(nur Pflichtfelder) – zum Testen der SHACL-Shapes."""
from __future__ import annotations

import random

import regex
import rstr
from rdflib import BNode, Graph, Literal
from rdflib.namespace import RDF, XSD

from kg.shacl import IF, python_regex


ALPHA = regex.compile(r"[^\p{Cc}\p{Z}]([^\p{Cc}]*[^\p{Cc}\p{Z}])?")


def _generation_pattern(p: str) -> str:
    """Für die Erzeugung von Beispielwerten: Unicode-Klassen und '.' auf Alphanumerik einschränken."""
    p = p.replace(r"\P{Z}", "[A-Za-z0-9]")
    p = regex.sub(r"(?<!\\)\.(?![^\[]*\])", "[A-Za-z0-9]", p)
    return python_regex(p)


def value_for(f, codelists) -> Literal:
    if f.base == "xs:date":
        return Literal("2026-01-15", datatype=XSD.date)
    if f.base == "xs:dateTime":
        return Literal("2026-01-15T10:00:00", datatype=XSD.dateTime)
    cands = list(f.enumeration)
    for c in f.codelists:
        cl = codelists.get(c)
        if cl and cl.codes and not cl.external:
            cands += [x.code for x in cl.codes]
    lo = int(f.facets.get("length", f.facets.get("minLength", 1)))
    hi = int(f.facets.get("length", f.facets.get("maxLength", 12)))
    pats = [regex.compile(p) for p in f.patterns]
    rnd = random.Random(f.path)
    gen = rstr.Xeger(rnd)                              # rstr 3 und 4 (4 hat Rstr.xeger nicht mehr)
    if not cands:                                      # einfache Kandidaten für Freitextmuster
        cands = ["A" * lo, "1" * lo, "A" * hi]
    for _ in range(300):
        if cands:
            v = cands.pop(0)
        elif f.patterns:
            v = gen.xeger(_generation_pattern(f.patterns[0]))
        else:
            v = "X" * max(lo, 1)
        ok = lo <= len(v) <= hi and all(p.fullmatch(v) for p in pats) and bool(ALPHA.fullmatch(v))
        if f.base in ("xs:integer", "xs:decimal"):
            try:
                n = float(v)
            except ValueError:
                ok = False
            else:
                if "minInclusive" in f.facets and n < float(f.facets["minInclusive"]):
                    ok = False
                if "maxInclusive" in f.facets and n > float(f.facets["maxInclusive"]):
                    ok = False
        if ok:
            if f.base == "xs:integer":
                return Literal(int(v), datatype=XSD.integer)
            if f.base == "xs:decimal":
                return Literal(v, datatype=XSD.decimal)
            return Literal(v, datatype=XSD.string)
    raise ValueError(f"kein Wert für {f.path}")


def build_instance(msg, codelists, optional: bool = False) -> tuple[Graph, dict]:
    kids = {}
    for f in msg.fields:
        if f.parent_path:
            kids.setdefault(f.parent_path, []).append(f)
    g = Graph()
    nodes = {}

    def rec(f, node):
        g.add((node, RDF.type, IF[f.de_type or f.xml_name]))
        for k in kids.get(f.path, []):
            if not k.min_occurs and not optional:
                continue
            if k.kind == "group":
                child = BNode()
                nodes[k.path] = child
                g.add((node, IF[k.xml_name], child))
                rec(k, child)
            else:
                g.add((node, IF[k.xml_name], value_for(k, codelists)))

    root = BNode()
    nodes[msg.root.path] = root
    rec(msg.root, root)
    return g, nodes
