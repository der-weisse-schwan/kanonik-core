#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Lizenzen der Abhängigkeiten prüfen – mit dem ScanCode Toolkit, gegen eine Regeldatei.

Gleiche Datei in kanonik (tools/) und kanonik-core (tools/); Regeln je Repository (kanonik:
configuration/lizenz_regeln.yaml, kanonik-core: tools/lizenz_regeln.yaml). Änderungen in beiden nachziehen.

Ablauf:
  1. Alle installierten Pakete der Python-Umgebung (--python, Standard: dieser Interpreter) ermitteln, ohne die eigenen
     (Regeln: eigene).
  2. Je Paket die Metadaten (nur der Kopf von METADATA, ohne Beschreibung – sonst zählen Lizenznamen aus dem README)
     und die mitgelieferten Lizenzdateien (LICENSE*, COPYING*, NOTICE*, licenses/…) in einen Arbeitsordner kopieren.
  3. ScanCode darüber laufen lassen (Lizenzen und Paketdaten; wahlweise SBOM als CycloneDX).
  4. Je Paket die erkannten SPDX-Ausdrücke bewerten: erlaubt, prüfen, verboten, unbekannt – AND gilt das
     Strengste, OR das Mildeste; Ausnahmen je Paket mit Grund (und bestätigt ja/nein).

  python tools/lizenzen_pruefen.py --regeln configuration/lizenz_regeln.yaml --bericht lizenz-bericht
  python tools/lizenzen_pruefen.py --regeln … --scan scan.json          vorhandene ScanCode-Ausgabe bewerten
  python tools/lizenzen_pruefen.py --regeln … --sbom sbom.cdx.json --github --notice NOTICE
  python tools/lizenzen_pruefen.py --regeln … --drittanbieter dist/drittanbieter      Unterlagen für die Auslieferung

Mit --drittanbieter ORDNER entstehen die Unterlagen für Kunden: THIRD-PARTY-NOTICES.txt (lesbar: Paket, Version,
Lizenz, Copyright-Vermerke, Pflichten aus den Regeln), THIRD-PARTY-LICENSES/<paket>-<version>/ (die Original-
Lizenztexte aus den Paketen) und THIRD-PARTY-SBOM.json (CycloneDX).

ScanCode getrennt installieren (eigene Umgebung, damit seine Pakete nicht mitgeprüft werden):
  uv tool install scancode-toolkit-mini==33.0.0      bzw.  pipx install scancode-toolkit-mini==33.0.0

Ergebnis: <bericht>/lizenzen.md und lizenzen.json. Rückgabe 1 bei verbotenen oder unbekannten Lizenzen (ohne
Ausnahme), 2 bei Fehlern des Aufrufs; Pakete „zu prüfen“ und unbestätigte Ausnahmen sind Warnungen
(mit --streng ebenfalls 1). Kein Rechtsrat: die Regeldatei hält fest, was entschieden ist.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RANG = {"ok": 0, "pruefen": 1, "ausnahme": 1, "unbekannt": 2, "verboten": 3}
NEUTRAL = -1                                   # ignorierte Verweise („siehe LICENSE“) zählen weder für noch gegen
# Im Lizenzfeld der Metadaten steht oft der ganze Text bzw. nur „Copyright …“ – ScanCode meldet dann „unknown“.
# Liegen Lizenzdateien bei, entscheiden diese; ohne Lizenzdateien bleibt es „unbekannt“.
UNBESTIMMT_DEKLARIERT = {"licenseref-scancode-unknown"}
LIZENZDATEI = re.compile(r"^(licen[cs]e|copying|notice|copyright|unlicense)", re.I)


def norm(name: str) -> str:
    """Paketname nach PEP 503 (klein, -_. gleich)."""
    return re.sub(r"[-_.]+", "-", str(name or "")).lower()


# --------------------------------------------------------------------------- Regeln
def regeln_laden(datei: Path) -> dict:
    import yaml
    r = yaml.safe_load(Path(datei).read_text(encoding="utf-8")) or {}
    for k in ("erlaubt", "pruefen", "verboten", "ignorieren", "eigene"):
        r[k] = [str(x) for x in r.get(k) or []]
    r["ausnahmen"] = {norm(k): (v or {}) for k, v in (r.get("ausnahmen") or {}).items()}
    for k, v in r["ausnahmen"].items():
        if not str(v.get("grund") or "").strip():
            raise ValueError(f"Ausnahme {k}: Grund fehlt")
    return r


