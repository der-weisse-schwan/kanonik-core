# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Verzeichnisse von Kanonik: Code unter ROOT, Daten in der Domäne (kanonik.domain, Stufe G1).

  input/                Eingabedokumente (Docling-JSON der VA, WSDL-ZIP …), beschrieben in input/inputs.json
  configuration/        projekt- und sprachspezifische Regeln und Muster (Nachrichtencodes, Bestandteile, Ontologie-
                        Grundgerüst, Profile der Dokumente, Arten …) – für ein anderes Projekt eigenes Verzeichnis
                        (KANONIK_CONFIG); der Code enthält nur neutrale Vorgaben
  knowledge/            kuratierte Inhalte und Entscheidungen (von Hand bzw. im Curator gepflegt, versioniert)
  knowledge-demo/       für die Demo erzeugtes Wissen (Beispiel-Formalisierungen); gilt nur, wo knowledge/ nichts hat
  out/<projekt>/        Erzeugtes, getrennt nach dem Projekt, das es erzeugt

  runs/                 Daten-Repo der LLM-Läufe (eigenes Git-Repo, siehe runstore.py)

Die Verzeichnisse liegen in der Domäne (../kanonik-domains/<name>/, siehe domain.py), ohne Domäne unter ROOT.
out/ ist vollständig erzeugbar (von den Werkzeugen geschrieben) und nicht versioniert.
Überschreibbar mit KANONIK_ROOT, KANONIK_DOMAIN, KANONIK_DOMAINS, KANONIK_INPUT, KANONIK_KNOWLEDGE,
KANONIK_KNOWLEDGE_DEMO, KANONIK_CONFIG, KANONIK_OUT und KANONIK_RUNS (frühere Namen NORMGRAPH_… gelten weiter).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from kanonik import domain as _domain  # noqa: E402

ROOT = _domain.ROOT                             # Code (Kern)
DOMAIN = _domain.verzeichnis()                  # Verzeichnis der Domäne bzw. None (früherer Aufbau unter ROOT)
BASE = DOMAIN or ROOT
CORE_CONFIG = _domain.CORE_CONFIG               # Konfiguration des Kerns (Ergänzung zu CONFIG)
INPUT = _domain.pfad("INPUT")
KNOWLEDGE = _domain.pfad("KNOWLEDGE")
KNOWLEDGE_DEMO = _domain.pfad("KNOWLEDGE_DEMO")
CONFIG = _domain.pfad("CONFIG")
OUT = _domain.pfad("OUT")
RUNS = _domain.pfad("RUNS")

OUT_VA = OUT / "va_pipeline"
OUT_KG = OUT / "kg"                    # Schnittstellen (Paket kg)
OUT_BPMN = OUT / "bpmn"
OUT_CURATOR = OUT / "curator"

# kuratierte Eingaben
EXPERT_KNOWLEDGE = KNOWLEDGE / "expert_knowledge.json"
RULE_FORMAL = KNOWLEDGE / "rule_formal"
FLOW_FORMAL = KNOWLEDGE / "flow_formal"
RULE_FORMAL_DIRS = [RULE_FORMAL, KNOWLEDGE_DEMO / "rule_formal"]   # knowledge/ vor knowledge-demo/ (gleiches Kapitel)
FLOW_FORMAL_DIRS = [FLOW_FORMAL, KNOWLEDGE_DEMO / "flow_formal"]
PROCESS_MODEL = KNOWLEDGE / "process_model.yaml"
CATALOG = KNOWLEDGE / "catalog.json"
CURATIONS = KNOWLEDGE / "curations.jsonl"
# übernommene LLM-Ergebnisse je Dokument: knowledge/accepted/<dokument>.json (Kapitel -> Lauf im Daten-Repo);
# ACCEPTED = Hauptdokument (gesetzt am Ende des Moduls), ACCEPTED_LEGACY = frühere Ablage (wird noch gelesen)
ACCEPTED_DIR = KNOWLEDGE / "accepted"
ACCEPTED_LEGACY = KNOWLEDGE / "accepted.json"

CURATION_CONFIG = next((f for f in (CONFIG / "curation_config.json", ROOT / "curator" / "curation_config.json") if f.exists()),
                       ROOT / "curator" / "curation_config.json")      # Domäne vor Kern


def formal_files(dirs, pattern: str = "*.json") -> dict[str, Path]:
    """Dateien je Name aus mehreren Verzeichnissen (knowledge/ vor knowledge-demo/): {"4.23.1.json": Pfad}."""
    out: dict[str, Path] = {}
    for d in ([dirs] if isinstance(dirs, (str, Path)) else list(dirs or [])):
        d = Path(d)
        if d.is_dir():
            for f in sorted(d.glob(pattern)):
                out.setdefault(f.name, f)
    return dict(sorted(out.items()))


def formal_file(dirs, name: str) -> Path | None:
    """Erste vorhandene Datei name (z. B. "4.23.1.json") in den Verzeichnissen."""
    for d in ([dirs] if isinstance(dirs, (str, Path)) else list(dirs or [])):
        f = Path(d) / name
        if f.exists():
            return f
    return None


