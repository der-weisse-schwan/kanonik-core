# Kanonik Core

[![PyPI](https://img.shields.io/pypi/v/kanonik-core)](https://pypi.org/project/kanonik-core/)
[![Python](https://img.shields.io/pypi/pyversions/kanonik-core)](https://pypi.org/project/kanonik-core/)
[![CI](https://github.com/der-weisse-schwan/kanonik-core/actions/workflows/ci.yml/badge.svg)](https://github.com/der-weisse-schwan/kanonik-core/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/der-weisse-schwan/kanonik-core/blob/main/LICENSE)

**Findet die Stellen, an denen BPMN-Modelle und Code nicht mehr zusammenpassen – bevor es der Betrieb tut.**

Ein Job-Typ mit Schreibfehler. Ein Worker, der abgeschaltet und nie wieder eingeschaltet wurde. Eine Entscheidungstabelle,
die der Prozess aufruft, die aber niemand deployt hat. Eine Prozessvariable, die in einer Klasse `mitarbeiterID` heißt
und in der anderen `mitarbeiterId`. Nichts davon bricht den Build, die Unit-Tests laufen meist durch, und BPMN-XML liest
im Review kaum jemand. Im Betrieb bleibt die Instanz einfach stehen.

Kanonik Core liest das Repository – BPMN, DMN und Code – und listet jede solche Abweichung mit Datei und Stelle. Es läuft
lokal oder in der CI, braucht keinen Zugang zu einem Camunda-Cluster, nutzt keine KI und schickt keine Daten weg.
Gleiche Eingaben, gleiches Ergebnis.

## In 30 Sekunden

```bash
pip install kanonik-core
git clone https://github.com/der-weisse-schwan/kanonik-core && cd kanonik-core   # für die Beispiele
kanonik-pruefen --repo examples/kreditantrag --sprache de
```

Ergebnis (Auszug): vier Befunde – *Job ohne Worker* (`notify-customer`: der Java-Worker ist mit `enabled = false`
abgeschaltet, Instanzen bleiben stehen), *Variable anders geschrieben* (die DMN-Eingabe liest `antragsBetrag`, der Code
schreibt `antragBetrag`), *Entscheidung fehlt* (`konditionen` steht in keiner DMN-Datei), *Entscheidung ohne Aufruf*
(`sonderfall`). Vollständiger Bericht (englisch): [examples/kreditantrag/expected/findings.md](examples/kreditantrag/expected/findings.md).

## Was es findet

| Befund | Beispiel | Im Betrieb |
|---|---|---|
| **Job ohne Worker** | das Modell erwartet `ship-goods`, kein Worker bearbeitet ihn (bzw. er ist abgeschaltet) | Instanzen bleiben stehen |
| **Worker ohne Modell** | ein Worker für `refund-payment`, den kein Modell nutzt | toter Code – oder ein Schreibfehler auf einer Seite |
| **Prozessstart ohne Modell** | der Code startet `bestellung-v2`, das Modell heißt `bestellung` | jeder Start scheitert |
| **Nachricht ohne Sender** | der Prozess wartet auf `PaymentReceived`, niemand sendet sie | Instanzen warten für immer |
| **Variable anders geschrieben** | `remaimingAmount` gelesen, `remainingAmount` geschrieben (auch `ID` gegen `Id`) | der Wert kommt nicht an |
| **Entscheidung fehlt** | ein Business Rule Task ruft eine Entscheidung, die in keiner DMN-Datei steht | der Schritt scheitert |
| **Entscheidung ohne Aufruf** | eine Entscheidung, die nichts aufruft | veraltete Regel – oder ein vergessener Aufruf |
| **Platzhalter statt Fachlogik** | ein leerer Worker, ein Gateway, das immer gleich entscheidet | Ergebnisse fehlen still |
| **Benennung abweichend** | der Task „Send receipt“ sendet die Nachricht `InvoiceSent` | Modell und Code meinen Verschiedenes |
| **Feste Daten** | ein REST-Endpunkt, der seine Eingaben nicht nutzt | jeder Aufruf schickt dieselben Werte |
| **Modell nicht lesbar** | eine BPMN-/DMN-Datei ist kein gültiges XML | lässt sich nicht deployen |

Gemessen an öffentlichen Projekten (camunda-8-examples, camunda-bpm-examples, Blueprints des Camunda Marketplace mit
Code): jeder Befund ein echter Fehler, keine Fehlalarme; absichtlich eingebaute Fehler fast alle gefunden
([Einzelheiten](bpmn_code/README.md)).

## Am eigenen Projekt

```bash
pip install kanonik-core                                 # Python 3.10 oder neuer
kanonik-pruefen --repo pfad/zum-projekt --sprache de     # Bericht: ./kanonik-befunde/befunde.md (und befunde.json)
```

Optionen: `--out <Ordner>`, `--dienst name=pfad` (mehrfach) bei mehreren Diensten in einem Repository, `--streng`
für Rückgabewert 1 bei Befunden (CI). Im Ordner `kanonik-befunde/` stehen `befunde.md`, `befunde.json` und
`befunde.sarif` (SARIF 2.1.0 für Code Scanning und IDEs).

## In der CI (GitHub Actions)

```yaml
- uses: actions/checkout@v5
- uses: der-weisse-schwan/kanonik-core@v0.4.4
  with:
    language: de          # Bericht und Anmerkungen auf Deutsch
    fail-on: error        # error (scheitert zur Laufzeit) | warning (jeder Befund) | never
```

Jeder Befund erscheint als Anmerkung im Pull Request – am BPMN-Element bzw. an der Java-Methode –, der Bericht in der
Zusammenfassung des Jobs und als Artefakt. Alle Eingaben: englisches [README](README.md#use-it-in-ci).

## Beispiele

Vier erfundene Projekte mit eingebauten Fehlern, jedes in Sekunden geprüft ([Übersicht](examples/README.md)):
Kreditantrag (Camunda 8, DMN, Worker in Java und Go), Bestellung (Camunda 8, Microservices – alle Regeln), Urlaubsantrag
(Camunda 7, Spring-Delegates), Bibliotheks-Schnittstelle (WSDL/XSD und Glossar).

## Das zweite Werkzeug: Glossar ↔ Schnittstelle

`kanonik-kg` liest Schnittstellen (WSDL/XSD, OpenAPI, AsyncAPI, JSON Schema) und ein Glossar (CSV, YAML, JSON) und zeigt,
welche Begriffe die Schnittstelle wirklich enthält, welche fehlen und welche Felder keinen vereinbarten Begriff haben –
dazu die Schnittstelle als Graph mit SHACL-Regeln (Bericht auf Deutsch mit `--sprache de`). Direkt nach Neo4j laden (`--neo4j-uri`) braucht den Treiber:
`pip install "kanonik-core[neo4j]"`. Beispiel und Bericht: [examples/bibliothek-schnittstelle](examples/bibliothek-schnittstelle/),
Einzelheiten: [kg/README.md](kg/README.md).

## Grenzen

- Der Code wird als Text gelesen, nicht übersetzt. Job-Typen, die erst zur Laufzeit feststehen (`type="=variable"`),
  lassen sich nicht prüfen.
- Worker in anderen Sprachen als Java werden nur an ihrem Job-Typ erkannt.

## Mehr

- Technische Referenz: [bpmn_code/README.md](bpmn_code/README.md) (Regeln, Leser, Messung), [kg/README.md](kg/README.md)
- [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [NOTICE](NOTICE)
- Kanonik Core ist der offene Teil von [Kanonik](https://kanonik.eu); Kanonik prüft Modelle, Code und Schnittstellen
  zusätzlich gegen das Fachkonzept selbst.

Lizenz: Apache-2.0 ([LICENSE](LICENSE)).