def _passt(lizenz: str, muster: list[str]) -> bool:
    x = lizenz.lower()
    return any(fnmatch.fnmatchcase(x, m.lower()) for m in muster)


def einstufen(lizenz: str, regeln: dict, erlaubt_extra=()) -> int:
    """Eine Lizenz (auch „X WITH Y“) einstufen: Rang bzw. NEUTRAL. Reihenfolge: ignorieren, erlaubt, prüfen, verboten –
    die genauere Regel („GPL-3.0-or-later WITH GCC-exception-3.1“ erlaubt) vor der allgemeinen („GPL-*“ verboten)."""
    if _passt(lizenz, regeln["ignorieren"]):
        return NEUTRAL
    if _passt(lizenz, [*regeln["erlaubt"], *erlaubt_extra]):
        return RANG["ok"]
    if _passt(lizenz, regeln["pruefen"]):
        return RANG["pruefen"]
    if _passt(lizenz, regeln["verboten"]):
        return RANG["verboten"]
    if " with " in lizenz.lower():                           # Ausnahme unbekannt: wie die Lizenz selbst
        return einstufen(lizenz.split(" ")[0], regeln, erlaubt_extra)
    return RANG["unbekannt"]


# --------------------------------------------------------------------------- SPDX-Ausdrücke
def _tokens(ausdruck: str) -> list[str]:
    return re.findall(r"\(|\)|[^\s()]+", ausdruck or "")


def zerlegen(ausdruck: str):
    """SPDX-Ausdruck -> Baum: ("AND"|"OR", [kinder]) bzw. Blatt (str, „X WITH Y“ zusammen)."""
    t, i = _tokens(ausdruck), 0

    def oder():
        nonlocal i
        k = [und()]
        while i < len(t) and t[i].upper() == "OR":
            i += 1
            k.append(und())
        return k[0] if len(k) == 1 else ("OR", k)

    def und():
        nonlocal i
        k = [glied()]
        while i < len(t) and t[i].upper() == "AND":
            i += 1
            k.append(glied())
        return k[0] if len(k) == 1 else ("AND", k)

    def glied():
        nonlocal i
        if i >= len(t):
            raise ValueError(f"unvollständiger Ausdruck: {ausdruck!r}")
        if t[i] == "(":
            i += 1
            e = oder()
            if i >= len(t) or t[i] != ")":
                raise ValueError(f"Klammer fehlt: {ausdruck!r}")
            i += 1
            return e
        x = t[i]
        i += 1
        if i + 1 < len(t) and t[i].upper() == "WITH":
            x = f"{x} WITH {t[i + 1]}"
            i += 2
        return x

    if not t:
        return None
    baum = oder()
    if i != len(t):
        raise ValueError(f"unerwartet {t[i]!r} in {ausdruck!r}")
    return baum


def blaetter(baum) -> list[str]:
    if baum is None:
        return []
    if isinstance(baum, str):
        return [baum]
    return [x for k in baum[1] for x in blaetter(k)]


def bewerten(baum, regeln: dict, erlaubt_extra=(), neutral=()) -> int:
    """AND: das Strengste, OR: das Mildeste (Wahl der Lizenz); ignorierte Teile zählen nicht."""
    if baum is None:
        return NEUTRAL
    if isinstance(baum, str):
        return NEUTRAL if baum.lower() in neutral else einstufen(baum, regeln, erlaubt_extra)
    r = [x for x in (bewerten(k, regeln, erlaubt_extra, neutral) for k in baum[1]) if x != NEUTRAL]
    if not r:
        return NEUTRAL
    return max(r) if baum[0] == "AND" else min(r)


def ursachen(baum, regeln: dict, erlaubt_extra=(), neutral=()) -> list[str]:
    """Die Lizenzen, die das Urteil bestimmen (> erlaubt): bei OR nur der mildeste Zweig."""
    if baum is None:
        return []
    if isinstance(baum, str):
        return [baum] if bewerten(baum, regeln, erlaubt_extra, neutral) > 0 else []
    if baum[0] == "AND":
        return [x for k in baum[1] for x in ursachen(k, regeln, erlaubt_extra, neutral)]
    r = [(bewerten(k, regeln, erlaubt_extra, neutral), k) for k in baum[1]]
    r = [x for x in r if x[0] != NEUTRAL]
    return ursachen(min(r, key=lambda x: x[0])[1], regeln, erlaubt_extra, neutral) if r else []


