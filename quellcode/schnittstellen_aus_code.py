#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Schnittstellen aus dem Code (Code First, G7/G8): OpenAPI- und AsyncAPI-Beschreibung aus out/code/java.json erzeugen.

REST (OpenAPI 3.1):
  - Endpunkte aus @RestController/@Controller mit @GetMapping/@PostMapping/@PutMapping/@PatchMapping/@DeleteMapping bzw.
    @RequestMapping (Pfad der Klasse + Pfad der Methode, Methode aus method=…).
  - Parameter aus @PathVariable/@RequestParam/@RequestHeader, Anfrage aus @RequestBody, Antwort aus dem Rückgabetyp
    (ResponseEntity, EntityModel, CollectionModel, Optional, Option, Mono/Flux, List/Set … werden ausgepackt).
Ereignisse (AsyncAPI 3.0):
  - Kafka/Spring Cloud Stream/Rabbit/JMS: @KafkaListener(topics) / @StreamListener / @RabbitListener / @JmsListener empfangen,
    new Message<Nutzlast>("Typ", …) bzw. send("Typ") senden (Topic aus den Konstanten, z. B. MessageSender.TOPIC_NAME).
  - Spring-Anwendungsereignisse: Domänenereignisse, die eine Methode erzeugt (sendet), und @EventListener-Methoden (empfaengt).
  - Nutzlast: die Klasse des Ereignisses bzw. der Typ aus new Message<Typ>(…).
Datentypen (components.schemas) aus den Klassen: Felder mit Typ (String -> string, UUID -> string/uuid, Instant -> date-time …),
verschachtelte Klassen als $ref, enum mit Werten, Pflicht aus @NonNull/@NotNull/@NotBlank/@NotEmpty, Grenzen aus @Size/@Min/
@Max/@Pattern/@Email/@Positive.

Jedes erzeugte Element trägt x-kanonik-code {dienst, klasse, methode|feld, datei, zeile}: die Zuordnung Schnittstelle -> Code.
Dieselbe Zuordnung flach: out/code/schnittstellen_code.json (Element, Art, Name, Code-Stelle).

  python quellcode/schnittstellen_aus_code.py [--domain library]
      -> out/code/openapi.yaml, out/code/asyncapi.yaml, out/code/schnittstellen_code.json, schnittstellen_stand.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kanonik import domain, paths  # noqa: E402

VERBEN = {"GetMapping": "get", "PostMapping": "post", "PutMapping": "put", "PatchMapping": "patch", "DeleteMapping": "delete"}
EINFACH = {
    "String": {"type": "string"}, "char": {"type": "string"}, "Character": {"type": "string"},
    "CharSequence": {"type": "string"},
    "UUID": {"type": "string", "format": "uuid"},
    "int": {"type": "integer", "format": "int32"}, "Integer": {"type": "integer", "format": "int32"},
    "short": {"type": "integer", "format": "int32"}, "Short": {"type": "integer", "format": "int32"},
    "byte": {"type": "integer", "format": "int32"}, "Byte": {"type": "integer", "format": "int32"},
    "long": {"type": "integer", "format": "int64"}, "Long": {"type": "integer", "format": "int64"},
    "BigInteger": {"type": "integer"},
    "double": {"type": "number", "format": "double"}, "Double": {"type": "number", "format": "double"},
    "float": {"type": "number", "format": "float"}, "Float": {"type": "number", "format": "float"},
    "BigDecimal": {"type": "number"}, "Number": {"type": "number"},
    "boolean": {"type": "boolean"}, "Boolean": {"type": "boolean"},
    "Instant": {"type": "string", "format": "date-time"}, "LocalDateTime": {"type": "string", "format": "date-time"},
    "ZonedDateTime": {"type": "string", "format": "date-time"}, "OffsetDateTime": {"type": "string", "format": "date-time"},
    "Date": {"type": "string", "format": "date-time"}, "Timestamp": {"type": "string", "format": "date-time"},
    "LocalDate": {"type": "string", "format": "date"}, "LocalTime": {"type": "string", "format": "time"},
    "Duration": {"type": "string", "format": "duration"}, "URI": {"type": "string", "format": "uri"},
    "URL": {"type": "string", "format": "uri"}, "byte[]": {"type": "string", "format": "byte"},
    "Object": {}, "JsonNode": {}, "ObjectNode": {"type": "object"},
}
AUSPACKEN = {"ResponseEntity", "HttpEntity", "EntityModel", "Optional", "Option", "Mono", "CompletableFuture",
             "CompletionStage", "Future", "Try", "Callable", "DeferredResult", "Resource", "Message", "Lazy"}
