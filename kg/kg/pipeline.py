# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Gesamtablauf: Quellen laden -> Modell -> SHACL -> Begriffsabgleich -> Exporte/Graph/Bericht."""
from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, RDF, RDFS, SKOS

from .codelists import load_codelists
from .graph import GraphBuilder
from .matching import Matcher
from .message_json import align, load_message_jsons
from .model import build_data_elements
from .shacl import ShaclBuilder
from .text import display, register_casing
from .va import load_va
from .wsdl_xsd import load_service_archives

from . import namen  # noqa: E402
TERMNS = Namespace(namen.SCHNITTSTELLE + "term:")
DENS = Namespace(namen.SCHNITTSTELLE + "element:")
VANS = Namespace(namen.BEGRIFFE)


@dataclass
class Config:
    wsdl: list[Path]
    messages: Path | None
    codelists: Path | None
    va: Path
    out: Path
    focus_service: str | None = None           # Fokus-Service des Berichts (Domäne); ohne: der erste
    scope_prefix: str | None = None            # Kapitel für die eingeschränkte Rangfolge; ohne: alle
    va_graph: str = "own"          # "shared": VA-Knoten gemeinsam mit va_pipeline (DocumentPart/Knowledge)
    expert_knowledge: Path | None = None   # Fachwissen außerhalb der VA (Begriffe für den Abgleich)
    api: list[Path] | None = None          # Code First: OpenAPI-/AsyncAPI-Dateien statt bzw. zusätzlich zu WSDL/XSD
    glossar: Path | None = None            # nur ein Glossar statt va (CSV, YAML, JSON; va.load_glossar)
    sprache: str = "en"                    # Sprache von matching/begriffe.md (en, de)


def _de_folge(d):
    """Numerische Kennungen zuerst, abgeleitete Kennungen (Code First: „Schema.Feld“) danach alphabetisch."""
    return (0, int(d.de_id), "") if str(d.de_id).isdigit() else (1, 0, str(d.de_id))


def _aus(p) -> str | None:
    """Pfad in Ausgaben ohne absoluten Teil (kanonik.paths.ausgabe; Befund 30.12.2026: Benutzername im Pfad)."""
    from kanonik import paths
    return paths.ausgabe(p) if p else p


def _csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    cols: dict[str, None] = {}
    for r in rows:
        for k in r:
            cols.setdefault(k, None)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cols))
        w.writeheader()
        for r in rows:
            # Listen/Dicts als JSON (eindeutig, auch wenn Werte "|" oder ";" enthalten)
            w.writerow({k: (json.dumps(sorted(v) if isinstance(v, set) else list(v), ensure_ascii=False)
                            if isinstance(v, (list, set, tuple))
                            else json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v)
                        for k, v in r.items()})


