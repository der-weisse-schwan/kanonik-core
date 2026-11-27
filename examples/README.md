# Examples

Four small, fictitious projects with deliberately planted defects. Each one runs in seconds and shows what Kanonik Core
finds and how the report reads. All names, data and code are invented.

| Example | Stack | What it shows | Planted defects |
|---|---|---|---|
| [kreditantrag](kreditantrag/) – credit application | Camunda 8, DMN, Spring Boot (Java) and Go workers, connector, listener | decisions (DMN) checked against process and code | 4 |
| [bestellung](bestellung/) – online order | Camunda 8, Spring Boot microservices, messages, REST | the full range of checks on one process | 9 |
| [urlaubsantrag](urlaubsantrag/) – leave request | Camunda 7, Spring Boot delegates, bean expressions, listener | Camunda 7 support | 4 (from 3 mistakes) |
| [bibliothek-schnittstelle](bibliothek-schnittstelle/) – library interface | WSDL/XSD, code lists, glossary | which glossary terms the interface really contains | – |

Run an example from the repository root:

```bash
kanonik-pruefen --repo examples/kreditantrag            # report in ./kanonik-befunde/befunde.md
```

Each example has its expected report in `expected/`. The tests regenerate it and compare (`python examples/aktualisieren.py --check`).
