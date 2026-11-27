# Example: online order (Camunda 8, microservices)

An online shop takes an order, charges the card, ships the goods and sends a receipt. A Spring Boot service starts the
process via REST and handles the jobs; messages connect the steps.

## Planted defects

| Rule | Defect |
|---|---|
| Process start without model | the controller starts `bestellung-v2`, the model is called `bestellung` |
| Job without worker | the task “Ship goods” expects job type `ship-goods`, no worker handles it |
| Worker without model | a worker for `refund-payment`, used by no model |
| Message without sender | the process waits for `PaymentReceived`, nobody sends it |
| Placeholder | the gateway “Bezahlt?” always decides the same way; “Credit customer” does nothing |
| Variable name mismatch | `remaimingAmount` is read, `remainingAmount` is written |
| Naming mismatch | the task “Send receipt” sends the message `InvoiceSent` |
| Hard-coded data | the REST endpoint `demo` ignores its input and sends fixed values |

The worker in the embedded sub-process is found – no false alarm.

## Run

```bash
kanonik-pruefen --repo examples/bestellung
```

Expected report: [expected/findings.md](expected/findings.md).

**Glossary ↔ API:** the example also has a glossary (`glossar.csv`). Kanonik Core can derive OpenAPI/AsyncAPI from the
code and map the fields to the glossary terms – see [bibliothek-schnittstelle](../bibliothek-schnittstelle/) for the
glossary report.
