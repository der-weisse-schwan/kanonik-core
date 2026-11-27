# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Schnittstellen aus OpenAPI 3.x, AsyncAPI 2.x/3.x und JSON Schema lesen – in dasselbe Modell wie WSDL/XSD (SchemaSet).

Gedacht für Code First (quellcode/schnittstellen_aus_code.py erzeugt beide Dateien aus dem Quelltext), liest aber jede
OpenAPI-/AsyncAPI-Datei. Abbildung:

  OpenAPI   Tag (sonst erster Pfadteil) -> Service „REST_<tag>“; Pfad + Methode -> Operation (mep requestResponse);
            Anfrage (Parameter + requestBody) -> Nachricht „<operationId>.request“, Antwort 2xx -> „<operationId>.response“
  AsyncAPI  Dienst (x-kanonik-dienst, sonst Kanal) -> Service „Ereignisse_<dienst>“; Operation send/receive -> Operation
            (mep fireAndForget bzw. receive); Nachricht -> Nachricht mit ihrem Namen (Sender und Empfänger teilen sie)
  Schema    Eigenschaften -> Feldvorkommen (Gruppe bei Objekten, maxOccurs unbegrenzt bei Listen, minOccurs aus required,
            Facetten aus minLength/maxLength/minimum/maximum/pattern/enum). Datenelement (eigene Kennung): „<Schema>.<Feld>“,
            Parameter „<operationId>.<Name>“ – dasselbe DTO-Feld in mehreren Nachrichten ist ein Datenelement.
  x-kanonik-code an Operation und Feld -> Operation.code bzw. FieldOcc.code (Zuordnung zur Code-Stelle).