# --------------------------------------------------------------------------- Pakete der Umgebung
_LISTE = ("import importlib.metadata as m, json\n"
          "print(json.dumps([[d.metadata['Name'], d.version, str(getattr(d, '_path', '') or '')]"
          " for d in m.distributions()]))")


def verteilungen(python: str) -> list[dict]:
    out = subprocess.run([python, "-c", _LISTE], capture_output=True, text=True, check=True).stdout
    seen, res = set(), []
    for name, version, pfad in json.loads(out):
        if name and norm(name) not in seen and pfad:
            seen.add(norm(name))
            res.append({"name": name, "version": version, "pfad": Path(pfad)})
    return sorted(res, key=lambda d: norm(d["name"]))


def metadaten_kopf(text: str) -> str:
    """Kopf der Metadaten ohne Beschreibung (Description-Feld bzw. Text nach der ersten Leerzeile)."""
    zeilen, aus = [], False
    for z in text.splitlines():
        if not z.strip():
            break
        if z[:1] in (" ", "\t"):
            if not aus:
                zeilen.append(z)
            continue
        aus = z.lower().startswith("description:")
        if not aus:
            zeilen.append(z)
    return "\n".join(zeilen) + "\n"


def vorbereiten(dists: list[dict], ziel: Path) -> dict[str, dict]:
    """Je Paket einen Ordner <Name>-<Version>.dist-info mit Metadaten-Kopf und Lizenzdateien; Rückgabe Ordner -> Paket."""
    ordner = {}
    for d in dists:
        src = d["pfad"]
        name = f"{norm(d['name'])}-{d['version']}.dist-info"
        o = ziel / name
        o.mkdir(parents=True, exist_ok=True)
        meta = next((src / n for n in ("METADATA", "PKG-INFO") if (src / n).is_file()), None)
        if meta:
            kopf = metadaten_kopf(meta.read_text(encoding="utf-8", errors="replace"))
            (o / "METADATA").write_text(kopf, encoding="utf-8")
            # PEP 639 (Metadata 2.4): License-Expression liest ScanCode 33 nicht aus den Metadaten – als SPDX-Kennzeichnung
            # in eine eigene Datei, dann zählt sie wie eine Lizenzdatei (Treffer „1-spdx-id“)
            ausdr = [z.split(":", 1)[1].strip() for z in kopf.splitlines() if z.lower().startswith("license-expression:")]
            if ausdr and ausdr[0]:
                (o / "LICENSE-EXPRESSION.spdx").write_text(f"SPDX-License-Identifier: {ausdr[0]}\n", encoding="utf-8")
        if src.is_dir():
            for f in src.rglob("*"):
                rel = f.relative_to(src)
                if f.is_file() and (rel.parts[0] in ("licenses", "license_files") or LIZENZDATEI.match(f.name)) \
                        and f.stat().st_size < 2_000_000:
                    (o / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, o / rel)
        ordner[name] = d
    return ordner


def scannen(ordner: Path, ausgabe: Path, scancode: list[str], prozesse: int, sbom: Path | None) -> None:
    cmd = [*scancode, "-l", "-p", "-c", "-n", str(prozesse), "-q", "--strip-root", "--json", str(ausgabe)]
    if sbom:
        cmd += ["--cyclonedx", str(sbom)]
    cmd.append(str(ordner))
    for versuch in (1, 2):                              # beim ersten Lauf baut ScanCode seine Indizes (selten Abbruch)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and ausgabe.exists():
            return
    raise RuntimeError(f"ScanCode fehlgeschlagen ({r.returncode}): {(r.stderr or r.stdout)[-1500:]}")


# --------------------------------------------------------------------------- Auswertung
# Kurze Treffer (wenige Wörter, z. B. „GPL-compatible“ in der Lizenzgeschichte von Python) sind Erwähnungen, keine
# Lizenzerteilung: sie stehen im Bericht, zählen aber nicht für das Urteil. Ausnahme: SPDX-Kennzeichnung und ganzer Text.
MIN_TREFFER = 8
GENAU = {"1-spdx-id", "1-hash"}


