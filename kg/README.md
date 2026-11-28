# kg – Schnittstelle ↔ Fachbegriffe

Teil des offenen Kerns von Kanonik (`../README.md`), eigenständig nutzbar:
kg hängt nicht von den anderen Teilprojekten ab, alle Pfade kommen über Optionen. Im Gesamtlauf:
`--va out/va_pipeline --out out/kg --expert-knowledge knowledge/expert_knowledge.json`.

Zwei Schritte:

1. **Schnittstelle lesen**: WSDL/XSD bzw. OpenAPI, AsyncAPI und JSON Schema (Code First) – Services, Operationen,
   Nachrichten, Feldvorkommen, Datenelemente nach ihrer Kennung (Annotation `id` im XSD; Code First: `<Datentyp>.<Feld>`),
   SHACL-Regeln.
2. **Begriffsabgleich** zwischen der Schnittstelle (dazu Nachrichtenstrukturen als JSON und Codelisten) und den
   Fachbegriffen: entweder einem **Glossar** (`--glossar`, CSV/YAML/JSON) oder einem ausgewerteten Fachdokument
   (`--va`: `sections.json`, `blocks.jsonl`, `glossary.json` … aus va_pipeline).

## Aufruf

```bash
pip install -e .            # rdflib, rapidfuzz, scikit-learn; mit ".[neo4j]" auch der Neo4j-Treiber (in Kanonik: uv sync)

# Glossar ↔ OpenAPI/AsyncAPI (ohne Fachdokument)
kanonik-kg run --api openapi.yaml asyncapi.yaml --glossar glossar.csv --out out/

# WSDL/XSD mit Nachrichtenstrukturen und Codelisten ↔ ausgewertetes Fachdokument
kanonik-kg run \
  --wsdl services-wsdl.zip \
  --messages message-structures.zip \
  --codelists codelisten.zip \
  --va va_extrakt/ \
  --out out/ \
  --focus de.beispiel.bibliothek.service.Ausleihe \
  --scope 4.2 \
  [--expert-knowledge expert_knowledge.json] \
  [--neo4j-uri bolt://localhost:7687 --neo4j-user neo4j --neo4j-password …]
```

**Glossar** (`--glossar`): Spalten `Begriff;Englisch;Synonyme;Abkürzungen;Definition` (auch `term`, `english`,
`synonyms`, `abbreviations`, `definition`; Trennzeichen `;` oder `,`; Listen in einer Zelle mit `|`), bzw. YAML/JSON mit
einer Liste `begriffe`. Ergebnis zusätzlich `matching/begriffe.json` und `begriffe.md`: je Begriff die Benennungen und
Felder der Schnittstelle mit Verfahren, Bewertung und Sicherheit (sicher ab 0.9, wahrscheinlich ab 0.6, sonst unsicher),
Begriffe ohne Gegenstück, Benennungen der Schnittstelle ohne Begriff. `begriffe.md` auf Englisch (Standard) oder
Deutsch (`--sprache de`); die Schlüssel in `begriffe.json` sind in beiden Fällen gleich.

`--expert-knowledge` (optional, auch bei `bridge`): Begriffe aus dem Fachwissen außerhalb des Dokuments. Exakte Treffer
(Benennung, Abkürzung, Synonym) ergänzen einen Glossarbegriff, sonst entsteht ein eigener Begriff mit derselben ID wie
in `va_pipeline/load_neo4j.py` (`<doc>:concept:<slug>`, Herkunft `fachexperte`). Außerdem liefern Servicenamen Begriffe,
wenn ein Namensteil einer bekannten Abkürzung entspricht (`AusleiheFlv1` → `Service -HAS_LABEL-> Term "FLV"`). In den
Kennzahlen steht `expert_knowledge: {merged, added}`.

`--wsdl` nimmt ZIPs oder Ordner in beliebiger Anordnung: ein ZIP je Service, ein Sammel-ZIP mit Service-ZIPs (auch
verschachtelt) oder viele WSDLs und XSDs nebeneinander bzw. in Unterordnern (Ordner werden rekursiv gelesen). Jede WSDL
wird ein Service. Welche Nachrichten-XSD zu welchem Service gehören, folgt aus den `schemaLocation`-Verweisen
(xs:import/xs:include/wsdl:import, transitiv); ohne auflösbare Verweise aus den Nachrichtencodes der Operationen. Jede
gelesene Datei steht mit Status in `schema/inventory.csv`. `--focus` steuert nur den Bericht.

