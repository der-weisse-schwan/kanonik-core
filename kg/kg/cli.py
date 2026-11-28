# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Kommandozeile:

  python -m kg.cli run --wsdl webservices-wsdl.zip --messages message-structures.zip \
      --codelists codelisten.zip --va va_out/ --out out/ \
  python -m kg.cli run --api openapi.yaml asyncapi.yaml --glossar glossar.csv --out out/    # nur Glossar ↔ Schnittstelle
      [--focus <Service>] [--scope 4.23] [--va-graph shared] [--xsd-annotation <Namensraum>] \
      [--neo4j-uri bolt://localhost:7687 --neo4j-user neo4j --neo4j-password ...]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path



def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(prog="kg")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="alles erzeugen")
    r.add_argument("--wsdl", nargs="+", type=Path, default=[],
                   help="ZIP(s) oder Ordner: je Service ein ZIP, Sammel-ZIP, oder viele WSDLs/XSDs nebeneinander bzw. in Unterordnern")
    r.add_argument("--messages", type=Path, default=None, help="Nachrichtenstrukturen (ZIP oder Ordner)")
    r.add_argument("--codelists", type=Path, default=None, help="Codelisten (ZIP oder Ordner)")
    r.add_argument("--api", nargs="+", type=Path, default=None,
                   help="Code First: OpenAPI-/AsyncAPI-Dateien bzw. Ordner (z. B. out/code/openapi.yaml asyncapi.yaml)")
    r.add_argument("--va", type=Path, default=None,
                   help="Ordner mit sections.json, blocks.jsonl, glossary.json, tables.json, margin_terms.json")
    r.add_argument("--glossar", type=Path, default=None,
                   help="statt --va: nur ein Glossar (CSV mit Spalten Begriff;Englisch;Synonyme;Abkürzungen;Definition, YAML oder JSON)")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--sprache", choices=["en", "de"], default="en", help="Sprache von matching/begriffe.md (Standard en)")
    r.add_argument("--expert-knowledge", type=Path, default=None,
                   help="Fachwissen außerhalb der VA (expert_knowledge.json): zusätzliche Begriffe/Abkürzungen für den Abgleich")
    r.add_argument("--focus", default=None, help="Fokus-Service des Berichts (Archivname); Standard: der erste")
    r.add_argument("--scope", default=None, help="Kapitel für die eingeschränkte Rangfolge (Präfix, z. B. 4.23)")
    r.add_argument("--iri-wurzel", default=None, help="Wurzel der IRIs (z. B. urn:bsp:); Standard KG_IRI_WURZEL bzw. urn:kanonik:kg:")
    r.add_argument("--iri-begriffe", default=None, help="Namensraum der Begriffe; Standard KG_IRI_BEGRIFFE")
    r.add_argument("--iri-schnittstelle", default=None, help="Teilbaum der Elemente und Shapes; Standard KG_IRI_SCHNITTSTELLE bzw. die Wurzel")
    r.add_argument("--iri-annotation", default=None, help="Namensraum der XSD-Annotationen in den Shapes; Standard Wurzel + annotation:")
    r.add_argument("--xsd-annotation", default=None,
                   help="Namensraum der Annotationen in xs:documentation (id, name, type, status, format, pcre, list); "
                        "ohne: jedes Element mit diesen Namen")
    r.add_argument("--nachrichtentyp-codeliste", default=None,
                   help="Codeliste der Nachrichtentypen (Code = Nachricht, Bedeutung = Titel); Standard KG_NACHRICHTENTYP_CODELISTE")
    r.add_argument("--titel-trenner", default=None,
                   help="regulärer Ausdruck, an dem Titel und Codebedeutungen abgeschnitten werden; Standard KG_TITEL_TRENNER")
    r.add_argument("--va-graph", choices=["own", "shared"], default="own",
                   help="own: eigene Kopie der Dokumentknoten; shared: dieselben Knoten wie va_pipeline (Section, Concept …)")
    r.add_argument("--neo4j-uri")
    r.add_argument("--neo4j-user", default="neo4j")
    r.add_argument("--neo4j-password", default=os.environ.get("NEO4J_PASSWORD"))
    r.add_argument("--neo4j-database")
    b = sub.add_parser("bridge", help="Aktivitäten/Ereignisse (va_pipeline) ↔ Nachrichten vorschlagen")
    b.add_argument("--kg-out", dest="kg_out", type=Path, required=True, help="Ausgabeordner eines kanonik-kg-run")
    b.add_argument("--va", type=Path, required=True, help="va_pipeline-Ausgabe (glossary.json, extraction/)")
    b.add_argument("--extraction-dir", type=Path, default=None)
    b.add_argument("--role", default="Teilnehmer", help="Empfängerrolle der Nachrichten des Service")
    b.add_argument("--threshold", type=float, default=0.35)
    b.add_argument("--top-k", type=int, default=3)
    b.add_argument("--expert-knowledge", type=Path, default=None, help="wie bei run")
    b.add_argument("--neo4j-uri")
    b.add_argument("--neo4j-user", default="neo4j")
    b.add_argument("--neo4j-password", default=os.environ.get("NEO4J_PASSWORD"))
    b.add_argument("--neo4j-database")
    a = ap.parse_args(argv)
    if getattr(a, "iri_wurzel", None):                # vor dem Laden der Module, die die Namensräume verwenden
        os.environ["KG_IRI_WURZEL"] = a.iri_wurzel
    if getattr(a, "iri_begriffe", None):
        os.environ["KG_IRI_BEGRIFFE"] = a.iri_begriffe
    for opt, var in (("iri_schnittstelle", "KG_IRI_SCHNITTSTELLE"), ("iri_annotation", "KG_IRI_ANNOTATION"),
                     ("xsd_annotation", "KG_XSD_ANNOTATION"), ("nachrichtentyp_codeliste", "KG_NACHRICHTENTYP_CODELISTE"),
                     ("titel_trenner", "KG_TITEL_TRENNER")):
        if getattr(a, opt, None):
            os.environ[var] = getattr(a, opt)
    if a.neo4j_uri:                              # Treiber ist optional: vor dem Lauf prüfen, nicht erst am Ende
        try:
            import neo4j  # noqa: F401
        except ImportError:
            from .graph import NEO4J_HINWEIS
            ap.error(NEO4J_HINWEIS)
    from .pipeline import Config, run
    if a.cmd == "bridge":
        from .bridge import propose, write
        links = propose(a.kg_out, a.va, a.extraction_dir, a.role, a.threshold, a.top_k, a.expert_knowledge)
        write(links, a.kg_out / "bridge")
        print(f"{len(links)} Vorschläge -> {a.kg_out / 'bridge'}")
        if a.neo4j_uri:
            from .graph import neo4j_treiber
            GraphDatabase = neo4j_treiber()
            text = "\n".join(l for l in (a.kg_out / "bridge" / "bridge.cypher").read_text(encoding="utf-8").splitlines()
                             if not l.lstrip().startswith("//"))
            stmts = [x for x in text.split(";\n") if x.strip()]
            with GraphDatabase.driver(a.neo4j_uri, auth=(a.neo4j_user, a.neo4j_password)) as drv, \
                    drv.session(database=a.neo4j_database) as s:
                for q in stmts:
                    s.run(q.rstrip(";")).consume()
            print("Neo4j geladen:", a.neo4j_uri)
        return
    if a.cmd == "run" and not (a.wsdl or a.api):
        ap.error("--wsdl oder --api angeben")
    if a.cmd == "run" and not (a.va or a.glossar):
        ap.error("--va oder --glossar angeben")
    res = run(Config(a.wsdl, a.messages, a.codelists, a.va, a.out, a.focus, a.scope, a.va_graph, a.expert_knowledge,
                     a.api, a.glossar, sprache=a.sprache))
    print(json.dumps(res["stats"], ensure_ascii=False, indent=1))
    inp = res["stats"]["inputs"]
    if a.api and not a.wsdl:
        print(f"\nEingaben (Code First): {len(inp['services'])} Services, {len(res['schema'].messages)} Nachrichten aus "
              f"{', '.join(str(x) for x in a.api)}")
    else:
        print(f"\nEingaben: {len(inp['services'])} Services, {inp['messages_xsd']} Nachrichten-XSD, "
              f"{inp['messages_json']} Nachrichtenstrukturen (JSON), davon {inp['messages_json_only']} ohne XSD; "
              f"{inp['codelists']} Codelisten")
    print(f"Details: {a.out / 'schema' / 'inventory.csv'} (jede Datei) und {a.out / 'schema' / 'message_coverage.csv'} (je Nachricht)")
    if a.focus and a.focus not in res["schema"].services:
        print(f"WARNUNG: Fokus-Service {a.focus} ist nicht unter den geladenen Services")
    if a.neo4j_uri:
        res["graph"].load(a.neo4j_uri, a.neo4j_user, a.neo4j_password, a.neo4j_database)
        print("Neo4j geladen:", a.neo4j_uri)


if __name__ == "__main__":
    main()
