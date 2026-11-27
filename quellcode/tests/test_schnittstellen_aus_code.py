# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Code First (G7/G8): OpenAPI/AsyncAPI aus Java-Quellen mit Zuordnung zur Code-Stelle, dann ins kg-Schnittstellenmodell."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kg"))
import java_leser as J  # noqa: E402
import schnittstellen_aus_code as S  # noqa: E402

CONTROLLER = '''package de.x.web;

@RestController
@RequestMapping("/profiles")
public class ProfileController {
  @GetMapping("/{patronId}/holds/{bookId}")
  public ResponseEntity<EntityModel<HoldView>> findHold(@PathVariable UUID patronId, @PathVariable("bookId") UUID book,
                                                       @RequestParam(value = "lang", required = false) String lang) {
    return null;
  }

  @PostMapping("/{patronId}/holds")
  public ResponseEntity placeHold(@PathVariable UUID patronId, @RequestBody PlaceHoldRequest request) { return null; }

  @GetMapping("/{patronId}/holds")
  public List<HoldView> findHolds(@PathVariable UUID patronId) { return null; }
}

@Value
class PlaceHoldRequest {
  @NotNull UUID bookId;
  @Size(min = 1, max = 30) String branch;
  @Min(1) @Max(60) Integer numberOfDays;
  HoldType type;
  static final String KONSTANTE = "x";
}

@Value
class HoldView {
  @NonNull UUID bookId;
  Instant till;
  List<String> hinweise;
}

enum HoldType { OPEN_ENDED, CLOSE_ENDED("x"); HoldType() {} HoldType(String s) {} }
'''

NACHRICHTEN = '''package de.x.order;

public class MessageSender {
  public static final String TOPIC_NAME = "retail";
}

public class Listener {
  @KafkaListener(id = "order", topics = MessageSender.TOPIC_NAME)
  public void messageReceived(String json, @Header("type") String messageType) {
    if ("GoodsFetchedEvent".equals(messageType)) { }
  }
}

public class FetchAdapter {
  public void handle(ActivatedJob job) {
    sender.send(new Message<FetchGoodsCommandPayload>("FetchGoodsCommand", "t", new FetchGoodsCommandPayload()));
  }
}

public class FetchGoodsCommandPayload {
  private String refId;
  private List<Item> items;
}

public class Item { private String articleId; private int amount; }
'''

EREIGNISSE = '''package de.x.lending;

public interface DomainEvent {}

public class BookPlacedOnHold implements DomainEvent {
  @NonNull UUID patronId;
  Instant till;
}

public class Patron {
  public BookPlacedOnHold placeOnHold(Book b) { return new BookPlacedOnHold(); }
}

public class Sheets {
  @EventListener
  public void handle(BookPlacedOnHold event) { }
}
'''


def _java(tmp_path, quellen: dict) -> dict:
    dienste = {}
    for dn, q in quellen.items():
        d = tmp_path / dn
        d.mkdir()
        (d / "A.java").write_text(q, encoding="utf-8")
        dienste[dn] = d
    return J.lesen(tmp_path, dienste)


def test_leser_typen_enum_zeilen(tmp_path):
    k = {x["name"]: x for x in J.lesen_datei(_datei(tmp_path, CONTROLLER))}
    m = {x["name"]: x for x in k["ProfileController"]["methoden"]}
    assert m["findHold"]["rueckgabe"] == "ResponseEntity<EntityModel<HoldView>>"     # vorher nur „HoldView>>“
    assert k["HoldType"]["werte"] == ["OPEN_ENDED", "CLOSE_ENDED"]
    f = {x["name"]: x for x in k["PlaceHoldRequest"]["felder"]}
    assert f["branch"]["zeile"] == CONTROLLER.splitlines().index("  @Size(min = 1, max = 30) String branch;") + 1
    assert f["KONSTANTE"].get("statisch") and "statisch" not in f["branch"]
    assert J.typ_text("public static <T> Either< A , List<B> >") == "Either<A,List<B>>"


def _datei(tmp_path, q):
    f = tmp_path / "X.java"
    f.write_text(q, encoding="utf-8")
    return f


