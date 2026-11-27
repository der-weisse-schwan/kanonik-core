# Kanonik Core (Deutsch)

Offener Kern von Kanonik (Distribution `kanonik-core`, Lizenz Apache-2.0, siehe `LICENSE`). Ohne
Fachkonzept und ohne Sprachmodell; gleiche Eingaben, gleiches Ergebnis.

- **BPMN ↔ Code prüfen** (`bpmn_code/`): vorhandene BPMN/DMN-Modelle und Java-Code gegeneinander – Start ohne Modell,
  Job ohne Worker, Worker ohne Job, Nachricht ohne Sender, Platzhalter, abweichende Variablen und Benennungen, DMN,
  feste Daten. Schnellstart: `bpmn_code/README.md`.
- **Begriffe ↔ Schnittstelle** (`kg/`): WSDL/XSD, OpenAPI, AsyncAPI und JSON Schema als Graph mit SHACL; Felder einem
  Glossar (CSV, YAML, JSON) zuordnen. Details: `kg/README.md`.
- **Einlesen** (`quellcode/`, `bpmn_code/quelle.py`): Java-Code mit Aufrufgraph, OpenAPI/AsyncAPI aus dem Code,
  BPMN/DMN mit Unterprozessen und Aufrufen.
- **Gemeinsame Bausteine** (`kanonik/`): Pfade, Domänen (`domain.yaml`), Konfiguration, Texte, Annahmen
  (`python -m kanonik.annahmen`), Herkunft im Code. `kanonik` ist ein Namespace-Paket: die geschlossene Distribution
  `kanonik` ergänzt weitere Module im selben Namensraum; der Kern hängt nicht von ihr ab.

```bash
pip install ./core            # bzw. im Projektordner: uv sync
kanonik-pruefen --help
kanonik-kg run --help
pytest kg/tests quellcode/tests bpmn_code/tests
```

Version und Änderungen: `CHANGELOG.md`. Fremdlizenzen: `NOTICE`. English: `README.md`.
