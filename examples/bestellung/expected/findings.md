# BPMN ↔ code: findings

9 findings · 1 process and 0 decisions in the models · 5 classes in the code

| Rule | Findings | What happens in production |
|---|---|---|
| Process start without model (`start_ohne_modell`) | 1 | The start fails at runtime. |
| Job without worker (`job_ohne_worker`) | 1 | Instances get stuck at this step. |
| Worker without model (`worker_ohne_job`) | 1 | Dead code, or a typo in the job type. |
| Message without sender (`nachricht_ohne_sender`) | 1 | Instances wait forever. |
| Placeholder instead of logic (`platzhalter`) | 2 | The step does nothing – results silently missing. |
| Variable name mismatch (`variable_abweichend`) | 1 | The value never arrives; decisions work with empty data. |
| Naming mismatch (`benennung_abweichend`) | 1 | Model and code mean different things – easy to confuse. |
| Hard-coded data instead of input (`feste_daten`) | 1 | Every call sends the same values. |

## Process start without model (`start_ohne_modell`)

- **B01 Process bestellung-v2 is started but not modelled** (mismatch, fix in: model and code)  
  ShopController.bestellen starts bestellung-v2; the models in the repository are called bestellung.
  - Evidence: `src/main/java/de/beispiel/shop/ShopController.java: ShopController.bestellen`

## Job without worker (`job_ohne_worker`)

- **B06 Job ship-goods has no worker** (missing, fix in: code)  
  'Ship goods' (src/main/resources/bestellung.bpmn) expects a worker for the job type ship-goods; no code handles it – the process stops at this point.
  - Evidence: `src/main/resources/bestellung.bpmn: Versand`

## Worker without model (`worker_ohne_job`)

- **B04 Worker for refund-payment without model** (mismatch, fix in: model)  
  PaymentWorker.refund handles the job type refund-payment, which no model in the repository mentions (typo in the model or in the code, or a model is missing).
  - Evidence: `src/main/java/de/beispiel/shop/PaymentWorker.java: PaymentWorker.refund`

## Message without sender (`nachricht_ohne_sender`)

- **B07 Nobody sends PaymentReceived** (incomplete, fix in: code)  
  'Payment received' (src/main/resources/bestellung.bpmn) waits for PaymentReceived, but no service sends it.
  - Evidence: `src/main/resources/bestellung.bpmn: WarteZahlung`

## Placeholder instead of logic (`platzhalter`)

- **B03 Fixed condition at 'Bezahlt?'** (incomplete, fix in: model)  
  The gateway in src/main/resources/bestellung.bpmn always decides the same way (=true).
  - Evidence: `src/main/resources/bestellung.bpmn: F4`
  - Evidence: `src/main/resources/bestellung.bpmn: F5`
- **B08 'Credit customer' is only a placeholder** (incomplete, fix in: code)  
  In the model src/main/resources/bestellung.bpmn the step 'Credit customer' performs no business logic (job type noop); annotation: Does nothing in this example.
  - Evidence: `src/main/resources/bestellung.bpmn: Gutschrift`

## Variable name mismatch (`variable_abweichend`)

- **B09 Variable remaimingAmount instead of remainingAmount** (mismatch, fix in: code)  
  src/main/java/de/beispiel/shop/PaymentWorker.java: PaymentWorker.chargeCard reads remaimingAmount; remainingAmount is written – the value does not arrive.
  - Evidence: `src/main/java/de/beispiel/shop/PaymentWorker.java: PaymentWorker.chargeCard`

## Naming mismatch (`benennung_abweichend`)

- **B02 'Send receipt' sends InvoiceSent** (mismatch, fix in: model)  
  The task is called 'Send receipt', its worker (PaymentWorker) sends InvoiceSent: receipt ≠ invoice, sent.
  - Evidence: `src/main/resources/bestellung.bpmn: Rechnung`
  - Evidence: `src/main/java/de/beispiel/shop/PaymentWorker.java: PaymentWorker`

## Hard-coded data instead of input (`feste_daten`)

- **B05 ShopController.demo: fixed data** (missing, fix in: code)  
  The endpoint /demo uses no inputs (request unused) and sends OrderPlacedEvent with fixed values in the code.
  - Evidence: `src/main/java/de/beispiel/shop/ShopController.java: ShopController.demo`