Tests:

```bash
pip install -e .[test]
PYTHONPATH=.:tests pytest -q tests
```

WSDL/XSD prüfen die Tests an einem erfundenen Archiv (`examples/bibliothek-schnittstelle`: Bibliothek mit zwei Services, drei
Nachrichten, zwei Codelisten; `tests/test_wsdl_beispiel.py`).

## Ausgaben (`out/`)

| Datei | Inhalt |
|---|---|
| `bericht_fokusservice.md` | Bericht zum Fokus-Service: Kennzahlen, Operation → Nachricht → Kapitel, Abdeckung, Codelisten, Befunde |
| `schema/inventory.csv` | **jede gelesene Datei**: Quelle, Archiv, Datei, Art (wsdl/message_xsd/xsd/…), Status (verwendet, eingebunden, ignoriert, duplikat, abweichend, ersetzt), SHA-1, Hinweis |
| `schema/message_coverage.csv` | je Nachricht: XSD vorhanden? Nachrichtenstruktur (JSON) vorhanden? Services, Operationen, im Graphen? |
| `schema/services.csv`, `operations.csv`, `messages.csv` | WSDL-Ebene |
| `schema/fields.csv` | alle Feldvorkommen mit Pfad, Datenelement-Kennung (`de_id`), Status, Format, Muster, Codelisten, min/max, Feldnummer aus JSON, Regelanzahl |
| `schema/data_elements.csv` | Datenelemente je Kennung `de_id` (Varianten, Nachrichten, Codelisten) |
| `schema/json_xsd_alignment.csv` | Zuordnung JSON-Feldnummer ↔ XSD-Pfad/Datenelement-Kennung |
| `codelists/codelists.json`, `codelists_used.csv` | alle Codelisten bzw. die von den Nachrichten genutzten |
| `shacl/shapes.ttl` | SHACL-Shapes (Muster in XSD/XPath-Syntax, standardkonform) |
| `shacl/shapes_python.ttl` | dieselben Shapes mit `re`-kompatiblen Mustern für pyshacl |
| `shacl/rules.csv` | eine Zeile je Regel |
| `matching/terms.csv`, `links.csv`, `message_sections.csv` | Benennungen und alle Verknüpfungen mit Methode, Wert, Status und Beleg |
| `matching/begriffe.json`, `begriffe.md` | Begriffe ↔ Schnittstelle: zugeordnet mit Sicherheit, ohne Gegenstück, Felder ohne Begriff |
| `matching/skos_mappings.ttl` | Benennungen als SKOS mit `exactMatch`/`closeMatch`/`broadMatch` auf die Begriffe |
| `neo4j/*.csv`, `neo4j/load.cypher` | Knoten und Kanten für Neo4j (LOAD CSV) |
| `findings.json`, `stats.json` | Befunde und Kennzahlen |

## Begriffsschicht im gemeinsamen Graphen (`--va-graph shared`)

Ein Begriff, viele Benennungen: Statt Term-Knoten schreibt `kg/concepts.py` Begriffe (Label `Concept` im Export,
in Neo4j `Knowledge:Concept`; Listen wie `altLabels`, `altLabelsEn`, `hiddenLabels`, `origins` werden mit vorhandenen
vereinigt, Einzelwerte nur gesetzt, wenn sie fehlen) und `MEANS`-Kanten von den Schnittstellenelementen.

| Fall | Ergebnis |
|---|---|
| sicherer Treffer (`exact`, `abbreviation`, `compound_equal`) | der vorhandene Begriff; abweichende Benennung → `altLabels`, `nameEn` → `prefLabelEn`/`altLabelsEn`, Schlüssel → `hiddenLabels` |
| kein sicherer Treffer | Schnittstellenbegriff `<doc>:concept:<slug>` (wie va_pipeline), `origins = ['schnittstelle']` |
| Codebedeutung ohne Treffer | kein Begriff (Werte) |
| unscharf (`fuzzy`), Definition (`definition`, `definition_en`) | `EXACT_MATCH {status:'candidate'}` |
| Grundwort ist ein Begriff (`compound_head`) | `BROADER {status:'candidate'}` |
| Benennung enthält Begriff (`contains_concept`) | `RELATED {status:'auto'}` |

