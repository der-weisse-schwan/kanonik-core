# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Java-Leser (F14): Klassen, Felder, Methoden und fachliche Spuren aus festen Beispielquellen."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import java_leser as J  # noqa: E402

QUELLE = '''package de.x.order;

import java.util.Map;

/* Kommentar mit { Klammer */
@Component
public class RetrievePaymentAdapter {
  @Autowired
  private MessageSender messageSender;   // { auch hier
  private String url = "http://x/{id}";

  @ZeebeWorker(type = "retrieve-payment", autoComplete = true)
  public Map<String, String> handle(ActivatedJob job, @ZeebeVariable Integer remaimingAmount) {
    messageSender.send(new Message<RetrievePaymentCommandPayload>("RetrievePaymentCommand", "t",
        new RetrievePaymentCommandPayload().setRefId("1").setAmount(remaimingAmount)));
    return Collections.singletonMap("CorrelationId_RetrievePayment", "x");
  }

  @KafkaListener(id = "order", topics = "flowing-retail")
  public void messageReceived(String json, @Header("type") String messageType) {
    if ("PaymentReceivedEvent".equals(messageType)) { zeebe.newCreateInstanceCommand().bpmnProcessId("order-kafka"); }
  }

  @RequestMapping(path = "/api/cart/order", method = PUT)
  public String placeOrder(@RequestParam(value = "customerId") String customerId) {
    order.addItem("article1", 5);
    return "ok";
  }

  public static class Inner { public int amount; }
}
'''


def test_java_leser(tmp_path):
    f = tmp_path / "A.java"
    f.write_text(QUELLE, encoding="utf-8")
    kl = {k["name"]: k for k in J.lesen_datei(f)}
    a = kl["RetrievePaymentAdapter"]
    assert a["paket"] == "de.x.order" and [x["name"] for x in a["annotationen"]] == ["Component"]
    assert [(x["typ"], x["name"]) for x in a["felder"]] == [("MessageSender", "messageSender"), ("String", "url")]
    m = {x["name"]: x for x in a["methoden"]}
    h = m["handle"]
    assert h["annotationen"][0]["args"]["type"] == "retrieve-payment" and h["sendet"] == ["RetrievePaymentCommand"]
    assert h["sendet_mit"] == ["RetrievePaymentCommand:RetrievePaymentCommandPayload"] and "RefId" in h["setzt"]
    assert [p["name"] for p in h["parameter"]] == ["job", "remaimingAmount"]
    assert h["parameter"][1]["annotationen"][0]["name"] == "ZeebeVariable" and h["schreibt_variablen"] == ["CorrelationId_RetrievePayment"]
    r = m["messageReceived"]
    assert r["empfaengt"] == ["PaymentReceivedEvent"] and r["startet"] == ["order-kafka"]
    po = m["placeOrder"]
    assert po["ungenutzte_parameter"] == ["customerId"] and po["literale_aufrufe"] == 1
    assert kl["RetrievePaymentAdapter.Inner"]["felder"][0]["name"] == "amount"


def test_kommentare_und_zeichenketten():
    s = J.ohne_kommentare('a = "// kein Kommentar"; // weg\nb /* weg */ = 1;')
    assert '"// kein Kommentar"' in s and "weg" not in s


STUFE2 = {
    "ProcessMessage.java": '''package de.x;
public enum ProcessMessage {
    SEATS_VERIFIED("SeatsVerifiedByCustomer");
    private final String name;
    ProcessMessage(String name) { this.name = name; }
    public String getName() { return name; }
}
''',
    "Controller.java": '''package de.x;
public class Controller {
    static final String PROZESS = "ticket-reservation";
    @PostMapping("/reservation")
    public void reserve() { zeebe.newCreateInstanceCommand().bpmnProcessId(PROZESS).send(); }
    @GetMapping("/offer/{id}")
    public void accept(String id) { zeebe.newPublishMessageCommand().messageName(ProcessMessage.SEATS_VERIFIED.getName()); }
}
''',
    "PatronEvent.java": '''package de.x;
public interface PatronEvent extends DomainEvent {
    @Value
    class BookPlacedOnHold implements PatronEvent {
        public static BookPlacedOnHold bookPlacedOnHoldNow(String bookId) { return new BookPlacedOnHold(bookId); }
    }
    @Value
    class BookReturned implements PatronEvent { }
}
''',
    "Patron.java": '''package de.x;
import static de.x.PatronEvent.BookPlacedOnHold.bookPlacedOnHoldNow;
public class Patron {
    public Either<String, BookPlacedOnHold> placeOnHold(String bookId) { return announceSuccess(bookPlacedOnHoldNow(bookId)); }
}
''',
    "Handler.java": '''package de.x;
public class Handler {
    @EventListener
    public void handle(BookReturned bookReturned) { books.save(bookReturned); }
}
''',
}


def test_stufe2_konstanten_und_ereignisse(tmp_path):
    for n, q in STUFE2.items():
        (tmp_path / n).write_text(q, encoding="utf-8")
    x = J.lesen(tmp_path, {"d": tmp_path})
    m = {f"{k['name']}.{me['name']}": me for k in x["dienste"]["d"]["klassen"] for me in k["methoden"]}
    assert m["Controller.reserve"]["startet"] == ["ticket-reservation"]                     # static final String
    assert m["Controller.accept"]["korreliert"] == ["SeatsVerifiedByCustomer"]              # Enum-Konstante
    assert m["Patron.placeOnHold"]["sendet"] == ["BookPlacedOnHold"]                       # statisch importierte Fabrik
    assert "sendet" not in m["PatronEvent.BookPlacedOnHold.bookPlacedOnHoldNow"]            # nicht das Ereignis selbst
    assert m["Handler.handle"]["empfaengt"] == ["BookReturned"]                             # @EventListener
    assert x["dienste"]["d"]["sendet"] == ["BookPlacedOnHold"]
    assert not any(k.startswith("_") for me in m.values() for k in me)                      # Hilfsfelder entfernt


def test_zeilennummern(tmp_path):
    q = "package x;\n/* zwei\n   Zeilen */\npublic class A {\n  @JobWorker(type = \"a\")\n  public void eins() {\n  }\n  static class I {\n    void zwei() { }\n  }\n}\n"
    (tmp_path / "A.java").write_text(q, encoding="utf-8")
    k = {kl["name"]: kl for kl in J.lesen_datei(tmp_path / "A.java")}
    assert k["A"]["zeile"] == 4 and k["A"]["methoden"][0]["zeile"] == 6
    assert k["A.I"]["zeile"] == 8 and k["A.I"]["methoden"][0]["zeile"] == 9
