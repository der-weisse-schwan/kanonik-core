# Offener Kern: BPMN ↔ Code prüfen, Begriffe ↔ Schnittstelle

Was Kanonik ohne Fachkonzept und ohne Sprachmodell kann – der offene Kern (Kanonik Core). Gleiche Eingaben, gleiches
Ergebnis.

## Ein Befehl

```bash
kanonik-pruefen --repo ../mein-projekt [--sprache de] [--dienst bestellung=order-service …] [--streng]
```

liest Java-Code und alle BPMN/DMN-Dateien des Repositorys (ohne `target/`, `build/`, `node_modules/` …) und schreibt
`kanonik-befunde/befunde.md` (Englisch, mit `--sprache de` Deutsch) und `befunde.json`.

## In fünf Schritten

Einzeln, z. B. für Schnittstellen und Glossar (im Wurzelordner des Kerns, nach `pip install .` auch als Befehle
`kanonik-pruefen` und `kanonik-kg`):

```bash
# 1. Java-Code lesen (ohne Domäne: Repository und Dienste angeben) -> java.json, aufrufe.json
python quellcode/java_leser.py --repo ../mein-projekt --dienst bestellung=order-service --dienst zahlung=payment-service --out out/java.json

# 2. vorhandenes BPMN lesen -> bpmn_quelle.json
python bpmn_code/quelle.py --dateien ../mein-projekt/order-service/src/main/resources/*.bpmn --out out/bpmn_quelle.json

# 3. BPMN ↔ Code prüfen -> out/pruefung/befunde.json, befunde.md, befunde.sarif (SARIF 2.1.0; --github: Anmerkungen in GitHub Actions)
python bpmn_code/pruefen.py --bpmn-quelle out/bpmn_quelle.json --java out/java.json --out out/pruefung

# 4. Schnittstellen aus dem Code (OpenAPI, AsyncAPI) -> out/openapi.yaml, out/asyncapi.yaml
python quellcode/schnittstellen_aus_code.py --java out/java.json --out out

# 5. Begriffe ↔ Schnittstelle (Glossar als CSV, YAML oder JSON) -> out/kg/matching/begriffe.json, begriffe.md
cd kg && python -m kg.cli run --api ../out/openapi.yaml ../out/asyncapi.yaml --glossar ../glossar.csv --out ../out/kg
```

Mit einer Domäne (`--domain <name>`) gelten die Pfade der Domäne (`out/code/…`), Schritt 1 liest Repository und
Dienste aus `input/inputs.json`. Statt Schritt 4 auch vorhandene Beschreibungen (`--api openapi.yaml`) oder WSDL/XSD
(`--wsdl`, `--messages`, `--codelists`).

## Regeln BPMN ↔ Code

| Regel | Befund |
|---|---|
| start_ohne_modell | der Code startet eine Prozess-ID, die kein Modell trägt |
| job_ohne_worker | ein Task nennt einen Job-Typ, den kein Worker im Code bearbeitet (nur wenn der Code Worker hat) |
| worker_ohne_job | ein Worker bearbeitet einen Job-Typ, den kein Modell nennt |
| nachricht_ohne_sender | das Modell wartet auf eine Nachricht, die kein Dienst verschickt |
| platzhalter | Schritt ohne Fachlogik (Job-Typ noop, Worker ohne Wirkung, Anmerkung „does nothing“, „todo“ …) bzw. Verzweigung mit fester Bedingung |
| variable_abweichend | Prozessvariable gelesen, aber unter diesem Namen nie geschrieben (Schreibfehler) |
| benennung_abweichend | der Task heißt anders als die Nachricht, die sein Worker sendet |
| feste_daten | REST-Endpunkt nutzt seine Eingaben nicht und verschickt feste Werte |
| entscheidung_ohne_dmn | ein Business Rule Task ruft eine Entscheidung auf, die keine DMN-Datei des Repositorys enthält |
| dmn_ohne_aufruf | eine Entscheidung ruft weder ein Modell noch der Code (`.decisionId("…")`) noch eine andere Entscheidung auf |
| modell_unlesbar | eine BPMN-/DMN-Datei ist kein gültiges XML (Befunde zu Fehlendem bleiben dann aus, sie könnten in dieser Datei stehen) |