def run(cfg: Config) -> dict:
    out = cfg.out
    out.mkdir(parents=True, exist_ok=True)

    # 1) Quellen
    ss = load_service_archives(cfg.wsdl) if cfg.wsdl else None
    if cfg.api:                                        # OpenAPI/AsyncAPI (Code First) ins selbe Modell
        from .api_spec import load_api_specs
        api = load_api_specs(cfg.api)
        if ss is None:
            ss = api
        else:
            ss.services.update(api.services)
            ss.messages.update(api.messages)
            ss.inventory += api.inventory
    docs = load_message_jsons(cfg.messages) if cfg.messages else {}
    cls = load_codelists(cfg.codelists) if cfg.codelists else {}
    if getattr(cfg, "glossar", None):                 # nur ein Glossar, kein ausgewertetes Dokument (offener Kern)
        from .va import load_glossar, merge_expert
        va = load_glossar(cfg.glossar)
        va.expert_stats = merge_expert(va, cfg.expert_knowledge)
    else:
        va = load_va(cfg.va, cfg.expert_knowledge)
    register_casing([b.text for b in va.blocks] + [x.title for x in va.sections.values()],
                    acronyms=[a for c in va.concepts for a in c.abbreviations]
                    + [c.pref_label for c in va.concepts if c.pref_label.isupper()])
    elements = build_data_elements(ss)

    findings: list[dict] = []
    for c in ss.message_conflicts:
        findings.append({"kind": "message_xsd_differs_between_services", **c})

    # 2) Nachrichtenstrukturen (JSON) <-> XSD
    links_json = []
    feld_nr: dict[str, int] = {}
    for code, doc in docs.items():
        if code not in ss.messages:
            findings.append({"kind": "message_json_without_xsd", "message": code})
            continue
        for l in align(doc, ss.messages[code]):
            links_json.append(l.to_dict())
            if l.occ_path and l.feld_nr is not None:
                feld_nr[l.occ_path] = l.feld_nr
            if l.match != "exact" or l.issues:
                findings.append({"kind": f"json_xsd_{l.match}", **l.to_dict()})
    for code in ss.messages if cfg.messages else ():
        if code not in docs:
            findings.append({"kind": "message_xsd_without_json", "message": code})
    for d in elements.values():
        if d.conflict:
            findings.append({"kind": "de_id_conflict", "de_id": d.de_id,
                             "names": sorted(d.names_de), "kinds": sorted(d.kinds), "messages": sorted(d.messages)})
    referenced = sorted({c for d in elements.values() for c in d.codelists})
    for c in referenced:
        if c not in cls:
            findings.append({"kind": "codelist_missing", "codelist": c})

    # 3) SHACL
    sb = ShaclBuilder(ss, cls)
    shapes = sb.build()
    (out / "shacl").mkdir(parents=True, exist_ok=True)
    shapes.serialize(out / "shacl" / "shapes.ttl", format="turtle")
    _csv(out / "shacl" / "rules.csv", sb.rule_rows)
    # Variante mit re-kompatiblen Mustern für pyshacl
    ShaclBuilder(ss, cls, python_regex=True).build().serialize(out / "shacl" / "shapes_python.ttl", format="turtle")
    findings += sb.findings

    # Regeln je Feldvorkommen (ohne Deduplizierung) – für die Zahl "Prüfregeln je Service"
    def occ_rules(f):
        n = 0
        if f.depth:
            n += (1 if f.min_occurs else 0) + (1 if f.max_occurs is not None else 0)
        if f.kind == "element":
            n += bool(f.base) + bool(f.patterns) + bool(f.enumeration) + len(f.facets) \
                 + sum(1 for c in f.codelists if c in cls and cls[c].codes and not cls[c].external)
        return n

    # 4) Schema-Exporte
    sch = out / "schema"
    svc_rows, op_rows = [], []
    for s in ss.services.values():
        svc_rows.append({"service": s.name, "short_name": s.short_name, "direction": s.direction,
                         "port_type": s.port_type, "artefakt_version": s.artefakt_version,
                         "operations": len(s.operations), "messages": sorted(s.message_files),
                         "documentation": s.documentation})
        for o in s.operations:
            op_rows.append({"service": s.short_name, "operation": o.name, "message": o.message_code,
                            "message_title": docs[o.message_code].title if o.message_code in docs else None,
                            "message_short": docs[o.message_code].short if o.message_code in docs else None,
                            "mep": o.mep, "response_empty": o.output_empty, "fault": o.fault})
    _csv(sch / "services.csv", svc_rows)
    _csv(sch / "operations.csv", op_rows)
    msg_rows, field_rows = [], []
    for m in ss.messages.values():
        d = docs.get(m.code)
        msg_rows.append({"message": m.code, "title": d.title if d else m.title, "short": d.short if d else None,
                         "message_version": d.message_version if d else None, "schema_version": m.schema_version,
                         "fields": len(m.fields) - 1,
                         "status_R": sum(f.status == "R" for f in m.fields[1:]),
                         "status_O": sum(f.status == "O" for f in m.fields[1:]),
                         "status_D": sum(f.status == "D" for f in m.fields[1:]),
                         "services": sorted(s.short_name for s in ss.services.values() if m.code in s.message_files)})
        for f in m.fields:
            r = f.to_dict()
            r["feld_nr"] = feld_nr.get(f.path)
            r["rules"] = occ_rules(f)
            field_rows.append(r)
    _csv(sch / "messages.csv", msg_rows)
    _csv(sch / "fields.csv", field_rows)
    _csv(sch / "data_elements.csv", [d.to_row() for d in sorted(elements.values(), key=_de_folge)])
    _csv(sch / "json_xsd_alignment.csv", links_json)

    # Eingaben: jede gelesene WSDL/XSD-Datei und Abdeckung je Nachricht (XSD / JSON / Service)
    _csv(sch / "inventory.csv", [{**r, "source": _aus(r.get("source"))} if r.get("source") else r for r in ss.inventory])
    cov_rows = []
    for code in sorted(set(ss.messages) | set(docs)):
        svcs = sorted(s.short_name for s in ss.services.values() if code in s.message_files)
        ops = sorted(f"{s.short_name}#{o.name}" for s in ss.services.values() for o in s.operations if o.message_code == code)
        cov_rows.append({"message": code, "title": docs[code].title if code in docs else None,
                         "xsd": code in ss.messages, "json": code in docs, "services": svcs, "operations": ops,
                         "im_graph": code in ss.messages,
                         "hinweis": None if code in ss.messages and code in docs else
                                    ("nur JSON – XSD fehlt im WSDL-Satz, kein Message-Knoten" if code in docs else
                                     "nur XSD – keine Nachrichtenstruktur (kein Titel, keine Feldnummern)")})
    _csv(sch / "message_coverage.csv", cov_rows)
    inputs = {
        "wsdl_paths": [_aus(x) for x in cfg.wsdl or []],
        "api_paths": [_aus(x) for x in cfg.api or []],
        "services": sorted(ss.services),
        "files": dict(Counter(f"{r['kind']}:{r['status']}" for r in ss.inventory)),
        "messages_xsd": len(ss.messages), "messages_json": len(docs),
        "messages_xsd_and_json": sum(1 for r in cov_rows if r["xsd"] and r["json"]),
        "messages_json_only": sum(1 for r in cov_rows if r["json"] and not r["xsd"]),
        "messages_xsd_only": sum(1 for r in cov_rows if r["xsd"] and not r["json"]),
        "codelists": len(cls), "va_sections": len(va.sections), "va_blocks": len(va.blocks),
    }
    (out / "codelists").mkdir(parents=True, exist_ok=True)
    (out / "codelists" / "codelists.json").write_text(
        json.dumps({k: v.to_dict() for k, v in sorted(cls.items())}, ensure_ascii=False, indent=1), encoding="utf-8")
    _csv(out / "codelists" / "codelists_used.csv", [
        {"codelist": c, "name": cls[c].name if c in cls else None,
         "external": cls[c].external if c in cls else None, "codes": len(cls[c].codes) if c in cls else 0,
         "procedure_areas": cls[c].procedure_areas if c in cls else [],
         "de_ids": sorted(d.de_id for d in elements.values() if c in d.codelists)} for c in referenced])

    # 5) Begriffsabgleich
    if not cfg.focus_service and ss.services:          # ohne Vorgabe der Domäne: der erste Service
        cfg.focus_service = sorted(ss.services)[0]
    cfg.scope_prefix = cfg.scope_prefix or ""          # leer: keine eingeschränkte Rangfolge
    m = Matcher(ss, docs, elements, cls, va, focus_service=cfg.focus_service,
                scope_prefix=cfg.scope_prefix).run()
    mt = out / "matching"
    _csv(mt / "terms.csv", [t.to_dict() for t in m.terms.values()])
    _csv(mt / "links.csv", [l.to_dict() for l in m.links if l.rel != "HAS_LABEL"])
    _csv(mt / "message_sections.csv", [l.to_dict() for l in m.links if l.rel == "DESCRIBED_IN"])
    _skos(m, out / "matching" / "skos_mappings.ttl")
    from .glossar_bericht import schreiben as glossar_bericht   # Begriffe ↔ Schnittstelle: zugeordnet, unsicher, ohne Gegenstück
    glossar_bericht(m, va, mt, cfg.sprache)

    # 5b) Begriffsschicht (gemeinsamer Graph): Terme -> Begriffe, Vorschläge
    layer = None
    if cfg.va_graph == "shared":
        from .concepts import build as build_concepts, write_csv as write_concepts
        layer = build_concepts(m, va, elements, neue_begriffe=bool(cfg.wsdl))   # Code First: nur vorhandene Begriffe
        write_concepts(layer, mt, _csv)

    # 6) Graph
    gb = build_graph(ss, docs, elements, cls, va, m, feld_nr, occ_rules, va_mode=cfg.va_graph, layer=layer)
    gb.write_csv(out / "neo4j")
    (out / "neo4j" / "load.cypher").write_text(gb.cypher_load_csv(), encoding="utf-8")

    # 7) Befunde + Kennzahlen
    stats = {
        "services": len(ss.services), "messages": len(ss.messages),
        "field_occurrences": sum(len(x.fields) - 1 for x in ss.messages.values()),
        "data_elements": len(elements), "codelists": len(cls),
        "codelists_referenced": len(referenced),
        "codelists_referenced_with_values": sum(1 for c in referenced if c in cls and cls[c].codes),
        "shacl": dict(sb.stats), "shacl_triples": len(shapes),
        "json_alignment": dict(Counter(l["match"] for l in links_json)),
        "terms": len(m.terms),
        "links": dict(Counter(f"{l.rel}:{l.method}" for l in m.links)),
        "findings": dict(Counter(f["kind"] for f in findings)),
        "inputs": inputs,
        "expert_knowledge": getattr(va, "expert_stats", {}),
        "concept_layer": layer.stats if layer else None,
    }
    (out / "findings.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")

    from .report import write_report
    write_report(out / "bericht_fokusservice.md", cfg, ss, docs, elements, cls, va, m, findings, occ_rules, stats)
    return {"stats": stats, "matcher": m, "schema": ss, "graph": gb}


