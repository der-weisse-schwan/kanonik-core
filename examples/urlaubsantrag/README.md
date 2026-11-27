# Example: leave request (Camunda 7)

An employee requests leave; a Spring Boot delegate checks the remaining days, the team lead approves, the substitute is
informed and the leave is entered in the team calendar. An execution listener logs every start.

## Planted mistakes

| # | Mistake | Findings | What would happen in production |
|---|---|---|---|
| 1 | The model references the class `VertretungInformieren`, the code calls it `VertretungBenachrichtigen` (renamed, model not updated) | *Job without worker* and *Worker without model* – one cause, two findings | the process fails at “Vertretung informieren” |
| 2 | The controller starts `urlaubsAntrag`, the process id is `urlaubsantrag` | *Process start without model* | every request fails |
| 3 | The delegate reads `mitarbeiterID`, the controller writes `mitarbeiterId` | *Variable name mismatch* | the remaining leave is always checked for nobody |

Not reported, because correct: `${resturlaubPruefen}` (Spring bean), `${kalender.eintragen(execution)}` (bean method
in an expression), the execution listener given by class.

## Run

```bash
kanonik-pruefen --repo examples/urlaubsantrag
```

Expected report: [expected/findings.md](expected/findings.md).
