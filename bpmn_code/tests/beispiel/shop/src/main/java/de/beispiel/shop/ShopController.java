package de.beispiel.shop;

import io.camunda.zeebe.client.ZeebeClient;

/** Beispiel für den offenen Kern: Bestellung aufgeben (erfundenes Beispiel, keine echten Daten). */
@RestController
@RequestMapping("/api")
public class ShopController {
  private ZeebeClient zeebe;
  private MessageSender sender;

  @PostMapping("/bestellung")
  public String bestellen(@RequestBody OrderRequest request) {
    zeebe.newCreateInstanceCommand().bpmnProcessId("bestellung-v2").latestVersion()
        .variables(Map.of("orderId", request.orderId, "amount", request.amount)).send();
    return request.orderId;
  }

  @PostMapping("/demo")
  public void demo(@RequestBody OrderRequest request) {
    sender.send(new Message<OrderPlacedEvent>("OrderPlacedEvent", new OrderPlacedEvent("4711", "Kunde-1")));
  }
}

class OrderRequest {
  String orderId;
  String customerId;
  Integer amount;
}

class OrderPlacedEvent {
  String orderId;
  String customerId;
}
