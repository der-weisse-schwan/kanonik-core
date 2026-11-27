# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Parser für WSDL-Services und die zugehörigen Nachrichten-XSDs.

Liest Service-Archive (ZIP mit *.wsdl + *.xsd) direkt aus dem Archiv und liefert
- Service, Operationen (mit Eingangsnachricht, MEP, Fault),
- Nachrichten und deren Feldvorkommen (Pfad, Kennung des Datenelements, Namen de/en, Status, Format,
  PCRE, Codelisten, min/maxOccurs, XSD-Facetten).

Die Nachrichtentypen sind in den XSDs inline definiert; benannte Typen gibt es nur über die Annotation
„type“. Annotationen stehen in xs:annotation/xs:documentation als Elemente id, name (xml:lang), type,
status, format, pcre, list – im Namensraum KG_XSD_ANNOTATION (kg.cli --xsd-annotation), ohne Angabe in jedem.
"""
from __future__ import annotations

import hashlib
import os
import re
import zipfile
from dataclasses import dataclass, field, asdict
from pathlib import Path
from xml.etree import ElementTree as ET

XS = "{http://www.w3.org/2001/XMLSchema}"
WSDL = "{http://schemas.xmlsoap.org/wsdl/}"
SOAP = "{http://schemas.xmlsoap.org/wsdl/soap/}"
ANNOTATION_NS = os.environ.get("KG_XSD_ANNOTATION")       # Namensraum der Annotationen (Domäne)
ANNOTATION_NAMEN = {"id", "name", "type", "status", "format", "pcre", "list"}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

FACETS = ("length", "minLength", "maxLength", "totalDigits", "fractionDigits",
          "minInclusive", "maxInclusive", "minExclusive", "maxExclusive")


@dataclass
class FieldOcc:
    """Ein Vorkommen eines Elements in einer Nachricht (Baumknoten)."""
    message: str
    path: str                 # XML-Pfad ab Nachrichtenwurzel, z. B. HOLDPL/Hold/BookId
    parent_path: str | None
    order: int                # Position unter dem Elternknoten (1-basiert)
    seq: int                  # Dokumentreihenfolge in der Nachricht (0 = Wurzel)
    depth: int
    xml_name: str
    kind: str                 # "group" | "element"
    de_id: str | None = None
    name_de: str | None = None
    name_en: str | None = None
    de_type: str | None = None
    status: str | None = None
    format: str | None = None
    pcre: str | None = None
    codelists: list[str] = field(default_factory=list)
    min_occurs: int = 1
    max_occurs: int | None = 1  # None = unbounded
    base: str | None = None
    facets: dict = field(default_factory=dict)
    patterns: list[str] = field(default_factory=list)
    enumeration: list[str] = field(default_factory=list)
    code: dict | None = None  # Code First: Code-Stelle des Felds (Dienst, Klasse, Feld, Datei, Zeile)

    @property
    def uid(self) -> str:
        return f"occ:{self.path}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["uid"] = self.uid
        return d


@dataclass
class Message:
    code: str                 # z. B. HOLDPL
    schema_version: str | None
    sha1: str
    fields: list[FieldOcc]
    title: str | None = None  # Code First: lesbarer Name (ohne Nachrichtenstruktur-JSON)

    @property
    def root(self) -> FieldOcc:
        return self.fields[0]


@dataclass
class Operation:
    name: str
    service: str
    input_wrapper: str | None
    message_code: str | None
    output_wrapper: str | None
    output_empty: bool
    fault: str | None
    mep: str | None           # z. B. fireAndForgetMEP
    soap_action: str | None
    code: dict | None = None  # Code First: Code-Stelle (Dienst, Klasse, Methode, Datei, Zeile)


@dataclass
class Service:
    name: str                 # Archivname ohne .zip, z. B. de.beispiel.service.ProcessOrderStandard1
    target_namespace: str
    port_type: str | None
    service_element: str | None
    documentation: str
    artefakt_version: str | None
    operations: list[Operation]
    message_files: list[str]

    @property
    def short_name(self) -> str:
        return self.name.rsplit(".", 1)[-1]

    @property
    def direction(self) -> str:
        """Process* = System -> Teilnehmer (teilnehmerseitige Verarbeitung), sonst Teilnehmer -> System.
        Code First (Namensraum code:…): rest bzw. ereignisse; JSON Schema (schema:…): schema."""
        if (self.target_namespace or "").startswith("schema:"):
            return "schema"
        if (self.target_namespace or "").startswith("code:"):
            return "rest" if self.name.startswith("REST_") else "ereignisse"
        return "system_an_teilnehmer" if self.short_name.startswith("Process") else "teilnehmer_an_system"


# --------------------------------------------------------------------------- XSD

def _annotation(el: ET.Element) -> dict:
    doc = el.find(f"{XS}annotation/{XS}documentation")
    out: dict = {"codelists": []}
    if doc is None:
        return out
    for c in doc:
        ns, _, tag = c.tag[1:].partition("}") if c.tag.startswith("{") else ("", "", c.tag)
        if (ANNOTATION_NS and ns != ANNOTATION_NS) or (not ANNOTATION_NS and (not ns or tag not in ANNOTATION_NAMEN)):
            continue
        val = c.get("value")
        if tag == "name":
            out[f"name_{c.get(XML_LANG)}"] = val
        elif tag == "list":
            # Mehrfachangaben kommen als "D0754; D0380; D0213"
            out["codelists"] += [x for x in re.split(r"[;,\s]+", val or "") if x]
        else:
            out[tag] = val
    return out


def _occurs(v: str | None, default: int = 1) -> int | None:
    if v is None:
        return default
    return None if v == "unbounded" else int(v)


def _walk(el, message, parent: FieldOcc | None, order, depth, out: list[FieldOcc]):
    name = el.get("name") or el.get("ref", "").split(":")[-1]
    path = f"{parent.path}/{name}" if parent else name
    a = _annotation(el)
    ct = el.find(f"{XS}complexType")
    st = el.find(f"{XS}simpleType")
    occ = FieldOcc(
        message=message, path=path, parent_path=parent.path if parent else None, order=order,
        seq=len(out), depth=depth, xml_name=name, kind="group" if ct is not None else "element",
        de_id=a.get("id"), name_de=a.get("name_de"), name_en=a.get("name_en"),
        de_type=a.get("type"), status=a.get("status"), format=a.get("format"), pcre=a.get("pcre"),
        codelists=a["codelists"], min_occurs=_occurs(el.get("minOccurs")),
        max_occurs=_occurs(el.get("maxOccurs")),
    )
    if st is not None:
        r = st.find(f"{XS}restriction")
        if r is not None:
            occ.base = r.get("base")
            for f in FACETS:
                x = r.find(f"{XS}{f}")
                if x is not None:
                    occ.facets[f] = x.get("value")
            occ.patterns = [p.get("value") for p in r.findall(f"{XS}pattern")]
            occ.enumeration = [e.get("value") for e in r.findall(f"{XS}enumeration")]
    out.append(occ)
    if ct is not None:
        seq = next((x for x in (ct.find(f"{XS}sequence"), ct.find(f"{XS}choice"),
                                ct.find(f"{XS}all")) if x is not None), None)
        if seq is not None:
            for i, child in enumerate(seq.findall(f"{XS}element"), start=1):
                _walk(child, message, occ, i, depth + 1, out)


def parse_message_xsd(data: bytes, code: str | None = None) -> Message:
    root = ET.fromstring(data)
    top = [e for e in root.findall(f"{XS}element")]
    if len(top) != 1:
        raise ValueError(f"Erwarte genau ein Wurzelelement, gefunden {len(top)}")
    code = code or top[0].get("name")
    fields: list[FieldOcc] = []
    _walk(top[0], code, None, 1, 0, fields)
    return Message(code=code, schema_version=root.get("version"),
                   sha1=hashlib.sha1(data).hexdigest(), fields=fields)


# -------------------------------------------------------------------------- WSDL

def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def parse_wsdl(data: bytes, name: str) -> Service:
    root = ET.fromstring(data)
    tns = root.get("targetNamespace")
    doc_el = root.find(f"{WSDL}documentation")
    artefakt = doc_el.find("artefaktVersion") if doc_el is not None else None
    documentation = ""
    if doc_el is not None:
        documentation = re.sub(r"\s+", " ", (doc_el.text or "")).strip()

    # Wrapper-Elemente: processX -> ref ext:<Nachricht> ; processXResponse -> emptyType
    wrappers: dict[str, str | None] = {}
    empty: set[str] = set()
    for schema in root.iter(f"{XS}schema"):
        for el in schema.findall(f"{XS}element"):
            nm = el.get("name")
            if el.get("type", "").endswith("emptyType"):
                empty.add(nm)
                continue
            ref = el.find(f".//{XS}element[@ref]")
            wrappers[nm] = ref.get("ref").split(":")[-1] if ref is not None else None

    msg_part: dict[str, str] = {}
    for m in root.findall(f"{WSDL}message"):
        p = m.find(f"{WSDL}part")
        if p is not None:
            msg_part[m.get("name")] = p.get("element", "").split(":")[-1]

    soap_actions = {}
    for b in root.findall(f"{WSDL}binding"):
        for op in b.findall(f"{WSDL}operation"):
            so = op.find(f"{SOAP}operation")
            soap_actions[op.get("name")] = so.get("soapAction") if so is not None else None

    pt = root.find(f"{WSDL}portType")
    ops: list[Operation] = []
    for op in pt.findall(f"{WSDL}operation") if pt is not None else []:
        d = op.find(f"{WSDL}documentation")
        mep = next((c.tag for c in d), None) if d is not None else None
        inp = op.find(f"{WSDL}input")
        out = op.find(f"{WSDL}output")
        flt = op.find(f"{WSDL}fault")
        in_w = msg_part.get(inp.get("message").split(":")[-1]) if inp is not None else None
        out_w = msg_part.get(out.get("message").split(":")[-1]) if out is not None else None
        ops.append(Operation(
            name=op.get("name"), service=name, input_wrapper=in_w,
            message_code=wrappers.get(in_w), output_wrapper=out_w,
            output_empty=out_w in empty if out_w else True,
            fault=flt.get("name") if flt is not None else None, mep=mep,
            soap_action=soap_actions.get(op.get("name")),
        ))
    svc = root.find(f"{WSDL}service")
    return Service(
        name=name, target_namespace=tns, port_type=pt.get("name") if pt is not None else None,
        service_element=svc.get("name") if svc is not None else None,
        documentation=documentation, artefakt_version=artefakt.text.strip() if artefakt is not None else None,
        operations=ops, message_files=[],
    )


# ----------------------------------------------------------------------- Archive

@dataclass
class SchemaSet:
    services: dict[str, Service]
    messages: dict[str, Message]
    message_conflicts: list[dict]   # gleiche Nachricht, abweichender Inhalt in verschiedenen Archiven
    inventory: list[dict] = field(default_factory=list)   # jede gelesene Datei: verwendet oder warum nicht


def _kind(name: str) -> str:
    return Path(name).suffix.lstrip(".").lower() or "datei"


MSG_XSD = re.compile(r"[A-Z]{6}\.xsd")


@dataclass
class _Entry:
    source: str          # angegebener Pfad (Ordner oder ZIP)
    container: str       # Ordner bzw. (verschachteltes) Archiv, in dem die Datei liegt
    path: str            # Pfad innerhalb des Containers (posix)
    data: bytes


def _collect(paths: list[Path]) -> tuple[list[_Entry], list[dict]]:
    """Alle Dateien aus Ordnern (rekursiv) und ZIPs (auch verschachtelt) einsammeln."""
    import io
    entries, nested = [], []

    def from_zip(zf: zipfile.ZipFile, source: str, container: str):
        for n in zf.namelist():
            if n.endswith("/"):
                continue
            data = zf.read(n)
            if n.lower().endswith(".zip"):
                nested.append({"source": source, "archive": container, "file": n})
                from_zip(zipfile.ZipFile(io.BytesIO(data)), source, f"{container}/{Path(n).stem}")
            else:
                entries.append(_Entry(source, container, n, data))

    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(x for x in p.rglob("*") if x.is_file()):
                rel = f.relative_to(p).as_posix()
                if f.suffix.lower() == ".zip":
                    nested.append({"source": str(p), "archive": p.name, "file": rel})
                    with zipfile.ZipFile(f) as zf:
                        from_zip(zf, str(p), f"{p.name}/{Path(rel).with_suffix('').as_posix()}")
                else:
                    entries.append(_Entry(str(p), p.name, rel, f.read_bytes()))
        else:
            with zipfile.ZipFile(p) as zf:
                from_zip(zf, str(p), p.stem)
    return entries, nested


def _references(data: bytes) -> list[str]:
    """schemaLocation/location aus xs:include, xs:import, xs:redefine und wsdl:import."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    out = []
    for el in root.iter():
        if el.tag in (f"{XS}include", f"{XS}import", f"{XS}redefine") and el.get("schemaLocation"):
            out.append(el.get("schemaLocation"))
        elif el.tag == f"{WSDL}import" and el.get("location"):
            out.append(el.get("location"))
    return out


