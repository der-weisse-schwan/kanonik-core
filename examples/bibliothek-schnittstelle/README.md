# Example: library interface ↔ glossary

A library offers two SOAP services (loans and returns; reminders) described by WSDL/XSD with code lists. The business
side keeps a glossary. Which glossary terms does the interface really contain – and which interface fields have no
agreed term?

## Run

```bash
kanonik-kg run --wsdl examples/bibliothek-schnittstelle/dienste \
               --codelists examples/bibliothek-schnittstelle/codelisten \
               --glossar examples/bibliothek-schnittstelle/glossar.csv --out out/bibliothek
```

Report: `out/bibliothek/matching/begriffe.md`; expected: [expected/glossary.md](expected/glossary.md) (German for now).
Besides the report the run writes the interface as a graph with SHACL shapes (`out/bibliothek/shacl`, `neo4j/`).

## What the report shows

- 7 of 9 terms found in the interface, with method and confidence (exact, contains term …)
- terms without counterpart: *Leser* (reader), *Vormerkung* (reservation) – the interface has no reservation at all
- fields without term: e.g. *Mahnstufe* (reminder level), *Zustand* (condition) – candidates for the glossary

The glossary is a simple CSV (`Begriff;Englisch;Synonyme;Abkürzungen;Definition`); YAML and JSON work too.
