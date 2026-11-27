# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Domäne (Fachgebiet) eines Laufs: welches Verzeichnis die Eingaben, das Wissen und die Ausgaben enthält (Stufe G1).

Eine Domäne ist ein eigenes Verzeichnis mit eigenem Git-Repo (Entscheidung F-A1), standardmäßig neben dem Code unter
../kanonik-domains/<name>/:

  domain.yaml           Name, Titel, Sprache, Hinweis zur Datengrundlage
  configuration/        Regeln und Muster der Domäne (Codes, Bestandteile, Ontologie-Grundgerüst, Profile …);
                        was dort fehlt, kommt aus configuration/ des Kerns (Chat, Agent, Herkunft, Schutz)
  input/  knowledge/  knowledge-demo/  runs/  out/

Auswahl (erste Angabe gilt):  --domain <name|pfad>  ·  KANONIK_DOMAIN (bzw. NORMGRAPH_DOMAIN)  ·
standard_domaene in configuration/kanonik.yaml. Ohne Domäne bzw. wenn die Standarddomäne nicht vorhanden ist, gilt
der frühere Aufbau (alles unter der Projektwurzel). Einzelne Verzeichnisse lassen sich weiter mit KANONIK_INPUT,
KANONIK_KNOWLEDGE, KANONIK_KNOWLEDGE_DEMO, KANONIK_CONFIG, KANONIK_OUT, KANONIK_RUNS (frühere Namen NORMGRAPH_…
gelten weiter) umlenken; KANONIK_DOMAINS setzt den Ordner der Domänen.

Schutz vor Verwechslungen: `herkunft()` sagt, woher die Auswahl stammt (argument = --domain, auch in Unterprozessen;
geerbt = von einem aufrufenden Werkzeug; umgebung = KANONIK_DOMAIN aus der Konsole; standard = kanonik.yaml).
`kopfzeile()` gibt das für die Ausgabe der Werkzeuge an, `schutz(aktion)` bricht ab, wenn eine folgenreiche Aktion
(z. B. Ausgaben löschen) ihre Domäne nur aus einer liegen gebliebenen Umgebungsvariable hätte.

Das Modul liest die Umgebung bei jedem Aufruf neu und importiert nichts aus kanonik (darf vor paths geladen werden).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_HIER = Path(__file__).resolve().parents[1]          # Wurzel des offenen Kerns bzw. der Ordner der Installation


def _projektwurzel() -> Path | None:
    """Wurzel des Projekts, das den Namensraum kanonik mit einem eigenen __init__.py ergänzt (geschlossener Teil:
    <Wurzel>/common/__init__.py bzw. <Wurzel>/kanonik/__init__.py) – gleich, ob der Kern darin (core/) oder daneben
    (eigenes Repository, installiert) liegt. Der Kern allein ist ein reines Namespace-Paket ohne __init__.py.
    Editierbar installiert ist kanonik auch mit dem geschlossenen Teil ein Namespace-Paket: dann meldet dieser seine
    Wurzel über den Einstiegspunkt kanonik.projekt (ein Modul in <Wurzel>/<Ordner>/)."""
    f = getattr(sys.modules.get("kanonik"), "__file__", None)
    if f:
        return Path(f).resolve().parents[1]
    try:
        import importlib.util
        from importlib.metadata import entry_points
        for ep in entry_points(group="kanonik.projekt"):
            spec = importlib.util.find_spec(ep.value.split(":")[0])
            if spec and spec.origin:
                return Path(spec.origin).resolve().parents[1]
    except (ImportError, ValueError):
        pass
    return None


# Projektwurzel: KANONIK_ROOT, sonst die des geschlossenen Teils, sonst der Kern selbst
ROOT = Path(os.environ.get("KANONIK_ROOT") or os.environ.get("NORMGRAPH_ROOT") or _projektwurzel()
            or (_HIER.parent if _HIER.name == "core" and (_HIER.parent / "common").is_dir() else _HIER))
PRAEFIXE = ("KANONIK", "NORMGRAPH")                   # Umgebungsvariablen: aktueller Name, dann früherer
CORE_CONFIG = ROOT / "configuration"
TEILE = {"INPUT": "input", "KNOWLEDGE": "knowledge", "KNOWLEDGE_DEMO": "knowledge-demo", "CONFIG": "configuration",
         "OUT": "out", "RUNS": "runs"}


def env(name: str) -> str | None:
    """KANONIK_<name>, sonst NORMGRAPH_<name> (früherer Name)."""
    return next((os.environ[f"{p}_{name}"] for p in PRAEFIXE if os.environ.get(f"{p}_{name}")), None)


def setze(name: str, wert) -> None:
    """Umgebungsvariable unter beiden Namen setzen (gilt auch für Unterprozesse)."""
    for p in PRAEFIXE:
        os.environ[f"{p}_{name}"] = str(wert)


def aus_argv(argv=None) -> str | None:
    a = sys.argv if argv is None else argv
    for i, x in enumerate(a):
        if x == "--domain" and i + 1 < len(a):
            return a[i + 1]
        if x.startswith("--domain="):
            return x.split("=", 1)[1]
    return None