def _skos(m: Matcher, path: Path):
    g = Graph()
    for p, ns in (("skos", SKOS), ("term", TERMNS), ("va", VANS), ("dct", DCTERMS), ("el", DENS)):
        g.bind(p, ns)
    scheme = URIRef(namen.SCHNITTSTELLE + "term:scheme")
    g.add((scheme, RDF.type, SKOS.ConceptScheme))
    g.add((scheme, SKOS.prefLabel, Literal("Begriffe der Schnittstelle", lang="de")))
    for t in m.terms.values():
        u = TERMNS[t.id.split(":", 1)[1]]
        g.add((u, RDF.type, SKOS.Concept))
        g.add((u, SKOS.inScheme, scheme))
        g.add((u, SKOS.prefLabel, Literal(t.label, lang="de")))
        for s in t.sources:
            if s["type"] == "DataElement":
                g.add((u, DCTERMS.source, DENS[s["id"]]))
    for l in m.links:
        if l.rel != "MATCHES" or l.target_type != "Concept" or l.status != "auto":
            continue
        rel = {"exactMatch": SKOS.exactMatch, "closeMatch": SKOS.closeMatch,
               "broadMatch": SKOS.broadMatch}.get(l.relation, SKOS.relatedMatch)
        g.add((TERMNS[l.source_id.split(":", 1)[1]], rel, VANS[l.target_id.rsplit(":", 1)[-1]]))
    g.serialize(path, format="turtle")