def test_openapi_aus_controller(tmp_path):
    java = _java(tmp_path, {"profil": CONTROLLER})
    oa, aa, zu = S.erzeugen(java, "t", "1", {"url": "https://github.com/o/r", "commit": "abc"})
    assert oa["openapi"].startswith("3.1") and set(oa["paths"]) == {"/profiles/{patronId}/holds/{bookId}", "/profiles/{patronId}/holds"}
    get = oa["paths"]["/profiles/{patronId}/holds/{bookId}"]["get"]
    p = {x["name"]: x for x in get["parameters"]}
    assert p["patronId"]["in"] == "path" and p["bookId"]["schema"] == {"type": "string", "format": "uuid"}
    assert p["lang"]["in"] == "query" and p["lang"]["required"] is False
    assert get["responses"]["200"]["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/HoldView"}
    liste = oa["paths"]["/profiles/{patronId}/holds"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert liste == {"type": "array", "items": {"$ref": "#/components/schemas/HoldView"}}
    post = oa["paths"]["/profiles/{patronId}/holds"]["post"]
    assert post["requestBody"]["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/PlaceHoldRequest"}
    assert "content" not in post["responses"]["200"]                         # ResponseEntity ohne Typ
    req = oa["components"]["schemas"]["PlaceHoldRequest"]
    assert req["required"] == ["bookId"] and "KONSTANTE" not in req["properties"]
    assert req["properties"]["branch"]["minLength"] == 1 and req["properties"]["branch"]["maxLength"] == 30
    assert req["properties"]["numberOfDays"]["minimum"] == 1 and req["properties"]["numberOfDays"]["maximum"] == 60
    assert req["properties"]["type"] == {**req["properties"]["type"], "$ref": "#/components/schemas/HoldType"}
    assert oa["components"]["schemas"]["HoldType"]["enum"] == ["OPEN_ENDED", "CLOSE_ENDED"]
    # Zuordnung Schnittstelle -> Code-Stelle (mit Link auf die geprüfte Fassung)
    c = get["x-kanonik-code"]
    assert c["klasse"] == "de.x.web.ProfileController" and c["methode"] == "findHold" and c["dienst"] == "profil"
    assert c["url"].startswith("https://github.com/o/r/blob/abc/") and c["url"].endswith(f"#L{c['zeile']}")
    feld = req["properties"]["branch"]["x-kanonik-code"]
    assert feld["feld"] == "branch" and feld["klasse"] == "de.x.web.PlaceHoldRequest" and feld["zeile"]
    arten = {z["art"] for z in zu}
    assert {"operation", "parameter", "anfrage", "antwort", "datentyp", "feld"} <= arten
    assert all(z["datei"] == "openapi.yaml" for z in zu)
    assert not aa["operations"]


def test_nur_pakete(tmp_path):
    """Code First mit pakete: Schnittstellen nur aus diesen Paketen (mit Unterpaketen), Datentypen weiter aus allen."""
    java = _java(tmp_path, {"profil": CONTROLLER, "order": NACHRICHTEN})
    alle_oa, alle_aa, _ = S.erzeugen(java)
    assert alle_oa["paths"] and alle_aa["operations"]
    oa, aa, _ = S.erzeugen(java, pakete=["de.x"])                     # Unterpaket de.x.web passt
    assert set(oa["paths"]) == set(alle_oa["paths"]) and "PlaceHoldRequest" in oa["components"]["schemas"]
    oa, aa, _ = S.erzeugen(java, pakete=["de.x.we"])                  # kein Präfix mitten im Namen
    assert not oa["paths"]
    assert S.im_paket("de.x.web", ["de.x"]) and not S.im_paket("de.xy", ["de.x"]) and S.im_paket("a.b", [])


def test_stand_mit_paketfilter(tmp_path):
    """main schreibt schnittstellen_stand.json (Paketfilter, Zeitpunkt) für die Eingaben-Sicht."""
    java = _java(tmp_path, {"profil": CONTROLLER})
    jf = tmp_path / "java.json"
    jf.write_text(json.dumps(java), encoding="utf-8")
    assert S.main(["--java", str(jf), "--out", str(tmp_path / "code"), "--pakete", "de.x, de.y"]) == 0
    st = json.loads((tmp_path / "code" / "schnittstellen_stand.json").read_text(encoding="utf-8"))
    assert st["pakete"] == ["de.x", "de.y"] and st["erzeugt"]


def test_asyncapi_kafka_und_spring(tmp_path):
    java = _java(tmp_path, {"order": NACHRICHTEN, "lending": EREIGNISSE})
    J.stufe2([k for d in java["dienste"].values() for k in d["klassen"]]) if not java["dienste"]["lending"].get("sendet") else None
    oa, aa, zu = S.erzeugen(java)
    assert aa["asyncapi"] == "3.0.0" and not oa["paths"]
    kanaele = aa["channels"]
    assert kanaele["kafka_retail"]["address"] == "retail"                       # Topic aus der Konstante
    assert set(kanaele["kafka_retail"]["messages"]) == {"GoodsFetchedEvent", "FetchGoodsCommand"}
    assert "address" not in kanaele["spring-application-event"]
    ops = aa["operations"]
    assert ops["order.sendet.FetchGoodsCommand"]["action"] == "send"
    assert ops["order.empfaengt.GoodsFetchedEvent"]["action"] == "receive"
    assert ops["lending.sendet.BookPlacedOnHold"]["x-kanonik-code"][0]["methode"] == "placeOnHold"
    assert ops["lending.empfaengt.BookPlacedOnHold"]["x-kanonik-code"][0]["methode"] == "handle"
    msg = aa["components"]["messages"]
    assert msg["FetchGoodsCommand"]["payload"] == {"$ref": "#/components/schemas/FetchGoodsCommandPayload"}
    assert msg["BookPlacedOnHold"]["payload"] == {"$ref": "#/components/schemas/BookPlacedOnHold"}
    assert msg["GoodsFetchedEvent"]["payload"]["x-kanonik-nutzlast"] == "unbekannt"      # nur der Name ist bekannt
    sch = aa["components"]["schemas"]
    assert sch["FetchGoodsCommandPayload"]["properties"]["items"] == {**sch["FetchGoodsCommandPayload"]["properties"]["items"],
                                                                     "type": "array", "items": {"$ref": "#/components/schemas/Item"}}
    assert sch["BookPlacedOnHold"]["required"] == ["patronId"]
    assert {z["datei"] for z in zu} == {"asyncapi.yaml"}
    assert "&id" not in S.yaml_text(aa)                                           # keine YAML-Anker


def test_ins_schnittstellenmodell(tmp_path):
    """kg liest beide Dateien wie WSDL/XSD: Service, Operation, Nachricht, Feld, Datenelement – mit Code-Stelle."""
    from kg.api_spec import load_api_specs
    from kg.model import build_data_elements
    java = _java(tmp_path, {"profil": CONTROLLER, "order": NACHRICHTEN})
    oa, aa, _zu = S.erzeugen(java)
    (tmp_path / "openapi.yaml").write_text(S.yaml_text(oa), encoding="utf-8")
    (tmp_path / "asyncapi.yaml").write_text(S.yaml_text(aa), encoding="utf-8")
    ss = load_api_specs([tmp_path / "openapi.yaml", tmp_path / "asyncapi.yaml"])
    assert set(ss.services) == {"REST_profil", "Ereignisse_order"}
    rest = ss.services["REST_profil"]
    assert rest.direction == "rest" and ss.services["Ereignisse_order"].direction == "ereignisse"
    op = next(o for o in rest.operations if o.name == "ProfileController.placeHold")
    assert op.soap_action == "POST /profiles/{patronId}/holds" and op.mep == "requestResponse"
    assert op.message_code == "ProfileController.placeHold.request" and op.output_empty
    assert op.code["methode"] == "placeHold"
    m = ss.messages["ProfileController.placeHold.request"]
    pfade = {f.path: f for f in m.fields}
    body = pfade["ProfileController.placeHold.request/PlaceHoldRequest"]
    assert body.kind == "group" and body.de_type == "PlaceHoldRequest"
    nod = pfade["ProfileController.placeHold.request/PlaceHoldRequest/numberOfDays"]
    assert nod.de_id == "PlaceHoldRequest.numberOfDays" and nod.facets == {"minInclusive": "1", "maxInclusive": "60"}
    assert nod.min_occurs == 0 and pfade["ProfileController.placeHold.request/PlaceHoldRequest/bookId"].min_occurs == 1
    assert nod.code["feld"] == "numberOfDays"
    typ = pfade["ProfileController.placeHold.request/PlaceHoldRequest/type"]
    assert typ.enumeration == ["OPEN_ENDED", "CLOSE_ENDED"]
    liste = ss.messages["ProfileController.findHolds.response"].fields[1]
    assert liste.max_occurs is None and liste.de_type == "HoldView"
    send = next(o for o in ss.services["Ereignisse_order"].operations if o.name == "sendet FetchGoodsCommand")
    assert send.mep == "fireAndForget" and send.code["klasse"] == "de.x.order.FetchAdapter"
    fgc = {f.xml_name: f for f in ss.messages["FetchGoodsCommand"].fields}
    assert fgc["items"].max_occurs is None and fgc["articleId"].de_id == "Item.articleId"
    de = build_data_elements(ss)
    assert "PlaceHoldRequest.bookId" in de and "Item.amount" in de
    assert {r["kind"] for r in ss.inventory} >= {"openapi", "asyncapi", "api_service", "api_message"}
