# BPMN ↔ code: findings

4 findings · 1 process and 3 decisions in the models · 2 classes in the code

| Rule | Findings | What happens in production |
|---|---|---|
| Job without worker (`job_ohne_worker`) | 1 | Instances get stuck at this step. |
| Variable name mismatch (`variable_abweichend`) | 1 | The value never arrives; decisions work with empty data. |
| Decision missing (`entscheidung_ohne_dmn`) | 1 | The business rule task fails at runtime. |
| Decision never called (`dmn_ohne_aufruf`) | 1 | Outdated rule – or a call is missing. |

## Job without worker (`job_ohne_worker`)

- **B03 Job notify-customer has no worker** (missing, fix in: code)  
  'Kunden benachrichtigen' (src/main/resources/kreditantrag.bpmn) expects a worker for the job type notify-customer; no code handles it – the process stops at this point. A worker for it is disabled (enabled = false): KreditWorker.notifyCustomer.
  - Evidence: `src/main/resources/kreditantrag.bpmn: Benachrichtigen`
  - Evidence: `src/main/java/de/beispiel/kredit/KreditWorker.java: KreditWorker.notifyCustomer`

## Variable name mismatch (`variable_abweichend`)

- **B04 Variable antragsBetrag instead of antragBetrag** (mismatch, fix in: code)  
  src/main/resources/risiko.dmn: Entscheidung betragsklasse (Eingabe Betrag) reads antragsBetrag; antragBetrag is written – the value does not arrive.
  - Evidence: `src/main/resources/risiko.dmn: Entscheidung betragsklasse (Eingabe Betrag)`

## Decision missing (`entscheidung_ohne_dmn`)

- **B02 Decision konditionen is missing** (missing, fix in: model)  
  'Konditionen festlegen' (src/main/resources/kreditantrag.bpmn) calls the decision konditionen; the DMN files in the repository (src/main/resources/risiko.dmn) do not contain it.
  - Evidence: `src/main/resources/kreditantrag.bpmn: Konditionen`

## Decision never called (`dmn_ohne_aufruf`)

- **B01 Decision sonderfall is not called** (mismatch, fix in: model)  
  'Sonderfall prüfen' (src/main/resources/risiko.dmn) is called neither by a business rule task nor by the code, and no other decision requires it – outdated, or the call is missing.
  - Evidence: `src/main/resources/risiko.dmn: sonderfall`