def datei_ausdruck(f: dict, min_treffer: int = MIN_TREFFER) -> tuple[str | None, list[str]]:
    """Ausdruck einer Lizenzdatei aus den Treffern von ScanCode ohne kurze Erwähnungen; dazu die Erwähnungen."""
    treffer = [m for d in f.get("license_detections") or [] for m in d.get("matches") or []]
    if not treffer:
        return f.get("detected_license_expression_spdx"), []
    zaehlt, erw = [], []
    for m in treffer:
        a = m.get("license_expression_spdx") or m.get("spdx_license_expression")
        if not a:
            continue
        lang = (m.get("matched_length") or 0) >= min_treffer or m.get("matcher") in GENAU
        (zaehlt if lang else erw).append(a)
    zaehlt = list(dict.fromkeys(zaehlt))
    return (" AND ".join(f"({a})" if " " in a else a for a in zaehlt) or None), sorted(set(erw))

def auswerten(scan: dict, regeln: dict, pakete: dict[str, dict] | None = None) -> list[dict]:
    """Je Paket (Ordner der obersten Ebene im Scan): deklarierte und in Lizenzdateien erkannte Ausdrücke, Urteil."""
    je: dict[str, dict] = {}

    def p(ordner: str) -> dict:
        if ordner not in je:
            d = (pakete or {}).get(ordner) or {}
            m = re.match(r"(.+)-([^-]+)\.dist-info$", ordner)
            je[ordner] = {"ordner": ordner, "paket": d.get("name") or (m.group(1) if m else ordner),
                          "version": d.get("version") or (m.group(2) if m else ""), "deklariert": [], "dateien": {},
                          "erwaehnungen": set(), "copyright": []}
        return je[ordner]

    for pk in scan.get("packages") or []:
        dp = (pk.get("datafile_paths") or [""])[0]
        x = p(dp.split("/")[0])
        if pk.get("name"):
            x["paket"], x["version"] = pk["name"], pk.get("version") or x["version"]
        for k in ("declared_license_expression_spdx", "other_license_expression_spdx"):
            if pk.get(k):
                x["deklariert"].append(pk[k])
    for f in scan.get("files") or []:
        teile = f.get("path", "").split("/")
        if f.get("type") != "file" or len(teile) < 2:
            continue
        x = p(teile[0])
        if teile[-1] in ("METADATA", "PKG-INFO"):
            continue                                       # Kopf: über packages (deklariert)
        for c in f.get("copyrights") or []:
            t = " ".join(str(c.get("copyright") or "").split())
            if t and t not in x["copyright"]:
                x["copyright"].append(t)
        a, erw = datei_ausdruck(f, regeln.get("min_treffer", MIN_TREFFER))
        if a:
            x["dateien"]["/".join(teile[1:])] = a
        for e in erw:
            x["erwaehnungen"].add(e)
    eigene = {norm(e) for e in regeln["eigene"]}
    erg = []
    for x in je.values():
        if norm(x["paket"]) in eigene:
            continue
        ausnahme = ausnahme_zu(x["paket"], regeln)
        extra = (ausnahme or {}).get("lizenzen") or []
        ausdruecke = [*x["deklariert"], *x["dateien"].values()]
        fehler = None
        try:
            baeume = [(zerlegen(a), i < len(x["deklariert"])) for i, a in enumerate(ausdruecke)]
        except ValueError as e:
            baeume, fehler = [], str(e)
        neutral = UNBESTIMMT_DEKLARIERT if x["dateien"] else set()

        def stufe(ext=()):
            r = [bewerten(b, regeln, ext, neutral if dekl else ()) for b, dekl in baeume]
            return RANG["unbekannt"] if fehler else max([s for s in r if s != NEUTRAL], default=RANG["unbekannt"])

        def name(rang):
            return next(k for k, v in RANG.items() if v == rang and k != "ausnahme")

        roh = stufe()
        lizenzen = sorted({b for t, d in baeume for b in blaetter(t)
                           if einstufen(b, regeln) != NEUTRAL and not (d and b.lower() in neutral)})
        urteil = name(roh)
        if ausnahme and roh > 0:
            rest = stufe(extra) if extra else 0             # mit lizenzen: nur diese gelten als erlaubt
            urteil = "ausnahme" if rest == 0 else name(rest)
        kritisch = sorted({u for t, d in baeume for u in ursachen(t, regeln, extra, neutral if d else ())})
        erg.append({"paket": x["paket"], "version": x["version"], "urteil": urteil, "ordner": x["ordner"],
                    "copyright": x["copyright"][:20], "pflichten": (ausnahme or {}).get("pflichten"),
                    "bestaetigt": bool((ausnahme or {}).get("bestaetigt")) if urteil == "ausnahme" else None,
                    "grund": (ausnahme or {}).get("grund") if urteil == "ausnahme" else None,
                    "lizenzen": lizenzen, "kritisch": kritisch, "deklariert": x["deklariert"], "dateien": x["dateien"],
                    "erwaehnungen": sorted(x["erwaehnungen"] - set(lizenzen)),
                    "fehler": fehler or (None if ausdruecke else "keine Lizenzangabe gefunden")})
    return sorted(erg, key=lambda r: (-RANG[r["urteil"]] - (0.5 if r["urteil"] == "ausnahme" and not r["bestaetigt"] else 0),
                                      norm(r["paket"])))


