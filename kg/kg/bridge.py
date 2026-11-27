# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Brücke Prozesswissen (va_pipeline) ↔ Schnittstelle (kg).

Schlägt Verknüpfungen zwischen extrahierten Aktivitäten/Ereignissen des Hauptdokuments
und WSDL-Nachrichten vor:

    (:Activity|:Event)-[:REALIZED_BY {score, text_sim, concept_sim, section_rank, status:'candidate'}]->(:Message)

Signale (alle aus vorhandenen Ergebnissen, kein Sprachmodell):
  text_sim     Ähnlichkeit Bezeichnung der Aktivität/des Ereignisses ↔ Nachrichtentitel/-kurzname
               (normalisiert mit kg.text.key; braucht die Nachrichtenstrukturen mit Titeln)
  concept_sim  gemeinsame Begriffe: Begriffe der Aktivität (inputs/outputs/message) ↔ Begriffe der
               Datenelemente der Nachricht (Begriffsschicht matching/means.csv, sonst Term -MATCHES-> VA-Begriff,
               status auto), IDF-gewichtet
  section      die Nachricht ist dem Kapitel des Prozesses per DESCRIBED_IN zugeordnet (Rang 1–3)

Alle Vorschläge haben status = 'candidate' und müssen fachlich bestätigt werden (curator: Bestätigen/Ablehnen).
Bestätigte und abgelehnte Zuordnungen bleiben beim erneuten Laden erhalten; curator/replay_links.py spielt
sie zusätzlich aus dem Kurationsprotokoll ein (z. B. nach dem Neuaufbau der Datenbank).

Aufruf:
  kanonik-kg bridge --kg-out out/ --va ../va_pipeline/out [--extraction-dir …] [--role Teilnehmer]