def _short(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _field_caption(f, by_path, code: str) -> str:
    """'Kennung (Leser)' statt nur 'Kennung'; Wurzel: der Nachrichtencode (z. B. 'HOLDPL')."""
    if f.depth == 0:
        return code
    own = display(f.name_de or f.xml_name)
    parent = by_path.get(f.parent_path)
    if f.kind == "element" and parent is not None and parent.depth > 0:
        return f"{own} ({display(parent.name_de or parent.xml_name)})"
    return own


def build_graph(ss, docs, elements, cls, va, m: Matcher, feld_nr, occ_rules, va_mode: str = "own",
                layer=None) -> GraphBuilder:
    gb = GraphBuilder(va_mode)
    wsdl_src = {r.get("service"): r for r in ss.inventory if r.get("kind") in ("wsdl", "api_service")
                and r.get("status") == "verwendet"}

    def code_stelle(label: str, uid: str, c: dict | None):
        """Code First: Schnittstellenelement -> Code-Stelle (Klasse#Methode bzw. Klasse#Feld)."""
        if not c or not c.get("klasse"):
            return
        teil = c.get("methode") or c.get("feld")
        cid = f"code:{c['klasse']}#{teil}" if teil else f"code:{c['klasse']}"
        gb.node("CodeElement", {"id": cid, "name": f"{c['klasse'].rsplit('.', 1)[-1]}{'.' + teil if teil else ''}",
                                "class": c["klasse"], "member": teil,
                                "memberKind": "method" if c.get("methode") else "field" if c.get("feld") else "class",
                                "service": c.get("dienst"), "file": c.get("datei"), "line": c.get("zeile"),
                                "url": c.get("url")},
                {"line": "int"})
        gb.rel("REALIZED_BY", label, uid, "CodeElement", cid)
    for s in ss.services.values():
        src = wsdl_src.get(s.name, {})
        gb.node("Service", {"id": s.name, "name": s.short_name, "direction": s.direction,
                            "portType": s.port_type, "version": s.artefakt_version,
                            "documentation": s.documentation, "namespace": s.target_namespace,
                            "sourceFile": _aus(src.get("source")), "sourceArchive": src.get("archive"),
                            # Code First: Beschreibung (OpenAPI/AsyncAPI) statt WSDL – eigene Namen, kein WSDL-Bezug
                            **({"specFile": src.get("file"), "specSha1": src.get("sha1")} if src.get("kind") == "api_service"
                               else {"wsdlFile": src.get("file"), "wsdlSha1": src.get("sha1")})})
        for o in s.operations:
            oid = f"{s.short_name}#{o.name}"
            gb.node("Operation", {"id": oid, "name": o.name, "mep": o.mep, "responseEmpty": o.output_empty,
                                  **({"endpoint": o.soap_action} if o.code else {})},
                    {"responseEmpty": "bool"})
            gb.rel("HAS_OPERATION", "Service", s.name, "Operation", oid)
            if o.message_code:
                gb.rel("SENDS" if o.mep == "fireAndForget" and o.code else "RECEIVES", "Operation", oid,
                       "Message", o.message_code)
            if o.output_wrapper and o.output_wrapper in ss.messages:
                gb.rel("RESPONDS_WITH", "Operation", oid, "Message", o.output_wrapper)
            code_stelle("Operation", oid, o.code)
    for code, msg in ss.messages.items():
        d = docs.get(code)
        xsd_src = next((r for r in ss.inventory if r.get("message") == code and r.get("status") == "verwendet"), {})
        datei = ({"specFile": xsd_src.get("file"), "specArchive": xsd_src.get("archive"), "specSha1": xsd_src.get("sha1")}
                 if xsd_src.get("kind") == "api_message" else
                 {"xsdFile": xsd_src.get("file"), "xsdArchive": xsd_src.get("archive"), "xsdSha1": xsd_src.get("sha1")})
        gb.node("Message", {"id": code, "name": code, "title": d.title if d else msg.title, "short": d.short if d else None,
                            **datei,
                            "hasStructureJson": d is not None,
                            "messageVersion": d.message_version if d else None,
                            "schemaVersion": msg.schema_version, "context": d.context if d else None})
        by_path = {f.path: f for f in msg.fields}
        for f in msg.fields:
            gb.node("Field", {"id": f.uid, "name": _field_caption(f, by_path, code), "path": f.path, "message": code, "xmlName": f.xml_name,
                              "nameDe": f.name_de, "nameEn": f.name_en, "kind": f.kind, "elementId": f.de_id,
                              "elementType": f.de_type, "status": f.status, "format": f.format, "pcre": f.pcre,
                              "minOccurs": f.min_occurs, "maxOccurs": f.max_occurs, "depth": f.depth,
                              "order": f.order, "feldNr": feld_nr.get(f.path), "codelists": f.codelists,
                              "patterns": f.patterns, "enumeration": f.enumeration, "base": f.base,
                              "facets": f.facets or None, "ruleCount": occ_rules(f)},
                    {"minOccurs": "int", "maxOccurs": "int", "depth": "int", "order": "int", "feldNr": "int",
                     "codelists": "list", "patterns": "list", "enumeration": "list", "ruleCount": "int"})
            gb.rel("IN_MESSAGE", "Field", f.uid, "Message", code)
            code_stelle("Field", f.uid, f.code)
            if f.parent_path is None:
                gb.rel("HAS_FIELD", "Message", code, "Field", f.uid, {"root": True}, types={"root": "bool"})
            else:
                gb.rel("HAS_FIELD", "Field", f"occ:{f.parent_path}", "Field", f.uid, {"order": f.order},
                       types={"order": "int"})
            if f.depth and f.de_id:
                gb.rel("INSTANCE_OF", "Field", f.uid, "DataElement", f.de_id)
            if f.de_type:
                gb.node("DataType", {"id": f.de_type, "name": f.de_type, "kind": f.kind, "format": f.format})
                gb.rel("OF_TYPE", "Field", f.uid, "DataType", f.de_type)
            for c in f.codelists:
                gb.rel("USES_CODELIST", "Field", f.uid, "Codelist", c)
    for d in elements.values():
        gb.node("DataElement", {"id": d.de_id, "name": d.label, "nameDe": d.name_de, "label": d.label, "nameEn": d.name_en,
                                "kind": d.kind, "conflict": d.conflict, "messageCount": len(d.messages),
                                "occurrences": d.occurrences, "types": sorted(d.types)},
                {"conflict": "bool", "messageCount": "int", "occurrences": "int", "types": "list"})
    typ_cl = os.environ.get("KG_NACHRICHTENTYP_CODELISTE")         # Codeliste der Nachrichtentypen (Domäne)
    used = {c for d in elements.values() for c in d.codelists} | ({typ_cl} if typ_cl else set())
    for cid, cl in cls.items():
        gb.node("Codelist", {"id": cid, "name": f"{cid} {cl.name}", "listName": cl.name, "family": cl.family, "external": cl.external,
                             "procedureAreas": cl.procedure_areas, "codeCount": len(cl.codes),
                             "usedByInterface": cid in used, "remark": cl.remark},
                {"external": "bool", "procedureAreas": "list", "codeCount": "int", "usedByInterface": "bool"})
        if cid not in used:
            continue  # Codes nur für die von der Schnittstelle genutzten Listen, sonst wird der Graph unnötig groß
        for c in cl.codes:
            k = f"{cid}:{c.code}"
            gb.node("Code", {"id": k, "name": _short(f"{c.code} {c.meaning}"), "code": c.code, "codelist": cid, "meaning": c.meaning,
                             "qualifier": c.qualifier, "remark": c.remark})
            gb.rel("HAS_CODE", "Codelist", cid, "Code", k)
            if cid == typ_cl and c.code in ss.messages:
                gb.rel("DENOTES", "Code", k, "Message", c.code)
    # VA
    for s in va.sections.values():
        gb.node("Section", {"id": s.id, "name": f"{s.number} {s.title}", "number": s.number, "title": s.title, "level": s.level,
                               "page": s.page, "path": s.path}, {"level": "int", "page": "int"})
        if s.parent:
            gb.rel("CONTAINS", "Section", s.parent, "Section", s.id)
    for b in va.blocks:
        gb.node("TextBlock", {"id": b.id, "name": b.citation or f"Kap. {b.section_number} #{b.order}",
                             "section": b.section_number, "absatz": b.absatz, "kind": b.kind,
                             "text": b.text, "pages": b.pages, "citation": b.citation,
                             "docling_refs": b.docling_refs},
                {"absatz": "int", "pages": "list", "docling_refs": "list"})
        gb.rel("CONTAINS", "Section", b.section_id, "TextBlock", b.id, {"order": b.order},
               types={"order": "int"})
    for c in va.concepts:
        gb.node("Concept", {"id": c.id, "name": c.pref_label, "prefLabel": c.pref_label, "altLabels": c.alt_labels,
                               "abbreviations": c.abbreviations, "definition": c.definition,
                               "origins": c.origins},
                {"altLabels": "list", "abbreviations": "list", "origins": "list"})
    for c in va.codelists:
        gb.node("DocumentCodelist", {"id": c.id, "name": c.name,
                                "codes": [f"{x['code']}={x.get('label') or ''}" for x in c.codes]},
                {"codes": "list"})
    for s in va.id_structures:
        gb.node("IdentifierStructure", {"id": s["id"], "name": s["name"], "section": s.get("section")})
    if layer is not None:                  # gemeinsamer Graph: Begriffe statt Term-Knoten
        from .concepts import add_to_graph
        add_to_graph(gb, layer, m)
        for l in m.links:
            if l.rel == "CORRESPONDS_TO":
                gb.rel(l.rel, "Codelist", l.source_id, "DocumentCodelist", l.target_id,
                       {"method": l.method, "score": l.score, "status": l.status, "relation": l.relation,
                        "evidence": l.evidence}, types={"score": "float"})
            elif l.rel == "LITERAL_IN":
                gb.rel(l.rel, "Code", l.source_id, "TextBlock", l.target_id,
                       {"method": l.method, "score": l.score, "status": l.status, "count": l.count,
                        "evidence": l.evidence}, types={"score": "float", "count": "int"})
            elif l.rel == "DESCRIBED_IN":
                gb.rel(l.rel, "Message", l.source_id, "Section", l.target_id,
                       {"method": l.method, "score": l.score, "status": l.status, "rank": l.count,
                        "evidence": l.evidence}, key=("method",), types={"score": "float", "rank": "int"})
        return gb
    # Abgleich
    for t in m.terms.values():
        gb.node("Term", {"id": t.id, "name": t.label, "label": t.label, "key": t.key, "generic": t.generic,
                         "specificity": t.specificity}, {"generic": "bool", "specificity": "float"})
    tmap = {"Concept": "Concept", "Section": "Section", "IdStructure": "IdentifierStructure",
            "Block": "TextBlock", "VaCodelist": "DocumentCodelist"}
    for l in m.links:
        props = {"method": l.method, "score": l.score, "status": l.status, "relation": l.relation,
                 "count": l.count, "evidence": l.evidence}
        types = {"score": "float", "count": "int"}
        if l.rel == "HAS_LABEL":
            src_label = l.source_type
            gb.rel("HAS_LABEL", src_label, l.source_id, "Term", l.target_id)
        elif l.rel in ("MATCHES", "MENTIONED_IN"):
            gb.rel(l.rel, "Term", l.source_id, tmap[l.target_type], l.target_id, props, key=("method",), types=types)
        elif l.rel == "CORRESPONDS_TO":
            gb.rel(l.rel, "Codelist", l.source_id, "DocumentCodelist", l.target_id, props, types=types)
        elif l.rel == "LITERAL_IN":
            gb.rel(l.rel, "Code", l.source_id, "TextBlock", l.target_id, props, types=types)
        elif l.rel == "DESCRIBED_IN":
            props["rank"] = l.count
            gb.rel(l.rel, "Message", l.source_id, "Section", l.target_id, props, key=("method",),
                   types={**types, "rank": "int"})
    return gb