JSON Schema (G17), Entwürfe 4 bis 2020-12:
  eingebettet  $ref auf eine andere Datei (schemas/item.json#/$defs/Item) wird beim Lesen in die Beschreibung geholt
               (x-kanonik-extern); die Datei zählt dann nicht noch einmal als eigenständige Beschreibung.
  eigenständig Datei mit "$schema" (json-schema.org) bzw. *.schema.json/*.schema.yaml -> Service „Schema_<Ordner>“
               ohne Operationen; die Wurzel ist eine Nachricht (Name aus title, sonst Dateiname), ohne Wurzel-
               Eigenschaften jede Definition unter $defs/definitions mit Eigenschaften.
  Ausdrücke    allOf -> Eigenschaften und Pflichtfelder vereint; oneOf/anyOf -> Eigenschaften aller Varianten, keine
               Pflicht (eine Variante ohne null -> diese); type als Liste -> erster Typ außer null (mit null nicht
               Pflicht); const -> Aufzählung mit einem Wert; $defs wie components/schemas.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .wsdl_xsd import FieldOcc, Message, Operation, SchemaSet, Service

VERBEN = ("get", "put", "post", "delete", "patch", "head", "options")
TIEFE = 8


def _lesen(p: Path) -> dict:
    txt = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        return json.loads(txt)
    import yaml
    return yaml.safe_load(txt) or {}


def _ist_json_schema(p: Path, doc) -> bool:
    if not isinstance(doc, dict) or "openapi" in doc or "asyncapi" in doc:
        return False
    return "json-schema.org" in str(doc.get("$schema") or "") or ".schema." in p.name.lower()


def _bundeln(doc: dict, pfad: Path, benutzt: set[Path]) -> dict:
    """Externe $ref (andere Datei) in die Beschreibung holen: unter x-kanonik-extern/<Dateiname> und die Verweise
    darauf (auch die inneren Verweise der geholten Datei) auf #/x-kanonik-extern/<Dateiname>/… umschreiben."""
    extern: dict[str, dict] = {}
    namen: dict[Path, str] = {}

    def schluessel(f: Path) -> str:
        if f not in namen:
            stamm = f.name.split(".")[0] or "extern"
            n, i = stamm, 2
            while n in extern or n in namen.values():
                n, i = f"{stamm}{i}", i + 1
            namen[f] = n
        return namen[f]

    def gehe(knoten, basis: Path, praefix: str):
        if isinstance(knoten, list):
            return [gehe(x, basis, praefix) for x in knoten]
        if not isinstance(knoten, dict):
            return knoten
        neu = {}
        for k, v in knoten.items():
            if k == "$ref" and isinstance(v, str):
                datei, _, frag = v.partition("#")
                if datei and not re.match(r"^[a-z]+://", datei):
                    f = (basis.parent / datei).resolve()
                    n = schluessel(f)
                    if n not in extern and f.exists():
                        extern[n] = {}
                        benutzt.add(f)
                        extern[n] = gehe(_lesen(f), f, f"#/x-kanonik-extern/{n}")
                    v = f"#/x-kanonik-extern/{n}" + (("/" + frag.lstrip("/")) if frag.strip("/") else "")
                elif not datei and praefix:
                    v = praefix + ("/" + frag.lstrip("/") if frag.strip("/") else "")
            neu[k] = gehe(v, basis, praefix)
        return neu

    aus = gehe(doc, pfad, "")
    if extern:
        aus["x-kanonik-extern"] = extern
    return aus


def _wort(n: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", n or "").replace("_", " ").strip().lower()


class _Bau:
    def __init__(self, doc: dict):
        self.doc = doc

    def ref(self, s: dict | None) -> tuple[dict, str | None]:
        name = None
        for _ in range(10):
            if not isinstance(s, dict) or "$ref" not in s:
                break
            r = s["$ref"]
            name = r.rsplit("/", 1)[-1]
            cur = self.doc
            for teil in r.lstrip("#/").split("/"):
                cur = (cur or {}).get(teil.replace("~1", "/").replace("~0", "~"))
            s = cur
        if isinstance(s, dict) and s.get("title") and name in (self.doc.get("x-kanonik-extern") or {}):
            name = re.sub(r"\s+", "", str(s["title"]))       # ganze Datei eingebettet: Name aus title
        return (s if isinstance(s, dict) else {}), name

    def nachricht(self, code: str, teile: list[tuple[str, dict, bool, dict | None, str | None]]) -> Message:
        """teile: (Name, Schema, Pflicht, Code-Stelle, Datenelement-Präfix) direkt unter der Wurzel."""
        teil = code.split(".")
        titel = _wort(teil[-2]) + (" (Antwort)" if teil[-1] == "response" else "") \
            if len(teil) > 1 and teil[-1] in ("request", "response") else _wort(code)
        fields: list[FieldOcc] = [FieldOcc(message=code, path=code, parent_path=None, order=1, seq=0, depth=0,
                                           xml_name=code, kind="group", name_de=titel, name_en=titel)]
        for i, (n, s, pflicht, code_stelle, praefix) in enumerate(teile, start=1):
            self._feld(code, fields[0], n, s, pflicht, i, 1, fields, code_stelle, praefix, set())
        return Message(code=code, schema_version=None,
                       sha1=hashlib.sha1(json.dumps([t[:3] for t in teile], sort_keys=True, default=str).encode()).hexdigest(),
                       fields=fields, title=titel)

    def flach(self, s: dict) -> tuple[dict, bool]:
        """allOf/oneOf/anyOf, Typ-Liste und const zu einem Schema mit properties/required zusammenfassen.
        Zweiter Wert: null erlaubt (dann nicht Pflicht)."""
        s = dict(s or {})
        null = False
        t = s.get("type")
        if isinstance(t, list):
            null = "null" in t
            rest = [x for x in t if x != "null"]
            s["type"] = rest[0] if rest else None
        if s.get("nullable") is True:
            null = True
        if "const" in s and "enum" not in s:
            s["enum"] = [s["const"]]
        for k in ("allOf", "oneOf", "anyOf"):
            teile = s.pop(k, None)
            if not teile:
                continue
            aufgeloest = [self.ref(x) for x in teile]
            ohne_null = [x for x, _n in aufgeloest if x.get("type") != "null"]
            null = null or len(ohne_null) < len(aufgeloest)
            if k != "allOf" and len(ohne_null) == 1:
                typ = next(n for x, n in aufgeloest if x.get("type") != "null")
                ohne_null[0], _ = self.flach(ohne_null[0])
                s = {**ohne_null[0], **{a: b for a, b in s.items() if a not in ("properties", "required")}}
                if typ:
                    s["x-kanonik-typ"] = typ
                continue
            props = dict(s.get("properties") or {})
            req = list(s.get("required") or [])
            for x in ohne_null:
                x, _ = self.flach(x)
                props.update(x.get("properties") or {})
                if k == "allOf":
                    req += [r for r in x.get("required") or [] if r not in req]
                for a in ("type", "format", "pattern", "enum", "minLength", "maxLength", "minimum", "maximum", "items"):
                    if a in x and a not in s:
                        s[a] = x[a]
            if props:
                s["properties"], s["type"] = props, "object"
            if req:
                s["required"] = req
        return s, null

    def _feld(self, code, eltern: FieldOcc, name, s, pflicht, order, depth, out, code_stelle, de_id, stapel):
        roh = s or {}
        s, typname = self.ref(roh)
        s, null = self.flach(s)
        typname = s.pop("x-kanonik-typ", None) or typname
        pflicht = pflicht and not null
        maxo = 1
        if s.get("type") == "array":
            maxo = None
            s, inner = self.ref(s.get("items") or {})
            s, _ = self.flach(s)
            typname = inner or typname
        kinder = s.get("properties") or {}
        gruppe = bool(kinder) or s.get("type") == "object"
        fac = {k2: str(s[k]) for k, k2 in (("minLength", "minLength"), ("maxLength", "maxLength"), ("minimum", "minInclusive"),
                                           ("maximum", "maxInclusive"), ("exclusiveMinimum", "minExclusive"),
                                           ("exclusiveMaximum", "maxExclusive")) if k in s}
        if roh.get("type") == "array":
            for k, k2 in (("minItems", "minOccurs"), ("maxItems", "maxOccurs")):
                if k in roh:
                    fac[k2] = str(roh[k])
        f = FieldOcc(message=code, path=f"{eltern.path}/{name}", parent_path=eltern.path, order=order, seq=len(out),
                     depth=depth, xml_name=name, kind="group" if gruppe else "element", de_id=de_id,
                     name_de=_wort(name), name_en=_wort(name), de_type=typname,
                     format=s.get("format"), min_occurs=1 if pflicht else 0, max_occurs=maxo,
                     base=None if gruppe else (s.get("type") or roh.get("x-java-typ")), facets=fac,
                     patterns=[s["pattern"]] if s.get("pattern") else [],
                     enumeration=[str(x) for x in s.get("enum") or []],
                     code=roh.get("x-kanonik-code") or s.get("x-kanonik-code") if not code_stelle else code_stelle)
        out.append(f)
        if not gruppe or depth >= TIEFE or (typname and typname in stapel):
            return
        req = set(s.get("required") or [])
        for i, (n2, s2) in enumerate(kinder.items(), start=1):
            de2 = f"{typname or name}.{n2}"
            self._feld(code, f, n2, s2, n2 in req, i, depth + 1, out, (s2 or {}).get("x-kanonik-code"), de2,
                       stapel | ({typname} if typname else set()))


def _openapi(doc: dict, quelle: str, services: dict, messages: dict):
    b = _Bau(doc)
    version = str((doc.get("info") or {}).get("version") or "")
    for pfad, eintrag in (doc.get("paths") or {}).items():
        for verb in VERBEN:
            op = (eintrag or {}).get(verb)
            if not op:
                continue
            tag = (op.get("tags") or [None])[0] or (pfad.strip("/").split("/") or ["api"])[0] or "api"
            sname = f"REST_{tag}"
            svc = services.get(sname) or services.setdefault(sname, Service(
                name=sname, target_namespace=f"code:{tag}", port_type=None, service_element=None,
                documentation=f"REST-Endpunkte {tag} ({quelle})", artefakt_version=version, operations=[], message_files=[]))
            oid = op.get("operationId") or f"{verb}{pfad}"
            kurz = ".".join(oid.split(".")[-2:])
            teile = []
            for p in (eintrag.get("parameters") or []) + (op.get("parameters") or []):
                p, _ = b.ref(p)
                teile.append((p.get("name"), p.get("schema") or {}, bool(p.get("required")), p.get("x-kanonik-code"),
                              f"{kurz}.{p.get('name')}"))
            rb, _ = b.ref(op.get("requestBody") or {})
            for art, inhalt in (rb.get("content") or {}).items():
                sch = inhalt.get("schema") or {}
                _, tn = b.ref(sch)
                teile.append((tn or "body", sch, bool(rb.get("required")), rb.get("x-kanonik-code"), f"{kurz}.{tn or 'body'}"))
                break
            req_code = None
            if teile:
                req_code = f"{kurz}.request"
                messages[req_code] = b.nachricht(req_code, teile)
                svc.message_files.append(req_code)
            ant_code = None
            for st, r in (op.get("responses") or {}).items():
                if not str(st).startswith("2"):
                    continue
                r, _ = b.ref(r)
                for art, inhalt in (r.get("content") or {}).items():
                    sch = inhalt.get("schema") or {}
                    _, tn = b.ref(sch)
                    ant_code = f"{kurz}.response"
                    messages[ant_code] = b.nachricht(ant_code, [(tn or "body", sch, True, None, f"{kurz}.{tn or 'body'}")])
                    svc.message_files.append(ant_code)
                    break
                break
            svc.operations.append(Operation(name=kurz, service=sname, input_wrapper=None, message_code=req_code,
                                            output_wrapper=ant_code, output_empty=ant_code is None, fault=None,
                                            mep="requestResponse", soap_action=f"{verb.upper()} {pfad}",
                                            code=op.get("x-kanonik-code")))


def _asyncapi(doc: dict, quelle: str, services: dict, messages: dict):
    b = _Bau(doc)
    version = str((doc.get("info") or {}).get("version") or "")
    comp = (doc.get("components") or {}).get("messages") or {}

    def nachricht(m: dict) -> str:
        m, name = b.ref(m)
        code = m.get("name") or name or "Nachricht"
        if code not in messages:
            pay = m.get("payload") or {}
            _, tn = b.ref(pay)
            ps, _ = b.ref(pay)
            ps, _ = b.flach(ps)
            if ps.get("properties"):                          # Felder der Nutzlast direkt unter der Nachricht
                req = set(ps.get("required") or [])
                teile = [(n, s, n in req, (s or {}).get("x-kanonik-code"), f"{tn or code}.{n}")
                         for n, s in ps["properties"].items()]
            else:
                teile = [(tn or "payload", pay, True, None, f"{code}.payload")] if pay else []
            messages[code] = b.nachricht(code, teile)
            messages[code].fields[0].code = m.get("x-kanonik-code")
        return code

    ops = doc.get("operations") or {}
    if str(doc.get("asyncapi", "")).startswith("2"):                       # 2.x: publish/subscribe am Kanal
        ops = {}
        for cid, c in (doc.get("channels") or {}).items():
            for art, richtung in (("publish", "receive"), ("subscribe", "send")):
                if c.get(art):
                    ops[f"{cid}.{art}"] = {"action": richtung, "messages": [c[art].get("message")],
                                           "x-kanonik-dienst": c[art].get("x-kanonik-dienst") or cid,
                                           "x-kanonik-code": c[art].get("x-kanonik-code")}
    for oid, op in ops.items():
        dienst = op.get("x-kanonik-dienst") or (op.get("channel") or {}).get("$ref", "").rsplit("/", 1)[-1] or "ereignisse"
        sname = f"Ereignisse_{dienst}"
        svc = services.get(sname) or services.setdefault(sname, Service(
            name=sname, target_namespace=f"code:{dienst}", port_type=None, service_element=None,
            documentation=f"Ereignisse {dienst} ({quelle})", artefakt_version=version, operations=[], message_files=[]))
        msgs = op.get("messages") or []
        if not msgs and op.get("channel"):
            ch, _ = b.ref(op["channel"])
            msgs = list((ch.get("messages") or {}).values())
        for m in msgs:
            if isinstance(m, dict) and "$ref" in m and "/channels/" in m["$ref"]:
                n = m["$ref"].rsplit("/", 1)[-1]
                m = comp.get(n) and {"$ref": f"#/components/messages/{n}"} or m
            code = nachricht(m)
            if code not in svc.message_files:
                svc.message_files.append(code)
            stellen = op.get("x-kanonik-code")
            svc.operations.append(Operation(
                name=f"{'sendet' if op.get('action') == 'send' else 'empfaengt'} {code}", service=sname,
                input_wrapper=None, message_code=code, output_wrapper=None, output_empty=True, fault=None,
                mep="fireAndForget" if op.get("action") == "send" else "receive", soap_action=None,
                code=(stellen[0] if isinstance(stellen, list) and stellen else stellen) or None))


def _json_schema(doc: dict, f: Path, services: dict, messages: dict):
    """Eigenständiges JSON Schema -> Service „Schema_<Ordner>“ (ohne Operationen) mit Nachrichten."""
    b = _Bau(doc)
    sname = f"Schema_{f.parent.name or 'json'}"
    svc = services.get(sname) or services.setdefault(sname, Service(
        name=sname, target_namespace=f"schema:{f.parent.name}", port_type=None, service_element=None,
        documentation=f"JSON Schema ({f.parent.name})", artefakt_version=str(doc.get("version") or ""),
        operations=[], message_files=[]))
    wurzel, _ = b.flach(doc)
    defs = {**(doc.get("definitions") or {}), **(doc.get("$defs") or {})}
    if wurzel.get("properties"):
        kandidaten = [(str(doc.get("title") or f.name.split(".")[0]), wurzel)]
    else:
        kandidaten = [(n, d) for n, d in defs.items() if b.flach(b.ref(d)[0])[0].get("properties")]
    for name, s in kandidaten:
        code = re.sub(r"\s+", "", name)
        s, _ = b.flach(b.ref(s)[0])
        req = set(s.get("required") or [])
        teile = [(n, x, n in req, (x or {}).get("x-kanonik-code"), f"{code}.{n}") for n, x in (s.get("properties") or {}).items()]
        messages[code] = b.nachricht(code, teile)
        messages[code].fields[0].code = s.get("x-kanonik-code")
        if s.get("description"):
            messages[code].title = messages[code].title or s["description"]
        svc.message_files.append(code)


def load_api_specs(paths: list[Path]) -> SchemaSet:
    services: dict[str, Service] = {}
    messages: dict[str, Message] = {}
    inventory: list[dict] = []
    dateien = []
    for p in map(Path, paths):
        dateien += sorted(x for x in p.rglob("*") if x.suffix.lower() in (".yaml", ".yml", ".json")) if p.is_dir() else [p]
    gelesen: list[tuple[Path, dict]] = []
    for f in dateien:
        try:
            gelesen.append((f, _lesen(f)))
        except Exception as ex:  # noqa: BLE001
            inventory.append({"source": str(f), "file": f.name, "kind": "api", "status": "fehler", "note": str(ex)})
    benutzt: set[Path] = set()                        # über $ref eingebettete Dateien
    api = []
    for f, doc in gelesen:
        if isinstance(doc, dict) and ("openapi" in doc or "asyncapi" in doc):
            try:
                doc = _bundeln(doc, f, benutzt)
            except Exception as ex:  # noqa: BLE001
                inventory.append({"source": str(f), "file": f.name, "kind": "api", "status": "fehler", "note": f"$ref: {ex}"})
                continue
        api.append((f, doc))
    api.sort(key=lambda x: _ist_json_schema(*x))    # Beschreibungen zuerst, eigenständige Schemas danach
    for f, doc in api:
        vorher = (len(services), len(messages))
        if _ist_json_schema(f, doc) and f.resolve() in benutzt:
            inventory.append({"source": str(f), "file": f.name, "kind": "jsonschema", "status": "eingebettet",
                              "note": "über $ref in einer OpenAPI-/AsyncAPI-Beschreibung gelesen"})
            continue
        if _ist_json_schema(f, doc):
            _json_schema(doc, f, services, messages)
            art = "jsonschema"
        elif isinstance(doc, dict) and "openapi" in doc:
            _openapi(doc, f.name, services, messages)
            art = "openapi"
        elif isinstance(doc, dict) and "asyncapi" in doc:
            _asyncapi(doc, f.name, services, messages)
            art = "asyncapi"
        else:
            inventory.append({"source": str(f), "file": f.name, "kind": "api", "status": "ignoriert",
                              "note": "weder OpenAPI, AsyncAPI noch JSON Schema"})
            continue
        sha = hashlib.sha1(f.read_bytes()).hexdigest()[:12]
        inventory.append({"source": str(f), "archive": f.parent.name, "file": f.name, "kind": art, "status": "verwendet",
                          "bytes": f.stat().st_size, "sha1": sha,
                          "note": f"{len(services) - vorher[0]} Services, {len(messages) - vorher[1]} Nachrichten"})
        # Dokument je Service/Nachricht (Curator, Reiter „Dokument“): wie WSDL/XSD über archive + file
        for n in list(services)[vorher[0]:]:
            inventory.append({"source": str(f), "archive": f.parent.name, "file": f.name, "kind": "api_service",
                              "status": "verwendet", "service": n, "sha1": sha})
        for n in list(messages)[vorher[1]:]:
            inventory.append({"source": str(f), "archive": f.parent.name, "file": f.name, "kind": "api_message",
                              "status": "verwendet", "message": n, "sha1": sha})
    return SchemaSet(services=services, messages=messages, message_conflicts=[], inventory=inventory)
