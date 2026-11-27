# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""G17: JSON Schema eigenständig und in OpenAPI/AsyncAPI eingebettet (kg.api_spec)."""
import json

import yaml

from kg.api_spec import load_api_specs
from kg.model import build_data_elements

ITEM = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$defs": {
        "Item": {"type": "object", "required": ["articleId"],
                 "properties": {"articleId": {"type": "string", "pattern": "^A[0-9]+$"},
                                "amount": {"type": ["integer", "null"], "minimum": 1},
                                "art": {"const": "STANDARD"}}},
    },
}
ORDER = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "Order",
    "allOf": [{"$ref": "#/definitions/Kopf"},
              {"type": "object", "required": ["items"],
               "properties": {"items": {"type": "array", "items": {"$ref": "item.schema.json#/$defs/Item"}}}}],
    "definitions": {"Kopf": {"type": "object", "required": ["orderId"],
                             "properties": {"orderId": {"type": "string", "format": "uuid"},
                                            "kunde": {"oneOf": [{"$ref": "#/definitions/Kunde"}, {"type": "null"}]}}},
                    "Kunde": {"type": "object", "properties": {"name": {"type": "string", "maxLength": 80}}}},
}
OPENAPI = {
    "openapi": "3.1.0", "info": {"title": "Shop", "version": "1"},
    "paths": {"/orders": {"post": {"operationId": "OrderApi.place", "tags": ["order"],
                                   "requestBody": {"required": True, "content": {"application/json": {
                                       "schema": {"$ref": "schemas/order.schema.json"}}}},
                                   "responses": {"201": {"description": "ok"}}}}},
}
ASYNC = {
    "asyncapi": "3.0.0", "info": {"title": "Shop", "version": "1"},
    "channels": {"orders": {"messages": {"OrderPlaced": {"$ref": "#/components/messages/OrderPlaced"}}}},
    "operations": {"sendOrderPlaced": {"action": "send", "channel": {"$ref": "#/channels/orders"},
                                       "x-kanonik-dienst": "order"}},
    "components": {"messages": {"OrderPlaced": {"name": "OrderPlaced",
                                                "payload": {"$ref": "schemas/order.schema.json"}}}},
}


def _dateien(tmp_path):
    s = tmp_path / "schemas"
    s.mkdir()
    (s / "item.schema.json").write_text(json.dumps(ITEM), encoding="utf-8")
    (s / "order.schema.json").write_text(json.dumps(ORDER), encoding="utf-8")
    (tmp_path / "openapi.yaml").write_text(yaml.safe_dump(OPENAPI), encoding="utf-8")
    (tmp_path / "asyncapi.yaml").write_text(yaml.safe_dump(ASYNC), encoding="utf-8")
    return s


def test_eigenstaendig(tmp_path):
    s = _dateien(tmp_path)
    ss = load_api_specs([s])
    svc = ss.services["Schema_schemas"]
    assert svc.direction == "schema" and svc.operations == []
    assert set(ss.messages) == {"Order", "Item"} and set(svc.message_files) == {"Order", "Item"}
    f = {x.xml_name: x for x in ss.messages["Order"].fields}
    assert f["orderId"].min_occurs == 1 and f["orderId"].format == "uuid"            # allOf: Pflicht aus dem Teil
    assert f["kunde"].kind == "group" and f["kunde"].min_occurs == 0                 # oneOf mit null
    assert f["name"].facets == {"maxLength": "80"} and f["name"].de_id == "Kunde.name"
    assert f["items"].max_occurs is None and f["items"].de_type == "Item"            # Verweis in andere Datei
    i = {x.xml_name: x for x in ss.messages["Item"].fields}
    assert i["amount"].min_occurs == 0 and i["amount"].base == "integer"            # Typ-Liste mit null
    assert i["art"].enumeration == ["STANDARD"] and i["articleId"].patterns == ["^A[0-9]+$"]
    assert {r["kind"] for r in ss.inventory} >= {"jsonschema", "api_service", "api_message"}
    assert "Item.articleId" in build_data_elements(ss)


def test_eingebettet(tmp_path):
    s = _dateien(tmp_path)
    ss = load_api_specs([tmp_path / "openapi.yaml", tmp_path / "asyncapi.yaml", s])
    assert "Schema_schemas" not in ss.services                                       # nur eingebettet gelesen
    assert {r["file"] for r in ss.inventory if r.get("status") == "eingebettet"} == {"item.schema.json", "order.schema.json"}
    req = {x.xml_name: x for x in ss.messages["OrderApi.place.request"].fields}
    assert req["Order"].kind == "group" and req["orderId"].de_id == "Order.orderId"   # allOf: Feld gehört zum Ganzen
    assert req["articleId"].de_id == "Item.articleId" and req["articleId"].min_occurs == 1
    ev = {x.xml_name: x for x in ss.messages["OrderPlaced"].fields}
    assert {"orderId", "kunde", "items", "articleId"} <= set(ev)                  # Nutzlast mit allOf direkt darunter
    assert ss.services["Ereignisse_order"].operations[0].mep == "fireAndForget"
    de = build_data_elements(ss)
    assert "Item.articleId" in de and "Order.orderId" in de and "Kunde.name" in de


def test_ohne_schema_kennung_ignoriert(tmp_path):
    (tmp_path / "x.json").write_text(json.dumps({"a": 1}), encoding="utf-8")
    ss = load_api_specs([tmp_path])
    assert not ss.services and ss.inventory[0]["status"] == "ignoriert"
