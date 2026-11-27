# Änderungen – Kanonik Core (kanonik-core)

Eigene Versionsnummer nach SemVer, unabhängig von Kanonik (kanonik hängt von einer festen Version ab:
`kanonik-core==x.y.z` im pyproject.toml des Projektordners).

| Version | Änderung |
|---|---|
| 0.2.3 | Windows: Befehle brachen mit `UnicodeEncodeError` ab, wenn die Ausgabe umgeleitet wird (Pipe, Datei, CI, Tests – Zeichensatz cp1252, z. B. bei „↔“); neues Modul `kanonik.konsole`, alle sieben Befehle schreiben UTF-8; Test mit cp1252. Kommentare ohne Verweise auf den geschlossenen Teil (Kanonik 0.65.153/154) |
| 0.2.2 | Bereit für das eigene Repository: amtlicher Lizenztext (Apache-2.0), Lizenzbericht in `NOTICE`, englischer Einstieg (`README.md`, deutsch `README.de.md`), `CONTRIBUTING.md` (DCO), `SECURITY.md`, `.gitignore`, CI für Python 3.10–3.13, pytest-Einstellungen; erfundenes WSDL/XSD-Archiv (Bibliothek) mit Tests; `kanonik-pruefen --streng` (Rückgabewert 1 bei Befunden); Projektwurzel auch, wenn der Kern außerhalb liegt (Einstiegspunkt `kanonik.projekt`); Testhilfe für `rstr` 4 (Kanonik 0.65.146) |
| 0.2.1 | BPMN ↔ Code: Camunda 7 ohne Fehlalarme (Delegate mit Bean- und Klassenname, `camunda:expression` mit Bean, Listener mit `class`/`delegateExpression`, Prozess-Id aus Parameter bzw. Abfrage, `createProcessInstanceByKey`, `evaluateDecisionTableByKey`); je Worker-Klasse ein Befund; neue Regel `modell_unlesbar` statt Abbruch bei ungültigem XML (Kanonik 0.65.145) |
| 0.2.0 | BPMN ↔ Code: Worker ohne type (Methodenname), abgeschaltete Worker, Java-Client, Worker in Go/C#/Node/Python, lokale Konstanten, Listener, Connectoren (Annahme `abgleich.connector_muster`); DMN lesen (Eingabevariablen, benötigte Entscheidungen) und prüfen (`entscheidung_ohne_dmn`, `dmn_ohne_aufruf`, DMN-Eingaben in `variable_abweichend`); Beispiel `kredit` mit DMN (Kanonik 0.65.144) |
| 0.1.0 | Erste eigene Distribution (Kanonik 0.65.136): kg (vorher kanonik-kg 0.1.0), quellcode, bpmn_code mit quelle.py und pruefen.py, kanonik.{paths, domain, config, texte, allgemein, annahmen, code_quelle} als Teil des Namespace-Pakets kanonik; Befehle kanonik-kg und kanonik-pruefen; Lizenzköpfe (SPDX), LICENSE und NOTICE mit Platzhalter für EUPL-1.2 |