Dateien: `matching/concepts.csv`, `matching/means.csv`, `matching/concept_links.csv`; Kennzahlen unter `concept_layer`.
Ein kuratierter Status (`x.curated`) wird beim erneuten Laden nicht überschrieben. Die Brücke nutzt `means.csv` für
`concept_sim`. `queries.cypher` gilt für den eigenen Modus; Abfragen für den gemeinsamen Graphen mit dem ausgewerteten Fachdokument
liefert Kanonik (nicht Teil des offenen Kerns).

## Graphmodell

```
(Service)-[:HAS_OPERATION]->(Operation)-[:RECEIVES]->(Message)-[:HAS_FIELD {root: true}]->(Field)-[:HAS_FIELD]->(Field)
(Field)-[:INSTANCE_OF]->(DataElement)   (Field)-[:OF_TYPE]->(DataType)   (Field)-[:IN_MESSAGE]->(Message)
(Field)-[:USES_CODELIST]->(Codelist)-[:HAS_CODE]->(Code)   (Code)-[:DENOTES]->(Message)
(DataElement|Message|Codelist|Code)-[:HAS_LABEL]->(Term)                      nur --va-graph own
(Term)-[:MATCHES]->(Concept|Section|IdentifierStructure)                       nur --va-graph own
(Term)-[:MENTIONED_IN]->(TextBlock|Section)                                   nur --va-graph own
(DataElement|Message|Service|Codelist|Code)-[:MEANS {status}]->(Concept)        --va-graph shared (concepts.py)
(Service)-[:NAME_CONTAINS {status}]->(Concept)   Name enthält den Begriff nur als Bestandteil (Abkürzung im Servicenamen)
(Service)-[:IN_CONTEXT_OF {status}]->(Concept)   ... und der Begriff ist ein Verfahren/System (Kategorie system/procedure
                                                 oder Benennung …verfahren/…system bzw. Name des Systems)
(Concept)-[:EXACT_MATCH|BROADER|RELATED {status, method, score}]->(Concept)     --va-graph shared: Vorschläge
(Concept)-[:MENTIONED_IN|MATCHES {via:'schnittstelle'}]->(TextBlock|Section)  --va-graph shared
(Codelist)-[:CORRESPONDS_TO]->(DocumentCodelist)   (Message)-[:DESCRIBED_IN]->(Section)
(Section)-[:CONTAINS]->(Section)-[:CONTAINS]->(TextBlock)
```

**Knotenbeschriftung im Neo4j Browser.** Der Browser wählt die Beschriftung nach `captionPrioOrder` (`^name$`, `^title$`,
`^label$`, `…name$`, `…description$`, sonst irgendeine Eigenschaft). Deshalb hat jeder Knoten eine sprechende
Eigenschaft `name`. `GraphBuilder.node` lehnt Knoten ohne `name` ab.

| Label | `name` (Beispiel) |
|---|---|
| Service / Operation | `Ausleihe` / `processHold` |
| Message | `HOLDPL` (Titel in `title`) |
| Field | `Kennung (Leser)`, Wurzel = Nachrichtencode |
| DataElement / Term / Concept / Concept | deutsche Benennung, z. B. `Leser` |
| DataType | Typ aus der Annotation `type` (Feld `elementType`), z. B. `Reader_GroupType_02` |
| Codelist / Code | `B0101 Medienart` / `01 Buch` |
| Section / TextBlock | `4.2.1 Vormerkung anlegen` / `Kap. 4.2.1 Abs. 1, S. 12` |

Alle Verknüpfungen tragen `method`, `score`, `status` (`auto` | `candidate`) und `evidence`. Die Knoten des Dokuments
tragen `docling_refs`; damit lassen sie sich an die `DocumentPart`-Knoten aus dem Docling-Import anbinden (siehe Ende
von `load.cypher`). Beispielabfragen stehen in `queries.cypher`.

Neo4j laden: CSVs nach `<NEO4J_HOME>/import/kg/` kopieren und `cypher-shell -f out/neo4j/load.cypher` ausführen, oder
direkt mit `--neo4j-uri` (braucht den Treiber: `pip install "kanonik-core[neo4j]"`).

## SHACL

Abbildung XML → RDF: Gruppen werden Ressourcen vom Typ `if:<elementType>`, Kindelemente werden Eigenschaften
`if:<xmlName>`, Blätter werden typisierte Literale. Das Ziel der Prüfung ist nur die Nachrichtenwurzel
(`sh:targetClass if:<Nachricht>`). Gruppen werden über `sh:node` der passenden Shape geprüft. Je Typ (`elementType`)
gibt es eine Shape. Hat derselbe Typ in verschiedenen Nachrichten eine andere Struktur oder andere Codelisten, gibt es
eine Variante (`__v2`).