def _ziehe() -> str | None:
    """--domain aus sys.argv lesen und entfernen – jedes Skript versteht es so, ohne es selbst zu kennen."""
    a = sys.argv
    for i, x in enumerate(a[1:], 1):
        if x == "--domain" and i + 1 < len(a):
            n = a[i + 1]
            del a[i:i + 2]
            return n
        if x.startswith("--domain="):
            del a[i]
            return x.split("=", 1)[1]
    return None


def argument(ap) -> None:
    """--domain in der Hilfe zeigen (ausgewertet und aus sys.argv entfernt wird es schon beim Import von paths)."""
    ap.add_argument("--domain", help="Domäne (Name unter KANONIK_DOMAINS oder Pfad); Standard: KANONIK_DOMAIN "
                                     "bzw. configuration/kanonik.yaml")


def wurzel() -> Path:
    e = os.environ.get("KANONIK_DOMAINS") or os.environ.get("NORMGRAPH_DOMAINS")
    if e:
        return Path(e)
    neu, alt = ROOT.parent / "kanonik-domains", ROOT.parent / "normgraph-domains"
    return alt if not neu.is_dir() and alt.is_dir() else neu


def standard_name() -> str | None:
    f = next((x for x in (CORE_CONFIG / "kanonik.yaml", CORE_CONFIG / "normgraph.yaml") if x.exists()), None)
    if f:
        m = re.search(r"^standard_domaene:\s*['\"]?([\w.-]+)", f.read_text(encoding="utf-8"), re.M)
        if m:
            return m.group(1)
    return None


def name() -> tuple[str | None, bool]:
    """(Name bzw. Pfad, ausdrücklich angegeben?)"""
    n = _ziehe()
    if n:
        setze("DOMAIN", n)                       # Unterprozesse erben die Auswahl
        setze("DOMAIN_HERKUNFT", "argument")
        return n, True
    n = env("DOMAIN")
    if n:
        return n, True
    return standard_name(), False


def herkunft() -> str:
    """Woher die Auswahl stammt: argument | geerbt | umgebung | standard | keine."""
    n, _ = name()
    if not n:
        return "keine"
    if env("DOMAIN"):
        return env("DOMAIN_HERKUNFT") or "umgebung"
    return "standard"


HERKUNFT_TEXT = {"argument": "--domain", "geerbt": "vom aufrufenden Werkzeug",
                 "umgebung": "aus der Umgebungsvariable KANONIK_DOMAIN, nicht aus --domain",
                 "standard": "Standard aus configuration/kanonik.yaml"}


def kopfzeile() -> str:
    """„Domäne library (--domain)“ – für den Anfang der Ausgabe eines Werkzeugs."""
    n, h = name()[0], herkunft()
    if not n:
        return "Domäne: keine (früherer Aufbau unter der Projektwurzel)"
    d = verzeichnis()
    return f"Domäne {Path(n).name if d else n} ({HERKUNFT_TEXT.get(h, h)})" + ("" if d else " – Verzeichnis fehlt, früherer Aufbau")


def schutz(aktion: str) -> None:
    """Abbrechen, wenn eine folgenreiche Aktion ihre Domäne nur aus KANONIK_DOMAIN der Konsole hätte (liegen gebliebene
    Variable, z. B. nach einer Extraktion für eine andere Domäne). Ausdrücklich: --domain <name>."""
    if herkunft() == "umgebung":
        n = Path(name()[0]).name
        raise SystemExit(f"{aktion}: Domäne {n} käme nur aus der Umgebungsvariable KANONIK_DOMAIN. Zur Sicherheit "
                         f"bitte ausdrücklich angeben (--domain {n}) oder die Variable entfernen "
                         f"(PowerShell: Remove-Item Env:KANONIK_DOMAIN, cmd: set KANONIK_DOMAIN=).")


def verzeichnis() -> Path | None:
    n, ausdruecklich = name()
    if not n:
        return None
    p = Path(n) if ("/" in n or "\\" in n) else wurzel() / n
    if p.is_dir():
        return p.resolve()
    if ausdruecklich:
        raise SystemExit(f"Domäne '{n}' nicht gefunden: {p} (--domain, KANONIK_DOMAIN bzw. KANONIK_DOMAINS prüfen)")
    return None                                  # Standarddomäne noch nicht angelegt: früherer Aufbau


def basis() -> Path:
    return verzeichnis() or ROOT


def pfad(teil: str) -> Path:
    """Verzeichnis eines Teils (INPUT, KNOWLEDGE, KNOWLEDGE_DEMO, CONFIG, OUT, RUNS) – Umgebung vor Domäne."""
    return Path(env(teil) or basis() / TEILE[teil])


def ontologie_curator(i: dict | None = None) -> bool:
    """Ontologie-Curator und Reiter „Ontologie“ für diese Domäne (domain.yaml ontologie_curator, Vorgabe false)."""
    return bool(((info() if i is None else i) or {}).get("ontologie_curator", False))


def info() -> dict:
    """Inhalt von domain.yaml (leer ohne Domäne)."""
    d = verzeichnis()
    f = d / "domain.yaml" if d else None
    if not f or not f.exists():
        return {}
    import yaml
    return yaml.safe_load(f.read_text(encoding="utf-8")) or {}
