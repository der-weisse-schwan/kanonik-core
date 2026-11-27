# Example: credit application (Camunda 8 + DMN)

A bank receives a credit application, rates the risk with a decision table, sets the conditions, approves or rejects,
informs the customer and archives the application. Workers are written in Java (Spring Boot) and Go, one step is a
REST connector, an execution listener writes an audit log.

## Planted defects

| # | Defect | What would happen in production |
|---|---|---|
| 1 | The business rule task “Konditionen festlegen” calls the decision `konditionen`, but `risiko.dmn` does not contain it | the step fails at runtime |
| 2 | The decision `sonderfall` exists in `risiko.dmn`, but nothing calls it | an outdated rule – or a forgotten call |
| 3 | The job `notify-customer` has no active worker (the Java worker is switched off with `enabled = false`) | instances get stuck before notifying the customer |
| 4 | The DMN input reads `antragsBetrag`, the code writes `antragBetrag` | the risk class is computed without the amount |

Not reported, because correct: the worker without `type` (method name is the job type), the Go workers, the REST
connector (runs in the connector runtime), the audit listener, the process start via a local constant.

## Run

```bash
kanonik-pruefen --repo examples/kreditantrag
```

Expected report: [expected/findings.md](expected/findings.md).