LISTEN = {"List", "Set", "Collection", "Iterable", "Stream", "Flux", "CollectionModel", "PagedModel", "Page",
          "Seq", "Array", "SortedSet", "LinkedList", "ArrayList", "HashSet", "Vector"}
KARTEN = {"Map", "HashMap", "LinkedHashMap", "TreeMap", "SortedMap"}
NICHTS = {"void", "Void", "", "ResponseEntity", "HttpEntity", "Unit"}
PFLICHT = {"NonNull", "NotNull", "NotBlank", "NotEmpty"}
LAUSCHER = {"KafkaListener": "kafka", "StreamListener": "spring-cloud-stream", "RabbitListener": "amqp",
            "JmsListener": "jms", "SqsListener": "sqs"}
SPRING_EREIGNIS = ("EventListener", "TransactionalEventListener")
TRANSPORT_SPRING = "spring-application-event"


def typ_zerlegen(t: str) -> tuple[str, list[str]]:
    """'ResponseEntity<CollectionModel<EntityModel<Hold>>>' -> ('ResponseEntity', ['CollectionModel<EntityModel<Hold>>'])."""
    t = (t or "").strip().rstrip(">") if (t or "").count(">") > (t or "").count("<") else (t or "").strip()
    if t.endswith("[]") and t != "byte[]":
        return "Array", [t[:-2]]
    if "<" not in t:
        return t.rsplit(".", 1)[-1] if not t[:1].islower() or "." not in t else t, []
    basis, rest = t.split("<", 1)
    rest = rest[:rest.rfind(">")] if ">" in rest else rest
    args, tiefe, cur = [], 0, ""
    for c in rest:
        if c == "<":
            tiefe += 1
        elif c == ">":
            tiefe -= 1
        if c == "," and tiefe == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += c
    if cur.strip():
        args.append(cur.strip())
    return basis.strip().rsplit(".", 1)[-1], args


def _pfad(args: dict) -> str:
    v = args.get("path") or args.get("value") or ""
    v = v.strip()
    if v.startswith("{") and v.endswith("}") and ('"' in v or "," in v):      # Feld {"/a", "/b"}: erster Pfad
        v = v[1:-1].split(",")[0]
    return v.strip().strip('"')


def _verbinden(a: str, b: str) -> str:
    p = "/" + "/".join(x for x in (a.strip("/"), b.strip("/")) if x)
    return re.sub(r"/+", "/", p)


def im_paket(paket: str, pakete: list[str]) -> bool:
    """Ohne Angabe jedes Paket; sonst das Paket selbst oder ein Unterpaket (com.x passt zu com.x.api, nicht zu com.xy)."""
    return not pakete or any(paket == p or paket.startswith(p + ".") for p in pakete)


def pakete_der_domaene() -> list[str]:
    """domain.yaml schnittstellen: Eintrag adapter code-first, pakete: [com.example.api, …]."""
    if paths.DOMAIN is None:
        return []
    for e in domain.info().get("schnittstellen") or []:
        if isinstance(e, dict) and e.get("adapter") == "code-first":
            p = e.get("pakete") or []
            return [str(x) for x in (p if isinstance(p, list) else [p])]
    return []