DMN-Eingaben zählen als gelesene Prozessvariablen (Schreibfehler → `variable_abweichend`), das Ergebnis eines Business
Rule Task als geschriebene. Worker: Spring `@JobWorker`/`@ZeebeWorker` (ohne `type` gilt der Methodenname,
`enabled = false` zählt nicht), Java-Client `.jobType("…")`, Camunda 7 (Delegate, External Task) und Worker in Go, C#,
Node und Python (nur der Job-Typ). Camunda 7: ein Delegate mit Bean- und Klassenname zählt einmal (genutzt über
einen der Namen), `camunda:expression="${bean.methode(…)}"` und Listener mit `class`/`delegateExpression` zählen als Nutzung. Job-Typen des Modells: Tasks und Execution-/Task-Listener; Connectoren (Element-Vorlage
bzw. `io.camunda:…`, Annahme `abgleich.connector_muster`) brauchen keinen Worker. Ohne Code im Repository (Vorlagen)
meldet die Prüfung keine fehlenden Sender.

Beispiele mit eingebauten Fehlern (`examples/`, erwartete Berichte in `expected/`, geprüft von `tests/test_beispiele.py`):
Kreditantrag (DMN, Worker in Java und Go, Connector, Listener – vier Fehler), Bestellung (alle Regeln – neun),
Urlaubsantrag (Camunda 7 – drei Fehler, vier Befunde). Camunda-7-Listener (Klasse mit `notify`) erfüllen Listener im
Modell; ohne Modell sind sie kein Befund, weil sie oft per Plugin im Code registriert werden. Variablen, die sich nur in
Groß- und Kleinschreibung unterscheiden (`mitarbeiterID`/`mitarbeiterId`), meldet `variable_abweichend`.

**Messung (26.11.2026)** an den öffentlichen Beispielen camunda-8-examples und camunda-8-tutorials: 3 Befunde, alle
echt (Job ohne Worker, leerer Worker), keine Fehlalarme; 36 von 37 eingebauten Fehlern (Job-Typ umbenannt, Worker
abgeschaltet, Prozessstart umbenannt, Nachricht umbenannt) gefunden – der übrige betraf einen Job-Typ, der erst zur
Laufzeit feststeht (`type="=variable"`).

**Camunda 7** (camunda-bpm-examples, 41 Projekte mit Modell): vorher rund 20 Fehlalarme (Bean-/Klassenname, Ausdrücke,
Listener, Prozess-Id aus Abfrage), jetzt 6 Befunde, alle echt (leere Delegates); 18 von 18 eingebauten Fehlern gefunden.
**Marketplace-Blueprints** mit eigenem Code (6 Repositorys, Stand 26.11.2026): 7 Befunde, alle echt – darunter Worker,
deren Job-Typ in keinem Modell steht, und zwei Dateien mit ungültigem XML (`\"` im Attribut), die sich nicht deployen
lassen; 5 von 6 wirksamen eingebauten Fehlern gefunden (der übrige: Prozessstart in das unlesbare Modell).

Am Beispiel flowing-retail (Bernd Rücker) findet die Prüfung ohne Fachkonzept sieben Befunde, darunter die Variable
`remaimingAmount` und zwei noop-Platzhalter.

## Begriffe ↔ Schnittstelle

Glossar mit Spalten `Begriff;Englisch;Synonyme;Abkürzungen;Definition` (auch englische Spaltennamen; Listen in einer Zelle
mit `|`). Der Abgleich ordnet jedem Begriff die Benennungen und Felder der Schnittstelle zu – gleich, Abkürzung,
gleiches Kompositum, Wortnähe – mit Verfahren, Bewertung und Sicherheit (sicher, wahrscheinlich, unsicher). Dazu
Begriffe ohne Gegenstück und Benennungen der Schnittstelle ohne Begriff. Zusätzlich SHACL-Formen der Nachrichten
(`shacl/`) und ein Graph zum Laden in Neo4j (`neo4j/load.cypher`).

## Annahmen

Schwellen und Wortlisten (z. B. welche Job-Typen Platzhalter sind) stehen in `kanonik.annahmen` (`python -m kanonik.annahmen`); eine Domäne setzt
abweichende Werte in `configuration/annahmen.yaml`. `python -m kanonik.annahmen` zeigt alle mit Wert und Quelle.

## Was der offene Kern nicht enthält

Fachkonzept auswerten (Anforderungen, Regeln, Begriffe mit Beleg), abgeleitetes BPMN, Abgleich mit dem Fachkonzept
(Regelwerte, Domänenmodell, Nachrichtentabelle, Traceability), Kuration mit Entscheidungen, ArchiMate, Domänenmodell,
Code-Generierung und die Oberfläche.

## Tests

`bpmn_code/tests/test_offener_kern.py` nutzt jede Funktion am erfundenen Beispiel `examples/bestellung`.
Alle Tests laufen ohne Netz, ohne Sprachmodell und ohne Neo4j (`pytest` im Wurzelordner des Kerns).
