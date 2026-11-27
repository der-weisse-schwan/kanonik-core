package de.beispiel.shop;

/** Worker der Bestellung (erfundenes Beispiel). */
@Component
public class PaymentWorker {
  private MessageSender sender;

  @JobWorker(type = "charge-card")
  public Map<String, Object> chargeCard(final ActivatedJob job) {
    Object rest = job.getVariablesAsMap().get("remaimingAmount");
    return Map.of("remainingAmount", 0, "paid", true);
  }

  @JobWorker(type = "send-invoice")
  public void sendInvoice(final ActivatedJob job) {
    sender.send(new Message<InvoiceSent>("InvoiceSent", new InvoiceSent()));
  }

  @JobWorker(type = "refund-payment")
  public void refund(final ActivatedJob job) {
    paymentService.refund(job.getVariablesAsMap().get("orderId"));
  }

  @JobWorker(type = "archive-order")
  public void archive(final ActivatedJob job) {
    archiveService.store(job.getVariablesAsMap().get("orderId"));
  }
}

class InvoiceSent {
  String orderId;
}