class Erzeuger:
    def __init__(self, java: dict, titel: str = "", version: str = "0", quelle: dict | None = None,
                 pakete: list[str] | None = None):
        self.java, self.titel, self.version, self.quelle = java, titel, version, quelle or {}
        self.klassen = []                      # (dienst, klasse)
        for dn, d in (java.get("dienste") or {}).items():
            for k in d.get("klassen") or []:
                self.klassen.append((dn, k))
        # Schnittstellen nur aus diesen Paketen (mit Unterpaketen); Datentypen kommen aus allen Klassen
        self.pakete = [p.strip().strip(".") for p in (pakete or []) if p and p.strip().strip(".")]
        self.ops = [(dn, k) for dn, k in self.klassen if im_paket(k.get("paket") or "", self.pakete)]
        self.nach_name: dict[str, list[tuple[str, dict]]] = {}
        for dn, k in self.klassen:
            self.nach_name.setdefault(k["name"].rsplit(".", 1)[-1], []).append((dn, k))
            if "." in k["name"]:
                self.nach_name.setdefault(k["name"], []).append((dn, k))
        self.konst: dict[str, str] = {}
        for _, k in self.klassen:
            for n, v in (k.get("konstanten") or {}).items():
                self.konst[n] = v
                self.konst[f"{k['name'].rsplit('.', 1)[-1]}.{n}"] = v
        self.schemas: dict[str, dict] = {}
        self.schema_name: dict[int, str] = {}
        self.zuordnung: list[dict] = []

    # ------------------------------------------------------------------ Code-Stellen
    def stelle(self, dn, k, methode=None, feld=None, zeile=None) -> dict:
        s = {"dienst": dn, "klasse": f"{k['paket']}.{k['name']}" if k.get("paket") else k["name"], "datei": k.get("datei"),
             "zeile": zeile or k.get("zeile")}
        if methode:
            s["methode"] = methode
        if feld:
            s["feld"] = feld
        if self.quelle:
            from kanonik.code_quelle import permalink
            url = permalink(self.quelle, s["datei"], s["zeile"])
            if url:
                s["url"] = url
        return s

    def merken(self, element: str, art: str, name: str, stelle: dict):
        self.zuordnung.append({"element": element, "art": art, "name": name, "code": stelle})

    # ------------------------------------------------------------------ Typen
    def klasse(self, name: str, dn: str | None = None, bei: dict | None = None):
        kand = self.nach_name.get(name) or self.nach_name.get(name.rsplit(".", 1)[-1]) or []
        kand = [x for x in kand if x[1]["art"] in ("class", "record", "enum", "interface")]
        if not kand:
            return None
        if bei is not None:
            for pr in (lambda x: x[1]["datei"] == bei.get("datei"), lambda x: x[1]["paket"] == bei.get("paket")):
                t = [x for x in kand if pr(x)]
                if t:
                    return t[0]
        if dn:
            t = [x for x in kand if x[0] == dn]
            if t:
                return t[0]
        return kand[0]

    def _schluessel(self, k: dict) -> str:
        if id(k) in self.schema_name:
            return self.schema_name[id(k)]
        kurz = k["name"].replace(".", "_")
        name = kurz
        if name in self.schemas or sum(1 for _, x in self.klassen if x["name"] == k["name"]) > 1:
            name = f"{(k.get('paket') or '').rsplit('.', 1)[-1]}_{kurz}".strip("_")
            i = 2
            while name in self.schemas:
                name, i = f"{name}{i}", i + 1
        self.schema_name[id(k)] = name
        return name

    def schema(self, t: str, dn: str | None = None, bei: dict | None = None) -> dict | None:
        """Schema eines Java-Typs ($ref für Klassen des Repositorys); None für void."""
        basis, args = typ_zerlegen(t)
        if basis in NICHTS and not args:
            return None
        if basis in EINFACH:
            return dict(EINFACH[basis])
        if basis in AUSPACKEN:
            return self.schema(args[-1], dn, bei) if args else None
        if basis == "Either" and args:               # vavr: Fehlerfall links, Erfolg rechts
            return self.schema(args[-1], dn, bei)
        if basis in LISTEN:
            inner = self.schema(args[0], dn, bei) if args else {}
            return {"type": "array", "items": inner or {}}
        if basis in KARTEN:
            return {"type": "object", "additionalProperties": (self.schema(args[-1], dn, bei) if args else {}) or {}}
        if basis in ("Tuple2", "Pair") and args:
            return {"type": "array", "items": {"oneOf": [x for x in (self.schema(a, dn, bei) for a in args) if x]}}
        gef = self.klasse(basis, dn, bei)
        if not gef:
            return {"type": "string", "x-java-typ": t}
        return {"$ref": f"#/components/schemas/{self.klassen_schema(*gef)}"}

    def klassen_schema(self, dn: str, k: dict) -> str:
        name = self._schluessel(k)
        if name in self.schemas:
            return name
        s: dict = {"title": k["name"].rsplit(".", 1)[-1], "x-kanonik-code": self.stelle(dn, k)}
        self.schemas[name] = s                               # vor den Feldern: Zyklen
        self.merken(f"#/components/schemas/{name}", "datentyp", s["title"], s["x-kanonik-code"])
        if k["art"] == "enum":
            s.update({"type": "string", "enum": list(k.get("werte") or [])})
            return name
        felder, req, gesehen = {}, [], set()
        kette, cur = [], (dn, k)
        while cur and len(kette) < 6 and id(cur[1]) not in gesehen:     # geerbte Felder zuerst
            gesehen.add(id(cur[1]))
            kette.insert(0, cur)
            cur = self.klasse(typ_zerlegen(cur[1]["erbt"])[0], cur[0], cur[1]) if cur[1].get("erbt") else None
        for dn2, k2 in kette:
            for f in k2.get("felder") or []:
                if f.get("statisch") or re.fullmatch(r"[A-Z][A-Z0-9_]+", f["name"]) or f["name"] in felder:
                    continue
                fs = self.schema(f["typ"], dn2, k2) or {}
                fs = dict(fs)
                anns = {a["name"]: a.get("args") or {} for a in f.get("annotationen") or []}
                self._grenzen(fs, anns)
                for a in ("JsonProperty", "SerializedName"):
                    if anns.get(a, {}).get("value"):
                        fs["x-java-feld"] = f["name"]
                fname = (anns.get("JsonProperty") or {}).get("value") or f["name"]
                stelle = self.stelle(dn2, k2, feld=f["name"], zeile=f.get("zeile"))
                fs["x-kanonik-code"] = stelle
                felder[fname] = fs
                self.merken(f"#/components/schemas/{name}/properties/{fname}", "feld", fname, stelle)
                if PFLICHT & set(anns):
                    req.append(fname)
        s["type"] = "object"
        s["properties"] = felder
        if req:
            s["required"] = req
        return name

    @staticmethod
    def _grenzen(fs: dict, anns: dict):
        def zahl(v):
            try:
                return int(v)
            except (TypeError, ValueError):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return None
        ist_liste = fs.get("type") == "array"
        if "Size" in anns or "Length" in anns:
            a = anns.get("Size") or anns.get("Length")
            for k, z in (("min", "minItems" if ist_liste else "minLength"), ("max", "maxItems" if ist_liste else "maxLength")):
                if zahl(a.get(k)) is not None:
                    fs[z] = zahl(a.get(k))
        for k, z in (("Min", "minimum"), ("Max", "maximum"), ("DecimalMin", "minimum"), ("DecimalMax", "maximum")):
            if k in anns and zahl(anns[k].get("value")) is not None:
                fs[z] = zahl(anns[k].get("value"))
        if "Positive" in anns:
            fs["exclusiveMinimum"] = 0
        if "PositiveOrZero" in anns:
            fs["minimum"] = 0
        if "Pattern" in anns and anns["Pattern"].get("regexp"):
            fs["pattern"] = anns["Pattern"]["regexp"]
        if "Email" in anns:
            fs["format"] = "email"
        if "NotBlank" in anns and fs.get("type") == "string":
            fs.setdefault("minLength", 1)

    # ------------------------------------------------------------------ REST
    def openapi(self) -> dict:
        pfade: dict[str, dict] = {}
        tags, vergeben = [], set()
        for dn, k in self.ops:
            kann = {a["name"] for a in k.get("annotationen") or []}
            basis = next((_pfad(a.get("args") or {}) for a in k.get("annotationen") or [] if a["name"] == "RequestMapping"), "")
            for m in k.get("methoden") or []:
                anns = m.get("annotationen") or []
                abb = next((a for a in anns if a["name"] in VERBEN or a["name"] == "RequestMapping"), None)
                if not abb or not (kann & {"RestController", "Controller", "RepositoryRestController"} or basis):
                    continue
                args = abb.get("args") or {}
                verb = VERBEN.get(abb["name"]) or (args.get("method") or "GET").rsplit(".", 1)[-1].lower()
                pfad = _verbinden(basis, _pfad(args))
                op_id = f"{dn}.{k['name'].rsplit('.', 1)[-1]}.{m['name']}"
                i = 2
                while op_id in vergeben:                         # überladene Methoden: eindeutige operationId
                    op_id, i = f"{dn}.{k['name'].rsplit('.', 1)[-1]}.{m['name']}_{i}", i + 1
                vergeben.add(op_id)
                stelle = self.stelle(dn, k, methode=m["name"], zeile=m.get("zeile"))
                op = {"operationId": op_id, "tags": [dn], "summary": re.sub(r"(?<!^)(?=[A-Z])", " ", m["name"]).lower(),
                      "x-kanonik-code": stelle}
                zeiger = f"#/paths/{pfad.replace('~', '~0').replace('/', '~1')}/{verb}"
                self.merken(zeiger, "operation", f"{verb.upper()} {pfad}", stelle)
                params = []
                for p in m.get("parameter") or []:
                    pa = {a["name"]: a.get("args") or {} for a in p.get("annotationen") or []}
                    ort = "path" if "PathVariable" in pa else "query" if "RequestParam" in pa else \
                        "header" if "RequestHeader" in pa else None
                    if "RequestBody" in pa:
                        sch = self.schema(p["typ"], dn, k) or {}
                        op["requestBody"] = {"required": pa["RequestBody"].get("required", "true") != "false",
                                             "content": {"application/json": {"schema": sch}},
                                             "x-kanonik-code": {**stelle, "parameter": p["name"]}}
                        self.merken(zeiger + "/requestBody", "anfrage", p["name"], {**stelle, "parameter": p["name"]})
                        continue
                    if not ort:
                        continue
                    a2 = pa.get({"path": "PathVariable", "query": "RequestParam", "header": "RequestHeader"}[ort])
                    name = a2.get("value") or a2.get("name") or p["name"]
                    pflicht = ort == "path" or (a2.get("required", "true") != "false" and "defaultValue" not in a2)
                    params.append({"name": name, "in": ort, "required": pflicht,
                                   "schema": self.schema(p["typ"], dn, k) or {"type": "string"},
                                   "x-kanonik-code": {**stelle, "parameter": p["name"]}})
                    self.merken(f"{zeiger}/parameters/{name}", "parameter", name, {**stelle, "parameter": p["name"]})
                if params:
                    op["parameters"] = params
                ant = self.schema(m.get("rueckgabe") or "", dn, k)
                art = "text/plain" if ant == {"type": "string"} else "application/json"
                op["responses"] = {"200": {"description": "OK", **({"content": {art: {"schema": ant}}} if ant else {})}}
                if ant:
                    self.merken(zeiger + "/responses/200", "antwort", m.get("rueckgabe") or "", stelle)
                pfade.setdefault(pfad, {})[verb] = op
                if dn not in tags:
                    tags.append(dn)
        return {"openapi": "3.1.0",
                "info": {"title": f"{self.titel} – REST (aus dem Code)".strip(" –"), "version": self.version,
                         "description": "Erzeugt von Kanonik aus dem Quelltext (Code First); x-kanonik-code verweist je "
                                        "Element auf die Code-Stelle."},
                "tags": [{"name": t} for t in tags], "paths": dict(sorted(pfade.items())),
                "components": {"schemas": {}}}

    # ------------------------------------------------------------------ Ereignisse
    def _thema(self, v: str) -> str:
        v = (v or "").strip()
        if v.startswith("{") and v.endswith("}"):
            v = v[1:-1].split(",")[0]
        v = v.strip().strip('"')
        return self.konst.get(v) or self.konst.get(v.rsplit(".", 1)[-1]) or v

    def asyncapi(self) -> dict:
        kanaele: dict[str, dict] = {}
        nachrichten: dict[str, dict] = {}
        ops: dict[str, dict] = {}
        nutzlast: dict[str, tuple[str, str, dict]] = {}       # Nachricht -> (Typ, Dienst, Klasse)
        themen = set()
        for dn, k in self.ops:
            for m in k.get("methoden") or []:
                for a in m.get("annotationen") or []:
                    if a["name"] in LAUSCHER:
                        t = (a.get("args") or {})
                        themen.add(self._thema(t.get("topics") or t.get("destination") or t.get("queues") or t.get("value") or ""))
                for x in m.get("sendet_mit") or []:
                    n, t = x.split(":", 1)
                    nutzlast.setdefault(n, (t, dn, k))
        thema_vorgabe = next(iter(themen)) if len(themen) == 1 else None

        def kanal(transport: str, thema: str | None) -> str:
            cid = re.sub(r"[^\w.-]", "_", f"{transport}:{thema}" if thema else transport)
            if cid not in kanaele:
                kanaele[cid] = {"address": thema or None, "messages": {},
                                "description": "Spring-Anwendungsereignisse (im Prozess)" if transport == TRANSPORT_SPRING
                                else f"{transport}-Topic", "x-kanonik-transport": transport}
            return cid

        def nachricht(name: str, dn: str, k: dict, stelle: dict) -> str:
            if name in nachrichten:
                return name
                                                                # Nutzlast: Ereignisklasse oder Typ aus new Message<T>
            gef = self.klasse(name, dn, k)
            if gef:
                pay, code = {"$ref": f"#/components/schemas/{self.klassen_schema(*gef)}"}, self.stelle(*gef)
            elif name in nutzlast:
                t, dn2, k2 = nutzlast[name]
                pay, code = self.schema(t, dn2, k2) or {}, self.stelle(dn2, k2)      # Code-Stelle des Senders
            else:
                pay, code = {"type": "object", "x-kanonik-nutzlast": "unbekannt"}, stelle
            nachrichten[name] = {"name": name, "title": re.sub(r"(?<!^)(?=[A-Z])", " ", name), "payload": pay,
                                 "x-kanonik-code": code}
            self.merken(f"#/components/messages/{name}", "nachricht", name, code)
            return name

        for dn, k in self.ops:
            for m in k.get("methoden") or []:
                anns = {a["name"]: a.get("args") or {} for a in m.get("annotationen") or []}
                lauscher = next((a for a in anns if a in LAUSCHER), None)
                mit = {x.split(":", 1)[0] for x in m.get("sendet_mit") or []}
                stelle = self.stelle(dn, k, methode=m["name"], zeile=m.get("zeile"))
                for richtung, namen in (("send", m.get("sendet") or []), ("receive", m.get("empfaengt") or [])):
                    for n in namen:
                        if richtung == "send":
                            transport = "kafka" if n in mit or lauscher or n not in self.nach_name else TRANSPORT_SPRING
                        else:
                            transport = LAUSCHER[lauscher] if lauscher else TRANSPORT_SPRING
                        if transport == TRANSPORT_SPRING:
                            thema = None
                        elif lauscher:
                            t = anns[lauscher]
                            thema = self._thema(t.get("topics") or t.get("destination") or t.get("queues") or "") or thema_vorgabe
                        else:
                            thema = thema_vorgabe
                        cid = kanal(transport, thema)
                        nm = nachricht(n, dn, k, stelle)
                        kanaele[cid]["messages"][nm] = {"$ref": f"#/components/messages/{nm}"}
                        oid = f"{dn}.{'sendet' if richtung == 'send' else 'empfaengt'}.{nm}"
                        op = ops.setdefault(oid, {"action": richtung, "channel": {"$ref": f"#/channels/{cid}"},
                                                  "messages": [{"$ref": f"#/channels/{cid}/messages/{nm}"}],
                                                  "x-kanonik-dienst": dn, "x-kanonik-code": []})
                        if stelle not in op["x-kanonik-code"]:
                            op["x-kanonik-code"].append(stelle)
                            self.merken(f"#/operations/{oid}", "ereignis_" + ("senden" if richtung == "send" else "empfangen"),
                                        nm, stelle)
        for c in kanaele.values():
            if c["address"] is None:
                del c["address"]
        return {"asyncapi": "3.0.0",
                "info": {"title": f"{self.titel} – Ereignisse (aus dem Code)".strip(" –"), "version": self.version,
                         "description": "Erzeugt von Kanonik aus dem Quelltext (Code First); x-kanonik-code verweist je "
                                        "Element auf die Code-Stelle."},
                "channels": dict(sorted(kanaele.items())), "operations": dict(sorted(ops.items())),
                "components": {"messages": dict(sorted(nachrichten.items())), "schemas": {}}}

    def alles(self) -> tuple[dict, dict]:
        oa = self.openapi()
        oa_schemas = dict(self.schemas)
        aa = self.asyncapi()
        oa["components"]["schemas"] = _erreichbar(oa, self.schemas)
        aa["components"]["schemas"] = _erreichbar(aa, self.schemas)
        del oa_schemas
        return oa, aa