Abgebildet werden: Kardinalität (min/maxOccurs), Datentyp, Länge, Muster (XSD-Pattern), Basisregel `ie:alpha`,
Wertebereich, Wertelisten (XSD-Enumeration, sonst die Codes einer Codeliste mit veröffentlichten Werten) und
`sh:closed`. Als Annotation (Präfix `anno:`, Namensraum aus der Domäne) kommen dazu: `anno:id`, `anno:status`,
`anno:format`, `anno:pcre` und `anno:list`.

Für **bedingte Felder (Status D)** gibt es nur einen Hinweis und keine Regel: Die Bedingung steht nicht im Schema.
Ebenso bekommen Codelisten, deren Werte nur extern veröffentlicht sind, einen Hinweis statt `sh:in`.

## Begriffsabgleich

- **Normalisierung**: ein eigener, leichter Stemmer, der nur Flexionsendungen entfernt. Snowball fasst Begriffe
  zusammen, die verschieden sind: *Besteller* und *Bestellung*, *Sicherheit* und *sich*, *Ausleihe* und *Ausleiher*.
- **Komposita**: werden gegen das Vokabular aus Dokument bzw. Glossar, Datenelementen und Codelisten zerlegt. Im Text
  zählt nur das Grundwort: *Ausleihzweigstelle* ist eine *Zweigstelle*, aber kein Beleg für *Ausleihe*.
- **Abkürzungen** aus dem Abkürzungsverzeichnis werden im Text durch ihre Langform ergänzt (*FL* → *Fernleihe*). Ein
  Treffer zählt nur, wenn die Langform ganz verwendet wird.
- **Generische Benennungen** (ein Wort, häufig oder höchstens 4 Zeichen: *Art*, *Code*, *Name*) werden nur als
  Kandidaten geführt.
- **Methoden**: `exact`, `abbreviation`, `compound_equal`, `contains_concept` (alle `auto`); `fuzzy` (Zeichen-n-Gramme +
  Levenshtein, Kandidat); `phrase` und `phrase_abbr` (`auto`); `proximity*` und `phrase_compound` (Kandidaten);
  BM25-Rangfolge Nachricht → Kapitel, global und innerhalb von `--scope` (Kandidaten). Bewertung je Methode:
  `matching.METHOD_SCORE`.
- **Codelisten**: Namen und Codebedeutungen der genutzten Listen werden zu Begriffen. Codelisten des Dokuments werden
  über Codeüberschneidung und Ähnlichkeit der Bedeutungen offiziellen Listen zugeordnet. Codelistenwerte gehen als
  `sh:in` in die Shapes ein.

## Grenzen

- Die Regeln für bedingte Felder fehlen; dafür braucht es die Beschreibung der Bedingungen (z. B. ein
  Implementierungshandbuch).
- Extern veröffentlichte Codelisten ohne Werte lassen `sh:in` leer.
- Die Zuordnung Nachricht → Kapitel ist eine Rangfolge über Text und muss fachlich bestätigt werden.
- Embeddings sind nicht eingebaut. `Matcher.match_concepts` ist die Stelle, an der man sie ergänzen würde.

## Zusammenspiel mit va_pipeline

- **Eingabe**: `--va` zeigt auf den Ausgabeordner von va_pipeline (`preprocess.py` + `glossary.py`). Die IDs
  (`<doc>:sec:…`, `…:blk:texts-…`, `…:concept:…`) sind in beiden Projekten identisch.
- **`--va-graph shared`**: keine eigene Kopie der Dokumentknoten, sondern dieselben Knoten wie `va_pipeline/load_neo4j.py`.
  Gemerged wird über `DocumentPart.id` bzw. `Knowledge.id`; die Labels `Section`, `TextBlock`, `Concept`,
  `DocumentCodelist`, `IdentifierStructure` kommen zusätzlich dazu. Vorhandene Eigenschaften werden nicht überschrieben
  (`coalesce`). Standard bleibt `own`.
- **`kanonik-kg bridge`**: schlägt `(:Activity|:Event)-[:REALIZED_BY {status:'candidate'}]->(:Message)` vor, aus
  Titelähnlichkeit, gemeinsamen Begriffen (IDF-gewichtet) und `DESCRIBED_IN`-Rang. Ergebnis `out/bridge/realized_by.csv`
  und `bridge.cypher`.
- Abfragen über beide Graphen: in Kanonik (nicht Teil des offenen Kerns).
