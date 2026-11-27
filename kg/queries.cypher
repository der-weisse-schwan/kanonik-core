// Beispielabfragen für den kg-Graphen im eigenen Modus (--va-graph own, mit Term-Knoten).
// Im gemeinsamen Graphen (--va-graph shared) gibt es keine Term-Knoten: siehe queries_kombiniert.cypher (MEANS).
// Parameter (cypher-shell :param bzw. Neo4j Browser :param): service, nachricht, kapitel, begriff, codeliste.

// 1) Operationen des Fokus-Service mit Nachricht und bester Stelle im Kapitel (--scope)
MATCH (s:Service {name: $service})-[:HAS_OPERATION]->(o)-[:RECEIVES]->(m:Message)
OPTIONAL MATCH (m)-[d:DESCRIBED_IN {method: 'bm25_scope'}]->(sec:Section)
WHERE d.rank = 1
RETURN o.name, m.id, m.short, m.title, sec.number, sec.title
ORDER BY o.name;

// 2) Felder einer Nachricht mit VA-Begriff (Glossar/Abkürzungsverzeichnis)
MATCH (m:Message {id: $nachricht})<-[:IN_MESSAGE]-(f:Field)-[:INSTANCE_OF]->(de:DataElement)
MATCH (de)-[:HAS_LABEL]->(t:Term)-[x:MATCHES]->(c:Concept)
WHERE x.status = 'auto'
RETURN f.path, f.status, t.label, x.method, x.relation, c.prefLabel, c.definition
ORDER BY f.path;

// 3) Welche Kapitel (unter $kapitel) erwähnen Datenelemente einer Nachricht? (nur wörtliche Treffer)
MATCH (m:Message {id: $nachricht})<-[:IN_MESSAGE]-(:Field)-[:INSTANCE_OF]->(:DataElement)-[:HAS_LABEL]->(t:Term)
MATCH (t)-[x:MENTIONED_IN]->(b:TextBlock)<-[:CONTAINS]-(sec:Section)
WHERE x.status = 'auto' AND (sec.number = $kapitel OR sec.number STARTS WITH $kapitel + '.')
RETURN sec.number, sec.title, collect(DISTINCT t.label) AS begriffe, count(DISTINCT b) AS absaetze
ORDER BY sec.number;

// 4) Belegstellen (Absatz + Zitat) für einen Begriff
MATCH (t:Term {label: $begriff})-[x:MENTIONED_IN]->(b:TextBlock)
RETURN b.citation, x.method, x.status, x.evidence
ORDER BY b.citation;

// 5) Codelisten der Fokus-Nachrichten: mit Werten oder nur extern veröffentlicht?
MATCH (:Service {name: $service})-[:HAS_OPERATION]->()-[:RECEIVES]->(m:Message)
MATCH (m)<-[:IN_MESSAGE]-(f:Field)-[:USES_CODELIST]->(cl:Codelist)
RETURN cl.id, cl.name, cl.external, cl.codeCount, collect(DISTINCT m.id) AS nachrichten
ORDER BY cl.external, cl.id;

// 6) Bedingte Felder (Status D) je Nachricht – hier fehlen fachliche Regeln
MATCH (:Service {name: $service})-[:HAS_OPERATION]->()-[:RECEIVES]->(m:Message)
MATCH (m)<-[:IN_MESSAGE]-(f:Field {status: 'D'})
RETURN m.id, m.title, count(f) AS bedingte_felder
ORDER BY bedingte_felder DESC;

// 7) Nachrichtenbaum einer Nachricht (Pfad bis Tiefe 3)
MATCH (m:Message {id: $nachricht})-[:HAS_FIELD {root: true}]->(r:Field)
MATCH p = (r)-[:HAS_FIELD*1..3]->(f:Field)
RETURN [n IN nodes(p) | n.nameDe] AS pfad, f.status, f.format, f.codelists;

// 8) Code einer Nachricht in der Codeliste der Nachrichtentypen (--nachrichtentyp-codeliste) und die beschriebene Nachricht
MATCH (c:Code {id: $codeliste + ':' + $nachricht})-[:DENOTES]->(m:Message)
RETURN c.meaning, m.id, m.title;

// 9) Herkunft: aus welchem Archiv/welcher Datei stammen Services und Nachrichten?
MATCH (s:Service)-[:HAS_OPERATION]->(:Operation)-[:RECEIVES]->(m:Message)
RETURN s.name, s.sourceArchive, s.wsdlFile, collect(DISTINCT m.id + ' (' + m.xsdFile + ')') AS nachrichten
ORDER BY s.name;
