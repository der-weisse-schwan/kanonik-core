# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""F22: Aufrufgraph und Datenfluss (quellcode/aufrufgraph.py) aus gelesenem Java-Code."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aufrufgraph as A  # noqa: E402
import java_leser as J  # noqa: E402

QUELLEN = {
    "order": {
        "OrderService.java": """package de.x.order;
public class OrderService {
    private final PaymentClient payment;
    private final MessageSender sender;
    public void place(Order order) {
        validate(order);
        PaymentRequest r = new PaymentRequest();
        r.setAmount(order.getTotal());
        payment.charge(r);
        sender.send(new Message<OrderPayload>("OrderPlaced", new OrderPayload(order.getId(), order.getTotal())));
        client.newCompleteCommand(job).variables(Map.of(Vars.ORDER_ID.getName(), order.getId(), "amount", 5)).send();
    }
    private void validate(Order order) { order.getItems().forEach(Item::check); }
}""",
        "Vars.java": """package de.x.order;
public enum Vars {
    ORDER_ID("orderId");
    private final String name;
    Vars(String n) { this.name = n; }
}""",
        "OrderPayload.java": """package de.x.order;
public class OrderPayload { private String orderId; private long total; private String note; }""",
        "Item.java": """package de.x.order;
public class Item { public void check() { } }""",
    },
    "payment": {
        "PaymentClient.java": """package de.x.payment;
public interface PaymentClient { void charge(PaymentRequest r); }""",
        "RestPaymentClient.java": """package de.x.payment;
public class RestPaymentClient implements PaymentClient {
    public void charge(PaymentRequest r) { log(r); }
    private void log(PaymentRequest r) { }
}""",
        "Listener.java": """package de.x.payment;
public class Listener {
    public void on(String type, OrderPayload p) {
        if ("OrderPlaced".equals(type)) { handle(p); }
    }
    private void handle(OrderPayload p) { book(p.getOrderId()); }
    @JobWorker(type = "x")
    public void work(@Variable String orderId) { }
}""",
    },
}


def _java(tmp_path):
    dienste = {}
    for d, dateien in QUELLEN.items():
        (tmp_path / d).mkdir()
        for n, s in dateien.items():
            (tmp_path / d / n).write_text(s, encoding="utf-8")
        dienste[d] = tmp_path / d
    return J.lesen(tmp_path, dienste)


def test_map_schluessel():
    assert J._map_schluessel('x(Map.of(A.B.getName(), 1, "c", f(2, 3)))') == ["A.B.getName()", "c"]
    assert J._map_schluessel('m.put("k", v); vars.setVariable("s", 1)') == ["k", "s"]


def test_aufrufgraph(tmp_path):
    x = A.berechnen(_java(tmp_path))
    kanten = {(a["von"], a["nach"]) for a in x["aufrufe"]}
    assert ("order:OrderService.place", "order:OrderService.validate") in kanten           # eigene Methode
    assert ("order:OrderService.place", "payment:RestPaymentClient.charge") in kanten       # Schnittstelle -> Umsetzung
    assert ("order:OrderService.validate", "order:Item.check") in kanten                    # Methodenreferenz
    assert ("payment:Listener.on", "payment:Listener.handle") in kanten
    d = {(z["von"], z["nach"], z["art"]): z for z in x["dienste"]}
    assert ("order", "payment", "aufruf") in d and d[("order", "payment", "nachricht")]["nachrichten"] == ["OrderPlaced"]
    v = x["variablen"]
    assert v["orderId"] == {"schreiben": ["order:OrderService.place"], "lesen": ["payment:Listener.work"]}
    assert v["amount"]["nie_gelesen"] is True
    n = x["nachrichten"]["OrderPlaced"]
    assert n["nutzlast"] == "OrderPayload" and n["felder"] == ["orderId", "total", "note"]
    assert n["absender"] == {"order:OrderService.place": ["*"]}                              # Konstruktor: alle Felder
    assert n["empfaenger"] == {"payment:Listener.on": ["orderId"]}                          # über die Hilfsmethode handle
    assert n["nie_gelesen"] == ["note", "total"]
    assert "| order | payment | nachricht | 1 | OrderPlaced |" in A.bericht(x)