Ergebnis: <kg-out>/bridge/realized_by.csv und bridge.cypher
"""
from __future__ import annotations

import csv
import json
import math
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from rapidfuzz import fuzz

from .text import key

W_TEXT, W_CONCEPT, W_SECTION = 0.5, 0.3, 0.2
SECTION_BONUS = {1: 1.0, 2: 0.6, 3: 0.3}


def _slug(s: str) -> str:   # identisch zu va_pipeline/load_neo4j.slug (gleiche Konzept-IDs)
    s = unicodedata.normalize("NFKD", s.replace("ß", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:80]


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _jl(v: str | None) -> list:
    if not v:
        return []
    try:
        x = json.loads(v)
        return x if isinstance(x, list) else [x]
    except json.JSONDecodeError:
        return [v]


def load_message_side(kg_out: Path):
    """Nachrichten mit Titel, Begriffen und Kapitelzuordnung aus der kg-Ausgabe."""
    msgs = {r["message"]: {"title": r.get("title") or "", "short": r.get("short") or ""}
            for r in _read_csv(kg_out / "schema" / "messages.csv")}
    ops = defaultdict(list)
    for r in _read_csv(kg_out / "schema" / "operations.csv"):
        if r.get("message"):
            ops[r["message"]].append(r["operation"])
    de_msgs = {r["de_id"]: set(_jl(r.get("messages"))) for r in _read_csv(kg_out / "schema" / "data_elements.csv")}
    term_sources = {r["id"]: _jl(r.get("sources")) for r in _read_csv(kg_out / "matching" / "terms.csv")}
    links = _read_csv(kg_out / "matching" / "links.csv")
    term_concepts = defaultdict(set)
    for l in links:
        if l["rel"] == "MATCHES" and l["target_type"] == "Concept" and l["status"] == "auto":
            term_concepts[l["source_id"]].add(l["target_id"])
    msg_concepts = defaultdict(set)
    means = _read_csv(kg_out / "matching" / "means.csv")
    if means:          # Begriffsschicht (--va-graph shared): auch Schnittstellenbegriffe, die IDs wie va_pipeline tragen
        for x in means:
            if x.get("status") == "rejected" or (x.get("rel") or "MEANS") != "MEANS":
                continue                                    # Namensbestandteil/Kontext ist keine Bedeutung
            if x["src_type"] == "DataElement":
                for m in de_msgs.get(str(x["src"]), ()):
                    msg_concepts[m].add(x["concept"])
            elif x["src_type"] == "Message":
                msg_concepts[x["src"]].add(x["concept"])
        term_concepts = {}
    for tid, concepts in term_concepts.items():
        for s in term_sources.get(tid, []):
            if s.get("type") == "DataElement":
                for m in de_msgs.get(str(s.get("id")), ()):
                    msg_concepts[m] |= concepts
            elif s.get("type") == "Message":
                msg_concepts[s["id"]] |= concepts
    sec_rank = defaultdict(dict)   # message -> section_id -> bester Rang
    for r in _read_csv(kg_out / "matching" / "message_sections.csv"):
        try:
            rank = int(float(r.get("count") or 99))
        except ValueError:
            rank = 99
        cur = sec_rank[r["source_id"]].get(r["target_id"], 99)
        sec_rank[r["source_id"]][r["target_id"]] = min(cur, rank)
    return msgs, ops, msg_concepts, sec_rank


def load_process_side(va_out: Path, extraction_dir: Path | None, doc_id: str | None = None,
                      expert_knowledge: Path | None = None):
    g = json.loads((va_out / "glossary.json").read_text(encoding="utf-8"))
    rep = json.loads((va_out / "report.json").read_text(encoding="utf-8")) if (va_out / "report.json").exists() else {}
    doc = doc_id or rep.get("doc_id") or "doc"
    idx = {}
    for c in g.get("concepts", []):
        for lab in [c["prefLabel"], *c.get("altLabels", []), *c.get("abbreviations", [])]:
            idx.setdefault(lab.lower(), c["id"])

    if expert_knowledge and Path(expert_knowledge).exists():   # gleiche IDs wie load_neo4j/merge_expert
        for e in json.loads(Path(expert_knowledge).read_text(encoding="utf-8")).get("concepts", []):
            labels = [e["label"], *e.get("abbreviations", []), *e.get("altLabels", [])]
            target = next((idx[x.lower()] for x in labels if x.lower() in idx), f"{doc}:concept:{_slug(e['label'])}")
            for x in labels:
                idx.setdefault(x.lower(), target)

    def cid(label: str) -> str:
        return idx.get(label.lower()) or f"{doc}:concept:{_slug(label)}"

    items = []
    exdir = extraction_dir or va_out / "extraction"
    for f in sorted(exdir.glob("*.json")):
        if f.name.endswith(".error.json"):
            continue                        # Fehlerprotokoll von extract.py
        ex = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(ex, dict) or "section_number" not in ex:
            continue
        num = ex["section_number"]
        pid = f"{doc}:process:{num}"
        sec_id = f"{doc}:sec:{num}"
        # Abkürzungen der Begriffe dieses Kapitels zur Textnormalisierung
        for t in ex.get("terms", []):
            if t.get("abbreviation"):
                idx.setdefault(t["abbreviation"].lower(), cid(t["label"]))
        for a in ex.get("activities", []):
            items.append({"id": f"{pid}:{a['id']}", "type": "Activity", "label": a["label"], "section": sec_id,
                          "sends_to": a.get("sends_to", []), "performer": a.get("performer"),
                          "concepts": {cid(t) for t in a.get("inputs", []) + a.get("outputs", [])}})
        for e in ex.get("events", []):
            items.append({"id": f"{pid}:{e['id']}", "type": "Event", "label": e["label"], "section": sec_id,
                          "kind": e.get("kind"), "concepts": {cid(e["message"])} if e.get("message") else set()})
    return items


def propose(kg_out: Path, va_out: Path, extraction_dir: Path | None = None, role: str = "Teilnehmer",
            threshold: float = 0.35, top_k: int = 3, expert_knowledge: Path | None = None) -> list[dict]:
    msgs, ops, msg_concepts, sec_rank = load_message_side(kg_out)
    items = load_process_side(va_out, extraction_dir, expert_knowledge=expert_knowledge)
    # IDF der Begriffe über alle Nachrichten (Nachrichtenkennung o. ä. in allen Nachrichten => ~0)
    n_msg = max(1, len(msgs) or len(msg_concepts))
    df = defaultdict(int)
    for cs in msg_concepts.values():
        for c in cs:
            df[c] += 1
    idf = {c: math.log((n_msg + 1) / (d + 0.5)) for c, d in df.items()}

    def relevant(it):
        # Nachrichten des teilnehmerseitigen Service: was das System dem Teilnehmer mitteilt
        if it["type"] == "Activity":
            return role in it.get("sends_to", []) or it.get("performer") == role
        return it.get("kind") in ("message", "start", "end", "timer")

    out = []
    for it in filter(relevant, items):
        k_item = key(it["label"])
        cands = []
        for m, info in msgs.items() if msgs else ((m, {"title": "", "short": ""}) for m in msg_concepts):
            title = " ".join(x for x in (info["title"], info["short"]) if x)
            text_sim = fuzz.token_set_ratio(k_item, key(title)) / 100 if title else 0.0
            shared = it["concepts"] & msg_concepts.get(m, set())
            denom = sum(idf.get(c, 0) for c in it["concepts"] if c in idf) or 0.0
            concept_sim = (sum(idf.get(c, 0) for c in shared) / denom) if denom else 0.0
            rank = sec_rank.get(m, {}).get(it["section"])
            section = SECTION_BONUS.get(rank, 0.0)
            w_text = W_TEXT if title else 0.0           # ohne Titel: Gewichte neu verteilen
            wsum = w_text + W_CONCEPT + W_SECTION
            score = (w_text * text_sim + W_CONCEPT * concept_sim + W_SECTION * section) / wsum
            if score >= threshold:
                cands.append({"src": it["id"], "src_type": it["type"], "src_label": it["label"], "message": m,
                              "message_title": info["title"], "operations": ops.get(m, []),
                              "score": round(score, 3), "text_sim": round(text_sim, 3),
                              "concept_sim": round(concept_sim, 3), "shared_concepts": sorted(shared),
                              "section_rank": rank, "status": "candidate", "method": "bridge-v1"})
        cands.sort(key=lambda x: -x["score"])
        out += cands[:top_k]
    return out


def _lit(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_lit(x) for x in v) + "]"
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def write(links: list[dict], folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    cols = ["src", "src_type", "src_label", "message", "message_title", "operations", "score", "text_sim",
            "concept_sim", "shared_concepts", "section_rank", "status", "method"]
    with open(folder / "realized_by.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for l in links:
            w.writerow({k: json.dumps(l[k], ensure_ascii=False) if isinstance(l[k], list) else l[k] for k in cols})
    rows = [{k: l[k] for k in ("src", "message", "score", "text_sim", "concept_sim", "section_rank", "status", "method",
                                 "shared_concepts")} for l in links]
    body = ", ".join("{" + ", ".join(f"`{k}`: {_lit(v)}" for k, v in r.items()) + "}" for r in rows)
    cy = ["// Erzeugt von kg bridge – nach va_pipeline/load_neo4j.py und kg (--va-graph shared) ausführen",
          "MATCH ()-[x:REALIZED_BY {method: 'bridge-v1'}]->() WHERE x.status = 'candidate' DELETE x;",
          f"UNWIND [{body}] AS r\nMATCH (a:Knowledge {{id: r.src}}) MATCH (m:Message {{id: r.message}})\n"
          "MERGE (a)-[x:REALIZED_BY]->(m)\nSET x.score = r.score, x.text_sim = r.text_sim, x.concept_sim = r.concept_sim, "
          "x.section_rank = r.section_rank, x.method = r.method, x.shared_concepts = r.shared_concepts, "
          "x.status = CASE WHEN x.status IN ['confirmed', 'rejected'] THEN x.status ELSE r.status END;" if rows else "// keine Vorschläge"]
    (folder / "bridge.cypher").write_text("\n".join(cy) + "\n", encoding="utf-8")