def ausnahme_zu(paket: str, regeln: dict) -> dict | None:
    """Ausnahme zum Paket: genauer Name vor Muster (z. B. „nvidia-*“)."""
    n = norm(paket)
    if n in regeln["ausnahmen"]:
        return regeln["ausnahmen"][n]
    return next((v for k, v in regeln["ausnahmen"].items() if any(c in k for c in "*?[") and fnmatch.fnmatchcase(n, k)), None)


# --------------------------------------------------------------------------- Unterlagen für die Auslieferung
NICHT_LIZENZ = {"METADATA", "PKG-INFO", "LICENSE-EXPRESSION.spdx"}


def _ausdruck(r: dict) -> str:
    """Lizenz für die Hinweise: die deklarierte (ohne bloße Verweise), sonst die gefundenen Lizenzen."""
    d = [x for x in r["deklariert"] if x and "unknown" not in x.lower()]
    return d[0] if d else " AND ".join(r["lizenzen"]) or "keine Angabe gefunden"


def drittanbieter(erg: list[dict], ziel: Path, titel: str, pakete_ordner: Path | None, sbom: Path | None,
                  scancode_version: str | None) -> dict:
    """THIRD-PARTY-NOTICES.txt, THIRD-PARTY-LICENSES/ und THIRD-PARTY-SBOM.json nach ziel; Rückgabe: Zahlen."""
    import datetime as dt
    ziel.mkdir(parents=True, exist_ok=True)
    lic = ziel / "THIRD-PARTY-LICENSES"
    if lic.exists():
        shutil.rmtree(lic)
    lic.mkdir()
    texte = 0
    zeilen = [f"THIRD-PARTY-NOTICES – {titel}", "",
              f"Stand {dt.date.today().isoformat()}. {titel} nutzt die folgenden Pakete Dritter. Ihre Original-Lizenztexte",
              "stehen in THIRD-PARTY-LICENSES/<Paket>-<Version>/, die maschinenlesbare Übersicht in THIRD-PARTY-SBOM.json",
              f"(CycloneDX). Erzeugt mit tools/lizenzen_pruefen.py und dem ScanCode Toolkit {scancode_version or ''}".rstrip() + ".", ""]
    for r in sorted(erg, key=lambda r: norm(r["paket"])):
        name = f"{norm(r['paket'])}-{r['version']}"
        quelle = pakete_ordner / r["ordner"] if pakete_ordner and r.get("ordner") else None
        kopiert = []
        if quelle and quelle.is_dir():
            for f in sorted(quelle.rglob("*")):
                if f.is_file() and f.name not in NICHT_LIZENZ:
                    z = lic / name / f.relative_to(quelle)
                    z.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, z)
                    kopiert.append(str(f.relative_to(quelle)))
        if not kopiert:                                     # ohne Lizenzdatei: wenigstens die Angabe festhalten
            (lic / name).mkdir(parents=True, exist_ok=True)
            (lic / name / "LICENSE-AUS-METADATEN.txt").write_text(f"{r['paket']} {r['version']}: {_ausdruck(r)}\n"
                                                                  "(Das Paket bringt keine eigene Lizenzdatei mit.)\n", encoding="utf-8")
        texte += len(kopiert)
        zeilen += ["-" * 100, f"{r['paket']} {r['version']}", f"  Lizenz: {_ausdruck(r)}"]
        if len(r["lizenzen"]) > 1:
            zeilen.append(f"  enthält Teile unter: {', '.join(r['lizenzen'])}")
        for c in r.get("copyright") or []:
            zeilen.append(f"  {c}")
        zeilen.append(f"  Lizenztexte: THIRD-PARTY-LICENSES/{name}/" + (f" ({', '.join(kopiert[:6])}{' …' if len(kopiert) > 6 else ''})" if kopiert else ""))
        if r.get("pflichten"):
            zeilen.append(f"  Hinweis: {r['pflichten']}")
        zeilen.append("")
    (ziel / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(zeilen), encoding="utf-8")
    if sbom and sbom.exists() and sbom.resolve() != (ziel / "THIRD-PARTY-SBOM.json").resolve():
        shutil.copyfile(sbom, ziel / "THIRD-PARTY-SBOM.json")
    return {"pakete": len(erg), "lizenztexte": texte, "sbom": (ziel / "THIRD-PARTY-SBOM.json").exists()}


