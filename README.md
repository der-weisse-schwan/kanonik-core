# Kanonik Core

Checks that your **BPMN models, your code and your interface glossary still fit together** – deterministic, without
an LLM, runnable in CI. Same input, same result.

Kanonik Core is the open part of Kanonik (Apache-2.0, see `LICENSE`). The closed part goes further and checks models,
code and interfaces against the business specification itself.

## What it finds

**BPMN ↔ code** (`bpmn_code/`, Camunda 8 and Camunda 7, Java plus job types in Go, C#, Node and Python):

| Rule | Finding |
|---|---|
| `start_ohne_modell` | code starts a process that no model in the repository defines |
| `job_ohne_worker` / `worker_ohne_job` | a service task's job type has no worker – or a worker handles a job type no model uses |
| `nachricht_ohne_sender` | a model waits for a message that no service sends |
| `platzhalter` | a step does nothing (empty worker, placeholder annotation, constant condition) |
| `variable_abweichend` | a process variable is read but never written under that name (typo) |
| `benennung_abweichend` | a task is named differently from the message its worker sends |
| `feste_daten` | a REST endpoint ignores its input and sends fixed values |
| `entscheidung_ohne_dmn` / `dmn_ohne_aufruf` | a business rule task calls a decision that does not exist – or a decision nobody calls |
| `modell_unlesbar` | a BPMN/DMN file is not valid XML (cannot be deployed) |

Measured on public examples (camunda-8-examples, camunda-bpm-examples, Camunda Marketplace blueprints with code):
16 of 16 findings were real, no false alarms; planted defects found: 36/37, 18/18, 5/6 (details:
`bpmn_code/README.md`).

**Glossary ↔ interface** (`kg/`): reads WSDL/XSD, OpenAPI, AsyncAPI and JSON Schema, builds a graph with SHACL shapes,
and maps fields to the terms of your glossary (CSV, YAML or JSON) – with method, score and confidence, terms without
counterpart, fields without term.

**Readers** (`quellcode/`, `bpmn_code/quelle.py`): Java code with call graph, OpenAPI/AsyncAPI derived from code,
BPMN/DMN with sub-processes, call activities, listeners and decisions.

## Quick start

```bash
pip install .                       # Python 3.10+
python quellcode/java_leser.py --repo ../my-project --dienst order=order-service --out out/java.json
python bpmn_code/quelle.py --dateien ../my-project/order-service/src/main/resources/*.bpmn --out out/bpmn.json
kanonik-pruefen --bpmn-quelle out/bpmn.json --java out/java.json --out out/check    # befunde.json, befunde.md
kanonik-kg run --api openapi.yaml --glossar glossary.csv --out out/kg              # matching/begriffe.json
```

With `--streng` the exit code is 1 when there are findings, so the check can gate a pull request. Each finding has a
stable key (`schluessel`) to compare runs, and a German and an English title and description.

Tests (all examples are fictitious: a credit application with DMN, a library with WSDL/XSD):

```bash
pip install -e ".[test]"
pytest
```

## Notes

- Identifiers, rule names and most documentation are German; findings carry English texts as well (`titel_en`,
  `beschreibung_en`). Translating the documentation is welcome.
- Assumptions such as placeholder patterns or connector types are configurable: `python -m kanonik.annahmen`.
- `kanonik` is a namespace package; the closed distribution adds further modules to it. Kanonik Core does not depend
  on it.

Changes: `CHANGELOG.md`. Third-party licenses: `NOTICE`. Contributing: `CONTRIBUTING.md`. Security: `SECURITY.md`.
German overview: `README.de.md`.