def load_service_archives(paths: list[Path]) -> SchemaSet:
    """Lädt WSDL-Services und Nachrichten-XSDs aus beliebigen Anordnungen:

    * ein ZIP je Service (WSDL + XSDs),
    * ein Sammel-ZIP mit Service-ZIPs (auch verschachtelt),
    * ein ZIP oder Ordner mit vielen WSDLs und XSDs nebeneinander bzw. in Unterordnern,
    * ein Ordner mit Service-ZIPs.

    Zuordnung Service -> Nachrichten: über die Verweise der WSDL (xs:import/xs:include/wsdl:import,
    transitiv, relativ zum Speicherort aufgelöst). Hat eine WSDL keine auflösbaren Verweise, gelten die
    Nachrichtencodes ihrer Operationen. Jede Datei landet mit Status im Inventar.
    """
    import posixpath
    services: dict[str, Service] = {}
    messages: dict[str, Message] = {}
    conflicts: list[dict] = []
    inventory: list[dict] = []

    def inv(e: _Entry | None, kind, status, service=None, message=None, note=None, **kw):
        row = {"source": e.source if e else kw.get("source"), "archive": e.container if e else kw.get("archive"),
               "file": e.path if e else kw.get("file"), "kind": kind, "status": status, "service": service,
               "message": message, "bytes": len(e.data) if e else 0,
               "sha1": hashlib.sha1(e.data).hexdigest()[:12] if e else None, "note": note}
        inventory.append(row)

    entries, nested = _collect(paths)
    for n in nested:
        inv(None, "zip", "entpackt", **n)
    for p in map(Path, paths):
        if p.is_dir() and not any(e.source == str(p) for e in entries) and not any(n["source"] == str(p) for n in nested):
            inv(None, "ordner", "leer", note="keine Dateien gefunden", source=str(p), archive=p.name, file="")

    by_key = {(e.container, e.path): e for e in entries}
    by_base: dict[str, list[_Entry]] = {}
    for e in entries:
        by_base.setdefault(posixpath.basename(e.path), []).append(e)

    def resolve(e: _Entry, loc: str) -> _Entry | None:
        if re.match(r"^[a-z]+://", loc):
            return None
        cand = by_key.get((e.container, posixpath.normpath(posixpath.join(posixpath.dirname(e.path), loc))))
        if cand:
            return cand
        base = posixpath.basename(loc)
        same = [x for x in by_base.get(base, []) if x.container == e.container]
        if len(same) == 1:
            return same[0]
        allc = by_base.get(base, [])
        return allc[0] if len(allc) == 1 else None

    # 1) Nachrichten-XSDs (alle Dateien der Form ABCDEF.xsd)
    msg_entries: dict[str, list[_Entry]] = {}
    for e in entries:
        if MSG_XSD.fullmatch(posixpath.basename(e.path)):
            msg_entries.setdefault(posixpath.basename(e.path)[:-4], []).append(e)
    msg_status: dict[int, tuple[str, str]] = {}
    for code, es in sorted(msg_entries.items()):
        for e in es:
            try:
                msg = parse_message_xsd(e.data, code)
            except Exception as ex:  # noqa: BLE001
                msg_status[id(e)] = ("fehler", f"nicht lesbar: {ex}")
                continue
            if code not in messages:
                messages[code] = msg
                msg_status[id(e)] = ("verwendet", f"{len(msg.fields) - 1} Felder")
            elif messages[code].sha1 == msg.sha1:
                msg_status[id(e)] = ("duplikat", "identisch mit bereits geladener Fassung")
            else:
                conflicts.append({"message": code, "file": f"{e.container}/{e.path}",
                                  "sha1": msg.sha1, "known_sha1": messages[code].sha1})
                msg_status[id(e)] = ("abweichend", "gleiche Nachricht mit anderem Inhalt schon geladen – erste Fassung gilt")

    # 2) WSDLs -> Services, Zuordnung über Verweise
    referenced: set[int] = set()
    msg_service: dict[int, list[str]] = {}
    wsdls = [e for e in entries if e.path.lower().endswith(".wsdl")]
    for w in wsdls:
        try:
            svc = parse_wsdl(w.data, Path(w.path).stem)
        except Exception as ex:  # noqa: BLE001
            inv(w, "wsdl", "fehler", note=f"nicht lesbar: {ex}")
            continue
        seen, stack, codes = {id(w)}, [w], []
        while stack:
            cur = stack.pop()
            for loc in _references(cur.data):
                tgt = resolve(cur, loc)
                if tgt is None or id(tgt) in seen:
                    continue
                seen.add(id(tgt))
                referenced.add(id(tgt))
                stack.append(tgt)
                base = posixpath.basename(tgt.path)
                if MSG_XSD.fullmatch(base):
                    codes.append(base[:-4])
                    msg_service.setdefault(id(tgt), []).append(svc.name)
        how = "über Verweise"
        if not codes:
            # keine auflösbaren Verweise: Nachrichtencodes der Operationen
            codes = [o.message_code for o in svc.operations if o.message_code in messages]
            how = "über Operationen (keine auflösbaren schemaLocation-Verweise)"
            for c in codes:
                for e in msg_entries.get(c, []):
                    msg_service.setdefault(id(e), []).append(svc.name)
                    referenced.add(id(e))
        svc.message_files = sorted(dict.fromkeys(codes))
        missing = sorted({o.message_code for o in svc.operations if o.message_code and o.message_code not in messages})
        note = f"{len(svc.operations)} Operationen, {len(svc.message_files)} Nachrichten {how}"
        if missing:
            note += f"; fehlende Nachrichten-XSD: {', '.join(missing)}"
        if svc.name in services:
            inv(w, "wsdl", "ersetzt", service=svc.name, note="Service-Name kam mehrfach vor – diese (spätere) Fassung gilt; " + note)
        else:
            inv(w, "wsdl", "verwendet", service=svc.name, note=note)
        services[svc.name] = svc

    # 3) übrige Dateien ins Inventar
    for e in entries:
        if e.path.lower().endswith(".wsdl"):
            continue
        base = posixpath.basename(e.path)
        svcs = ", ".join(sorted(set(msg_service.get(id(e), [])))) or None
        if MSG_XSD.fullmatch(base):
            st, note = msg_status.get(id(e), ("fehler", None))
            if st == "verwendet" and not svcs:
                note += " – von keiner WSDL referenziert"
            inv(e, "message_xsd", st, service=svcs, message=base[:-4], note=note)
        elif base.lower().endswith(".xsd"):
            inv(e, "xsd", "eingebunden" if id(e) in referenced else "nicht referenziert",
                note="Hilfsschema (include/import)" if id(e) in referenced else "von keiner WSDL/XSD referenziert")
        else:
            inv(e, _kind(base), "ignoriert")
    return SchemaSet(services, messages, conflicts, inventory)