def notice_fehlt(erg: list[dict], notice: Path) -> list[str]:
    """Pakete, die in der NOTICE-Datei nicht genannt sind (Lizenzbericht von Hand nachziehen)."""
    t = norm(notice.read_text(encoding="utf-8"))
    return [r["paket"] for r in erg if not re.search(rf"(?<![a-z0-9-]){re.escape(norm(r['paket']))}(?![a-z0-9])", t)]


def warnung(r: dict) -> bool:
    return r["urteil"] == "pruefen" or (r["urteil"] == "ausnahme" and not r["bestaetigt"])


def fehler(r: dict) -> bool:
    return r["urteil"] in ("verboten", "unbekannt")


TEXT = {"ok": "erlaubt", "pruefen": "zu prüfen", "ausnahme": "Ausnahme", "unbekannt": "unbekannt", "verboten": "verboten"}


def bericht_md(erg: list[dict], titel: str, scancode_version: str | None, notice: list[str] | None) -> str:
    z = {k: sum(1 for r in erg if r["urteil"] == k) for k in TEXT}
    zeilen = [f"## Lizenzen der Abhängigkeiten – {titel}", "",
              f"{len(erg)} Pakete: {z['ok']} erlaubt, {z['ausnahme']} Ausnahmen, {z['pruefen']} zu prüfen, "
              f"{z['unbekannt']} unbekannt, {z['verboten']} verboten" + (f" · ScanCode {scancode_version}" if scancode_version else ""), ""]
    auff = [r for r in erg if r["urteil"] != "ok"]
    if auff:
        zeilen += ["| Paket | Version | Urteil | Lizenzen | Hinweis |", "|---|---|---|---|---|"]
        for r in auff:
            u = TEXT[r["urteil"]] + (" (bestätigt)" if r["bestaetigt"] else " (unbestätigt)" if r["urteil"] == "ausnahme" else "")
            hinweis = r["grund"] or r["fehler"] or ("kritisch: " + ", ".join(r["kritisch"]) if r["kritisch"] else "")
            zeilen.append(f"| {r['paket']} | {r['version']} | {u} | {' · '.join(r['lizenzen']) or '–'} | {hinweis} |")
        zeilen.append("")
    if notice:
        zeilen += [f"Nicht in NOTICE genannt: {', '.join(notice)}", ""]
    zeilen += ["<details><summary>Alle Pakete</summary>", "", "| Paket | Version | Urteil | Lizenzen |", "|---|---|---|---|"]
    zeilen += [f"| {r['paket']} | {r['version']} | {TEXT[r['urteil']]} | {' · '.join(r['lizenzen']) or '–'} |"
               for r in sorted(erg, key=lambda r: norm(r["paket"]))]
    zeilen += ["", "</details>", ""]
    return "\n".join(zeilen)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regeln", type=Path, required=True)
    ap.add_argument("--python", default=sys.executable, help="Interpreter der zu prüfenden Umgebung")
    ap.add_argument("--scan", type=Path, help="vorhandene ScanCode-Ausgabe (JSON) bewerten statt zu scannen")
    ap.add_argument("--scancode", default="scancode", help="Aufruf von ScanCode (Standard: scancode im PATH)")
    ap.add_argument("--prozesse", type=int, default=max(1, (os.cpu_count() or 2)))
    ap.add_argument("--sbom", type=Path, help="SBOM als CycloneDX-JSON schreiben")
    ap.add_argument("--notice", type=Path, help="NOTICE-Datei: Pakete melden, die darin nicht genannt sind")
    ap.add_argument("--bericht", type=Path, default=Path("lizenz-bericht"))
    ap.add_argument("--titel", default=Path.cwd().name)
    ap.add_argument("--github", action="store_true", help="Anmerkungen (::error/::warning) und Job-Zusammenfassung")
    ap.add_argument("--streng", action="store_true", help="auch „zu prüfen“ und unbestätigte Ausnahmen lassen scheitern")
    ap.add_argument("--drittanbieter", type=Path, help="Unterlagen für Kunden: THIRD-PARTY-NOTICES.txt, -LICENSES/, -SBOM.json")
    ap.add_argument("--pakete", type=Path, help="mit --scan: vorbereiteter Ordner der Pakete (für THIRD-PARTY-LICENSES)")
    a = ap.parse_args(argv)
    if a.drittanbieter and not a.sbom:
        a.sbom = a.drittanbieter / "THIRD-PARTY-SBOM.json"
    tmp = None
    try:
        regeln = regeln_laden(a.regeln)
        a.bericht.mkdir(parents=True, exist_ok=True)
        pakete, ordner = None, a.pakete
        if a.scan:
            scan = json.loads(a.scan.read_text(encoding="utf-8"))
        else:
            eigene = {norm(e) for e in regeln["eigene"]}
            dists = [d for d in verteilungen(a.python) if norm(d["name"]) not in eigene]
            tmp = Path(tempfile.mkdtemp(prefix="lizenzen-"))      # bleibt bis zum Ende (Lizenztexte für --drittanbieter)
            ordner = tmp / "pakete"
            pakete = vorbereiten(dists, ordner)
            ausgabe = a.bericht / "scancode.json"
            if a.sbom:
                a.sbom.parent.mkdir(parents=True, exist_ok=True)
            scannen(ordner, ausgabe, a.scancode.split(), a.prozesse, a.sbom)
            scan = json.loads(ausgabe.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as e:
        print(f"Fehler: {e}", file=sys.stderr)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        return 2
    erg = auswerten(scan, regeln, pakete)
    version = next((h.get("tool_version") for h in scan.get("headers") or [] if h.get("tool_version")), None)
    fehlt = notice_fehlt(erg, a.notice) if a.notice and a.notice.exists() else None
    md = bericht_md(erg, a.titel, version, fehlt)
    (a.bericht / "lizenzen.md").write_text(md, encoding="utf-8")
    (a.bericht / "lizenzen.json").write_text(json.dumps({"scancode": version, "pakete": erg, "nicht_in_notice": fehlt},
                                                        ensure_ascii=False, indent=1), encoding="utf-8")
    if a.drittanbieter:
        z = drittanbieter(erg, a.drittanbieter, a.titel, ordner, a.sbom, version)
        print(f"Unterlagen für die Auslieferung: {z['pakete']} Pakete, {z['lizenztexte']} Lizenztexte, "
              f"SBOM {'ja' if z['sbom'] else 'nein'} -> {a.drittanbieter}")
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    f, w = [r for r in erg if fehler(r)], [r for r in erg if warnung(r)]
    for r in erg if a.github else []:
        if fehler(r) or warnung(r):
            art = "error" if fehler(r) or a.streng else "warning"
            print(f"::{art} title=Lizenz {r['paket']}::{r['paket']} {r['version']}: {TEXT[r['urteil']]} – "
                  f"{r['grund'] or ', '.join(r['kritisch']) or r['fehler'] or ''}")
    if a.github and fehlt:
        print(f"::warning title=NOTICE::nicht in {a.notice.name} genannt: {', '.join(fehlt)}")
    if a.github and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as s:
            s.write(md)
    print(f"{len(erg)} Pakete geprüft: {len(f)} verboten bzw. unbekannt, {len(w)} Warnungen -> {a.bericht / 'lizenzen.md'}")
    for r in f + w:
        print(f"  {TEXT[r['urteil']]:<10} {r['paket']} {r['version']}: {r['grund'] or ', '.join(r['kritisch']) or r['fehler']}")
    return 1 if f or (a.streng and w) else 0


if __name__ == "__main__":
    sys.exit(main())