def _erreichbar(doc: dict, schemas: dict) -> dict:
    """Nur die Schemas, die das Dokument (transitiv) verwendet."""
    seen, stack = set(), [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            r = x.get("$ref")
            if isinstance(r, str) and r.startswith("#/components/schemas/"):
                n = r.rsplit("/", 1)[-1]
                if n not in seen and n in schemas:
                    seen.add(n)
                    stack.append(schemas[n])
            stack.extend(v for k, v in x.items() if k != "x-kanonik-code")
        elif isinstance(x, list):
            stack.extend(x)
    return {n: schemas[n] for n in sorted(seen)}


def yaml_text(doc: dict) -> str:
    import yaml

    class OhneAnker(yaml.SafeDumper):              # gleiche Code-Stelle mehrfach: ausschreiben statt &id/*id
        def ignore_aliases(self, data):
            return True
    return yaml.dump(doc, Dumper=OhneAnker, allow_unicode=True, sort_keys=False, width=120)


def erzeugen(java: dict, titel: str = "", version: str = "0", quelle: dict | None = None,
             pakete: list[str] | None = None) -> tuple[dict, dict, list[dict]]:
    e = Erzeuger(java, titel, version, quelle, pakete)
    oa, aa = e.alles()
    zu = [z for z in e.zuordnung
          if not z["element"].startswith("#/components/schemas/")
          or z["element"].split("/")[3] in oa["components"]["schemas"] or z["element"].split("/")[3] in aa["components"]["schemas"]]
    for z in zu:
        z["datei"] = "asyncapi.yaml" if z["element"].startswith(("#/operations", "#/components/messages", "#/channels")) \
            or (z["element"].startswith("#/components/schemas/") and z["element"].split("/")[3] not in oa["components"]["schemas"]) \
            else "openapi.yaml"
    return oa, aa, zu


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    domain.argument(ap)
    ap.add_argument("--java", type=Path, default=None, help="Standard: out/code/java.json")
    ap.add_argument("--out", type=Path, default=None, help="Standard: out/code")
    ap.add_argument("--pakete", default=None, help="nur Schnittstellen aus diesen Paketen (Komma; Standard: domain.yaml "
                                                    "schnittstellen code-first pakete, sonst alle)")
    a = ap.parse_args(argv)
    src = a.java or paths.OUT / "code" / "java.json"
    if not src.exists():
        print(f"übersprungen: {src} fehlt (zuerst quellcode/java_leser.py)")
        return 0
    java = json.loads(src.read_text(encoding="utf-8"))
    info = domain.info() if paths.DOMAIN is not None else {}
    from kanonik.code_quelle import code_quelle
    quelle = code_quelle()
    pakete = [x for x in a.pakete.split(",")] if a.pakete is not None else pakete_der_domaene()
    oa, aa, zu = erzeugen(java, info.get("name") or "", str(quelle.get("commit") or "0")[:12], quelle, pakete)
    out = a.out or paths.OUT / "code"
    out.mkdir(parents=True, exist_ok=True)
    (out / "openapi.yaml").write_text(yaml_text(oa), encoding="utf-8")
    (out / "asyncapi.yaml").write_text(yaml_text(aa), encoding="utf-8")
    (out / "schnittstellen_code.json").write_text(json.dumps(zu, ensure_ascii=False, indent=1), encoding="utf-8")
    import time                                     # Stand für die Eingaben-Sicht: mit welchem Paketfilter erzeugt
    (out / "schnittstellen_stand.json").write_text(json.dumps({
        "pakete": [p.strip() for p in pakete if p.strip()], "erzeugt": time.strftime("%Y-%m-%d %H:%M"),
        "commit": quelle.get("commit")}, ensure_ascii=False, indent=1), encoding="utf-8")
    n_ops = sum(len(v) for v in oa["paths"].values())
    if [p for p in pakete if p.strip()]:
        print(f"nur Pakete: {', '.join(p.strip() for p in pakete if p.strip())}")
    print(f"{n_ops} REST-Operationen, {len(aa['operations'])} Ereignis-Operationen, {len(aa['components']['messages'])} "
          f"Nachrichten, {len(oa['components']['schemas']) + len(aa['components']['schemas'])} Datentypen, {len(zu)} "
          f"Zuordnungen -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