def use(project: str) -> Path:
    """Skript-Ordner eines Teilprojekts importierbar machen (z. B. use('va_pipeline') für load_neo4j).
    Nur für die Integrationsschicht (bpmn, curator) gedacht."""
    d = ROOT / project
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
    return d


# --------------------------------------------------------------------------- Eingaben (input/inputs.json)
def inputs_manifest() -> dict:
    f = INPUT / "inputs.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"files": {}}


def input_file(role: str) -> Path | None:
    """Pfad einer Eingabe laut input/inputs.json (docling, wsdl, messages, codelists) oder None."""
    e = inputs_manifest().get("files", {}).get(role) or {}
    if not e.get("path"):
        return None
    p = Path(e["path"])
    return p if p.is_absolute() else INPUT / p


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_inputs() -> list[dict]:
    """Je Eingabe: role, path, status (ok | fehlt | abweichend | nicht_angegeben), required."""
    out = []
    for role, e in inputs_manifest().get("files", {}).items():
        p = input_file(role)
        if p is None:
            st = "nicht_angegeben"
        elif not p.exists():
            st = "fehlt"
        elif e.get("sha256") and sha256_file(p) != e["sha256"]:
            st = "abweichend"
        else:
            st = "ok"
        out.append({"role": role, "path": str(p) if p else None, "status": st, "required": bool(e.get("required"))})
    return out


def rel(p: Path) -> str:
    """Pfad relativ zur Domäne bzw. zur Projektwurzel (für Protokolle), sonst absolut."""
    q = Path(p).resolve()
    for b in dict.fromkeys((BASE.resolve(), ROOT.resolve())):
        try:
            return q.relative_to(b).as_posix()
        except ValueError:
            pass
    return str(q)


def ausgabe(p) -> str | None:
    """Pfad für erzeugte Dateien: relativ zur Domäne bzw. zum Kern, sonst relativ zur Domäne mit ../ (wie code.repo in
    input/inputs.json), sonst nur der Name – nie absolut, damit kein Benutzername aus dem Ordner der Installation in
    Ausgaben steht (Befund 30.12.2026). Umkehrung: aus_ausgabe()."""
    if p is None or p == "":
        return None
    q = Path(p).resolve()
    for b in dict.fromkeys((BASE.resolve(), ROOT.resolve())):
        try:
            return q.relative_to(b).as_posix() or "."
        except ValueError:
            pass
    try:
        r = Path(os.path.relpath(q, BASE.resolve())).as_posix()
        if not Path(r).is_absolute():
            return r
    except ValueError:                                         # anderes Laufwerk
        pass
    return q.name


def aus_ausgabe(p) -> Path | None:
    """Pfad aus einer erzeugten Datei (ausgabe()) wieder absolut: relativ zur Domäne; ältere Dateien mit absolutem Pfad
    bleiben gültig."""
    if not p:
        return None
    q = Path(p)
    return q if q.is_absolute() else (BASE / q).resolve()


def from_rel(p) -> Path:
    """Umkehrung von rel(): relativer Pfad aus Protokollen (z. B. report.json) – erst in der Domäne, dann im Kern."""
    q = Path(p)
    if q.is_absolute():
        return q
    return next((b / q for b in (BASE, ROOT) if (b / q).exists()), BASE / q)


def out_dir() -> Path:
    """out/ zum Zeitpunkt des Aufrufs (Umgebung neu gelesen; für Skripte, die KANONIK_OUT erst später umlenken)."""
    return _domain.pfad("OUT")


def primary_doc_id(manifest: dict | None = None) -> str:
    """Kennung des Hauptdokuments laut input/inputs.json (wie kanonik.documents.primary)."""
    m = manifest if manifest is not None else inputs_manifest()
    rows = m.get("documents") or []
    row = next((r for r in rows if r.get("primary")), rows[0] if rows else None)
    if row and row.get("id"):
        return row["id"]
    d = (m.get("files") or {}).get("docling") or {}
    return Path(d["path"]).stem if d.get("path") else "dokument"


def accepted_file(doc_id: str, primary: bool = False, knowledge: Path | None = None) -> Path:
    """Manifest der übernommenen Läufe eines Dokuments: <knowledge>/accepted/<id>.json; für das Hauptdokument gilt die
    frühere Ablage <knowledge>/accepted.json, solange nur sie vorhanden ist."""
    k = Path(knowledge) if knowledge else KNOWLEDGE
    f = k / "accepted" / f"{doc_id}.json"
    legacy = k / "accepted.json"
    return legacy if primary and not f.exists() and legacy.exists() else f


try:
    ACCEPTED = accepted_file(primary_doc_id(), primary=True)
except (OSError, ValueError):  # z. B. inputs.json unlesbar
    ACCEPTED = ACCEPTED_DIR / "hauptdokument.json"
