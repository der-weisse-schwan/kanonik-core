#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""BPMN ↔ Code prüfen – ohne Fachkonzept (offener Kern).

Liest das vorhandene BPMN (out/code/bpmn_quelle.json, bpmn_code/quelle.py) und den Java-Code (out/code/java.json,
quellcode/java_leser.py) und meldet, wo Modell und Code nicht zusammenpassen. Kein Sprachmodell, kein Fachkonzept nötig;
gleiche Eingaben, gleiches Ergebnis.

Regeln (Feld ``regel`` je Befund):
  start_ohne_modell      der Code startet eine Prozess-ID, die kein Modell trägt
  job_ohne_worker        ein Task im Modell nennt einen Job-Typ, den kein Worker im Code bearbeitet
  worker_ohne_job        ein Worker im Code bearbeitet einen Job-Typ, den kein Modell nennt
  nachricht_ohne_sender  das Modell wartet auf eine Nachricht, die kein Dienst verschickt
  platzhalter            Schritt ohne Fachlogik (noop, Anmerkung „does nothing“ …) bzw. Verzweigung mit fester Bedingung
  variable_abweichend    Prozessvariable gelesen, aber unter diesem Namen nie geschrieben (Schreibfehler)
  benennung_abweichend   der Task heißt anders als die Nachricht, die sein Worker sendet
  feste_daten            REST-Endpunkt ohne genutzte Eingaben verschickt eine Nachricht mit festen Werten
  entscheidung_ohne_dmn  ein Business Rule Task ruft eine Entscheidung auf, die keine DMN-Datei im Repository enthält
  dmn_ohne_aufruf        eine Entscheidung im DMN ruft weder ein Modell noch der Code auf (bzw. eine andere Entscheidung)

Worker: Spring-Annotation @JobWorker/@ZeebeWorker (ohne type: der Methodenname; enabled = false zählt nicht), Java-Client
(.jobType("x")), Camunda 7 (Delegate, External Task) und Worker anderer Sprachen (Go, C#, Node, Python: nur der Job-Typ).
Job-Typen des Modells: Tasks und Listener (Execution/Task Listener); Connectoren (Element-Vorlage bzw. Typ laut Annahme
abgleich.connector_muster, z. B. io.camunda:http-json:1) laufen in der Connector-Laufzeit und brauchen keinen Worker.

Schwellen und Wortlisten: kanonik.annahmen (je Domäne configuration/annahmen.yaml; python -m kanonik.annahmen). Der
Abgleich mit einem Fachkonzept (Kanonik, nicht Teil des offenen Kerns) baut auf dieser Klasse auf.

  kanonik-pruefen --repo ../mein-projekt [--sprache de] [--streng] [--github]   # ein Befehl: liest Code und Modelle selbst
                                                                        # -> befunde.md, befunde.json, befunde.sarif
  python bpmn_code/pruefen.py [--domain <Domäne>]                       # out/code -> out/pruefung/befunde.json, .md
  python bpmn_code/pruefen.py --bpmn-quelle q.json --java java.json --out ordner
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # core/: kanonik auch ohne Installation
from kanonik import paths  # noqa: E402

STOP = {"send", "sende", "event", "command", "msg", "the", "of", "to", "for", "a", "an", "and", "existing", "id", "ids",
        "wait", "ask", "do", "is", "be", "with", "from", "on", "in", "by", "or", "requested", "process"}

ALLGEMEIN = {"request", "command", "event", "message", "msg", "anfrage", "by", "post", "get", "put"}


def annahme(key: str):
    """Annahme des Abgleichs (kanonik.annahmen; je Domäne in configuration/annahmen.yaml steuerbar)."""
    from kanonik import annahmen as AN
    return AN.wert(key)


def _laden(f: Path, std=None):
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else std


def gleich(a: str, b: str, n: int | None = None) -> bool:
    """Wortteile gleich bis auf Plural und Endung: seats ~ seat, alternative ~ alternate (gemeinsamer Anfang ab n
    Zeichen, Vorgabe Annahme abgleich.wortanfang_begriff = 7; für Nachrichten 5: verify ~ verified). reservation ≠ reserve
    bei 7 (Begriff ≠ Tätigkeit)."""
    n = n or annahme("abgleich.wortanfang_begriff")
    a, b = (a[:-1] if len(a) > 3 and a.endswith("s") else a), (b[:-1] if len(b) > 3 and b.endswith("s") else b)
    return a == b or (min(len(a), len(b)) >= n and a[:n] == b[:n])


def verb_gleich(v: str, u: str) -> bool:
    """Verb und Wortform: verify ~ verifies/verified/verifying, reserve ~ reserved (nicht reservation)."""
    formen = {v, v + "s", v + "d", v + "ed", v + "ing"}
    if v.endswith("e"):
        formen |= {v[:-1] + "ing"}
    if v.endswith("y"):
        formen |= {v[:-1] + "ied", v[:-1] + "ies"}
    return u in formen


def tokens(s: str) -> list[str]:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s or "")
    stop = STOP | set(annahme("abgleich.stoppwoerter_zusatz") or [])
    return [w for w in re.findall(r"[a-zäöüß0-9]+", s.lower()) if w not in stop]


def stamm(name: str) -> str:
    """Nachrichtenname ohne Präfix/Endung: Msg_CreditCardUpdated, CreditCardUpdatedEvent -> creditcardupdated."""
    ids = re.findall(r"[A-Za-z_]\w*", name or "")
    n = re.sub(r"^(msg_|message_)", "", ids[-1] if ids else "", flags=re.I)
    n = re.sub(r"(event|command|message)$", "", n, flags=re.I)
    return re.sub(r"\W", "", n).lower()


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class ModellCode:
    """Vorhandenes BPMN und Code einer Domäne mit den Regeln, die ohne Fachkonzept auskommen. Befunde in self.luecken
    (gleiche Form wie die Lücken des Abgleichs: regel, art, sicht, titel, beschreibung, belege, anforderungen)."""

    REGELN = ("starts_ohne_modell", "jobs_und_worker", "warten_ohne_sender", "platzhalter", "variablen", "benennung", "rest",
              "entscheidungen", "unlesbar")
    FOLGE_UNLESBAR = ("worker_ohne_job", "start_ohne_modell", "dmn_ohne_aufruf", "entscheidung_ohne_dmn", "nachricht_ohne_sender")

    def __init__(self, out: Path, knowledge: Path | None = None, quelle: dict | None = None, code: dict | None = None):
        self.out, self.knowledge = out, knowledge
        self.quelle = quelle if quelle is not None else _laden(out / "code" / "bpmn_quelle.json", {"modelle": []})
        self.code = code if code is not None else _laden(out / "code" / "java.json", {"dienste": {}})
        self.services: dict = {}                       # Nachrichtentabelle des Fachkonzepts (nur im Abgleich)
        self.glossar: dict = {}                        # Begriffe des Fachkonzepts (nur im Abgleich)
        self.req: dict = {}
        self.idx: dict = {"processes": []}             # aus dem Fachkonzept abgeleitete Prozesse (nur im Abgleich)
        self.luecken: list[dict] = []
        self.quell_zu_baustein: dict = {}

    # ------------------------------------------------------------------ Anknüpfungen für den Abgleich mit dem Fachkonzept
    def anforderungen(self, *begriffe, kapitel: tuple = ()) -> list[str]:
        """Ohne Fachkonzept keine Anforderungen; der Abgleich ordnet hier Anforderungen und Regeln zu."""
        return []

    def kapitel_zu(self, name_en: str) -> str | None:
        return None

    def kapitel_von(self, p: dict, eid: str) -> str | None:
        return None

    # ------------------------------------------------------------------ Grundlagen und Regeln
    def luecke(self, regel, art, sicht, titel, beschreibung, belege=(), anforderungen=(), schluessel=None, titel_en=None,
               beschreibung_en=None):
        """Lücke anlegen bzw. ergänzen; titel_en, beschreibung_en: englische Fassung für die Oberfläche."""
        key = schluessel or f"{regel}:{titel}"
        for x in self.luecken:
            if x["_schluessel"] == key:
                if x["sicht"] != sicht:
                    x["sicht"] = "beide"
                x["belege"] = list(dict.fromkeys(x["belege"] + list(belege)))
                x["anforderungen"] = list(dict.fromkeys(x["anforderungen"] + list(anforderungen)))
                x["regeln"] = list(dict.fromkeys(x["regeln"] + [regel]))
                return x
        x = {"_schluessel": key, "regel": regel, "regeln": [regel], "art": art, "sicht": sicht, "titel": titel,
             "beschreibung": beschreibung, "belege": list(belege), "anforderungen": list(anforderungen)}
        if titel_en:
            x["titel_en"] = titel_en
        if beschreibung_en:
            x["beschreibung_en"] = beschreibung_en
        self.luecken.append(x)
        return x

    def klassen(self, dienst: str | None = None):
        for d, x in (self.code.get("dienste") or {}).items():
            if dienst and d != dienst:
                continue
            for k in x["klassen"]:
                yield d, k

    def worker(self, abgeschaltet: bool = False) -> dict:
        """Job-Typ -> [(Dienst, Klasse, Methode)]: Spring-Worker (ohne type der Methodenname), Java-Client, Camunda 7
        (Bean-Name, Klasse, Topic) und Worker anderer Sprachen. abgeschaltet: nur die mit enabled = false."""
        out = {}
        for d, k in self.klassen():
            for m in k["methoden"]:
                feld = "worker_aus" if abgeschaltet else "worker"
                if "worker" not in m and "worker_aus" not in m:      # java.json älterer Stände: nur die Annotation
                    for a in m["annotationen"]:
                        aus = str(a["args"].get("enabled", "")).strip('"').lower() == "false"
                        if a["name"] in ("ZeebeWorker", "JobWorker") and aus == abgeschaltet:
                            out.setdefault(a["args"].get("type") or a["args"].get("value") or m["name"], []).append((d, k, m))
                for w in m.get(feld) or []:
                    out.setdefault(w, []).append((d, k, m))
        if not abgeschaltet:
            for d, x in (self.code.get("dienste") or {}).items():
                for f in x.get("fremde_worker") or []:
                    k = {"name": Path(f["datei"]).stem, "datei": f["datei"], "methoden": []}
                    m = {"name": f"Job-Worker ({f['sprache']}, Zeile {f['zeile']})", "annotationen": [], "parameter": [],
                         "fremdsprache": f["sprache"]}
                    out.setdefault(f["typ"], []).append((d, k, m))
        return out

    def connector(self, e: dict) -> bool:
        """Job läuft in der Connector-Laufzeit (Element-Vorlage bzw. Typ laut Annahme abgleich.connector_muster)."""
        muster = annahme("abgleich.connector_muster")
        return bool(e.get("vorlage")) or bool(muster and re.search(muster, str(e.get("job") or "")))

    def quell_elemente(self):
        for mdl in self.quelle.get("modelle", []):
            for p in mdl.get("prozesse", []):
                for e in p["elemente"]:
                    yield mdl, p, e

    def gesendet_im_code(self) -> dict:
        """Nachrichtenstamm -> Belege: new Message("X") im Code, dazu Worker mit Header eventName im BPMN."""
        out = {}
        for d, k in self.klassen():
            for m in k["methoden"]:
                for x in m.get("sendet", []):
                    out.setdefault(stamm(x), []).append(f"{k['datei']}: {k['name']}.{m['name']} sendet {x}")
                for x in m.get("korreliert", []):                # Nachricht an einen Prozess (publishMessage)
                    out.setdefault(stamm(x), []).append(f"{k['datei']}: {k['name']}.{m['name']} korreliert {x}")
        w = self.worker()
        for mdl, p, e in self.quell_elemente():
            ev = (e.get("headers") or {}).get("eventName")
            if ev and e.get("job") in w:
                out.setdefault(stamm(ev), []).append(f"{mdl['datei']}: {e['name'] or e['id']} (Job {e['job']}, eventName {ev})")
        return out

    def empfangen_im_code(self) -> dict:
        out = {}
        for d, k in self.klassen():
            for m in k["methoden"]:
                for x in m.get("empfaengt", []):
                    out.setdefault(stamm(x), []).append(f"{k['datei']}: {k['name']}.{m['name']} empfängt {x}")
        for mdl, p, e in self.quell_elemente():
            if e.get("message") and e["kind"] in ("startEvent", "intermediateCatchEvent", "receiveTask", "boundaryEvent"):
                out.setdefault(stamm(e["message"]), []).append(f"{mdl['datei']}: {e['name'] or e['id']} wartet auf {e['message']}")
        return out

    def starts_ohne_modell(self):
        """Der Code startet einen Prozess, den es in keinem Modell des Repositorys gibt (z. B. abweichende Prozess-ID)."""
        ids = {p["id"] for mdl in self.quelle.get("modelle", []) for p in mdl.get("prozesse", [])}
        if not ids:
            return
        for d, k in self.klassen():
            for m in k["methoden"]:
                for x in m.get("startet", []):
                    if x not in ids and not x.startswith(("=", "$")) and re.fullmatch(r"[\w.-]+", x):
                        self.luecke("start_ohne_modell", "abweichend", "beide", f"Prozess {x} wird gestartet, ist aber nicht modelliert",
                                    f"{k['name']}.{m['name']} startet {x}; die Modelle im Repository heißen {', '.join(sorted(ids))}.",
                                    [f"{k['datei']}: {k['name']}.{m['name']}"], [], schluessel=f"start:{x}",
                                    titel_en=f"Process {x} is started but not modelled",
                                    beschreibung_en=f"{k['name']}.{m['name']} starts {x}; the models in the repository are called {', '.join(sorted(ids))}.")


    def jobs_und_worker(self):
        """Job-Typen im Modell ohne Worker im Code und Worker im Code ohne Job-Typ in einem Modell."""
        w, aus = self.worker(), self.worker(abgeschaltet=True)
        if not w and not aus and not any(e.get("job") for _, _, e in self.quell_elemente()):
            return
        jobs = {}
        for mdl, p, e in self.quell_elemente():
            if e.get("job") and not str(e["job"]).startswith("=") and not self.connector(e):
                jobs.setdefault(e["job"], []).append((mdl, e))
            for t in e.get("listener") or []:                # Execution/Task Listener: eigener Job-Typ
                if not str(t).startswith("=") and not self.connector({"job": t}):
                    jobs.setdefault(t, []).append((mdl, {**e, "job": t}))
        for mdl in self.quelle.get("modelle", []):
            for p in mdl.get("prozesse", []):
                for t in p.get("listener") or []:
                    if not str(t).startswith("=") and not self.connector({"job": t}):
                        jobs.setdefault(t, []).append((mdl, {"id": p["id"], "name": p.get("name") or p["id"], "job": t}))
        platzhalter = set(annahme("abgleich.platzhalter_jobs") or [])
        if w or aus:                                   # ohne Worker im Code (z. B. andere Sprache) nichts melden
            for job, orte in sorted(jobs.items()):
                if job in w or job in platzhalter:
                    continue
                mdl, e = orte[0]
                ab = aus.get(job) or []
                zus = (f" Ein Worker dafür ist abgeschaltet (enabled = false): {ab[0][1]['name']}.{ab[0][2]['name']}." if ab else "")
                zus_en = (f" A worker for it is disabled (enabled = false): {ab[0][1]['name']}.{ab[0][2]['name']}." if ab else "")
                self.luecke("job_ohne_worker", "fehlt", "code", f"Job {job} hat keinen Worker",
                            f"„{e['name'] or e['id']}“ ({mdl['datei']}) erwartet einen Worker für den Job-Typ {job}; im Code "
                            f"bearbeitet ihn keiner – der Prozess bleibt an dieser Stelle stehen." + zus,
                            [f"{mdl['datei']}: {e['id']}" for mdl, e in orte[:3]] + [f"{k['datei']}: {k['name']}.{m_['name']}" for _, k, m_ in ab[:1]],
                            [], schluessel=f"job:{job}",
                            titel_en=f"Job {job} has no worker",
                            beschreibung_en=f"'{e['name'] or e['id']}' ({mdl['datei']}) expects a worker for the job type {job}; no code "
                            f"handles it – the process stops at this point." + zus_en)
        beans = {e["bean"] for _, _, e in self.quell_elemente() if e.get("bean")}       # Camunda 7: ${bean.methode()}
        genutzt = {id(m_) for job, st in w.items() if job in jobs or job in beans for _, _, m_ in st}
        gemeldet: set = set()
        if jobs:                                       # ohne Modell im Repository keine verwaisten Worker
            for job, stellen in sorted(w.items()):
                if job in jobs or job in beans or any(id(m_) in genutzt for _, _, m_ in stellen):   # Alias derselben Klasse
                    continue
                if any(id(m_) in gemeldet for _, _, m_ in stellen):        # je Klasse nur ein Befund, nicht je Alias
                    continue
                if all(m_.get("listener") for _, _, m_ in stellen):        # Listener: oft per Plugin/Code registriert
                    continue
                gemeldet.update(id(m_) for _, _, m_ in stellen)
                d, k, m_ = stellen[0]
                self.luecke("worker_ohne_job", "abweichend", "bpmn", f"Worker für {job} ohne Modell",
                            f"{k['name']}.{m_['name']} bearbeitet den Job-Typ {job}, den kein Modell im Repository nennt "
                            f"(Schreibfehler im Modell oder im Code, oder ein Modell fehlt).",
                            [f"{k['datei']}: {k['name']}.{m_['name']}" for d, k, m_ in stellen[:3]], [], schluessel=f"worker:{job}",
                            titel_en=f"Worker for {job} without model",
                            beschreibung_en=f"{k['name']}.{m_['name']} handles the job type {job}, which no model in the repository mentions "
                            f"(typo in the model or in the code, or a model is missing).")

    def warten_ohne_sender(self, gesendet: dict | None = None):
        """Das Modell wartet auf eine Nachricht, die kein Dienst verschickt."""
        gesendet = self.gesendet_im_code() if gesendet is None else gesendet
        if not any(True for _ in self.klassen()):          # ohne Code (z. B. Vorlagen) kommen Nachrichten von außen
            return
        for mdl, p, e in self.quell_elemente():
            if e.get("vorlage"):                             # Inbound-Connector (Webhook, Kafka …): Nachricht von außen
                continue
            if e.get("message") and e["kind"] in ("intermediateCatchEvent", "receiveTask", "boundaryEvent") and stamm(e["message"]) not in gesendet:
                titel = next((n["titel"] for n in self.services.get("nachrichten", []) if stamm(n["name"]) == stamm(e["message"])), "")
                self.luecke("nachricht_ohne_sender", "unvollstaendig", "code", f"Niemand sendet {e['message']}",
                            f"„{e['name']}“ ({mdl['datei']}) wartet auf {e['message']}, aber kein Dienst verschickt sie.",
                            [f"{mdl['datei']}: {e['id']}"], self.anforderungen(e["message"], titel, stamm(e["message"])),
                            schluessel=f"msg:{stamm(e['message'])}",
                            titel_en=f"Nobody sends {e['message']}",
                            beschreibung_en=f"'{e['name']}' ({mdl['datei']}) waits for {e['message']}, but no service sends it.")

    def platzhalter(self):
        """Schritte ohne Fachlogik (Job-Typ laut Annahme, Worker ohne Wirkung, Anmerkung) und feste Bedingungen."""
        w = self.worker()
        jobs, muster = set(annahme("abgleich.platzhalter_jobs") or []), annahme("abgleich.platzhalter_muster")
        for mdl, p, e in self.quell_elemente():
            noop = e.get("job") in jobs or any(not (m.get("ruft") or m.get("sendet") or m.get("setzt") or m.get("fremdsprache"))
                                               for d, k, m in w.get(e.get("job"), []))
            anm = [a["text"] for a in p.get("anmerkungen", []) if a["element"] == e["id"]]
            if noop or (muster and any(re.search(muster, a, re.I) for a in anm)):
                kap = self.kapitel_von(p, e["id"]) or self.kapitel_zu(e["name"])
                self.luecke("platzhalter", "unvollstaendig", "code", f"„{e['name']}“ ist nur ein Platzhalter",
                            f"Im Modell {mdl['datei']} führt der Schritt „{e['name']}“ keine Fachlogik aus"
                            + (f" (Job-Typ {e['job']})" if e.get("job") else "") + (f"; Anmerkung: {'; '.join(anm)}" if anm else "") + ".",
                            [f"{mdl['datei']}: {e['id']}"], self.anforderungen(kapitel=(kap,)) if kap else [],
                            titel_en=f"'{e['name']}' is only a placeholder",
                            beschreibung_en=f"In the model {mdl['datei']} the step '{e['name']}' performs no business logic"
                            + (f" (job type {e['job']})" if e.get("job") else "") + (f"; annotation: {'; '.join(anm)}" if anm else "") + ".")
        for mdl in self.quelle.get("modelle", []):
            for p in mdl.get("prozesse", []):
                el = {e["id"]: e for e in p["elemente"]}
                for f in p["fluesse"]:
                    if f.get("bedingung") and re.fullmatch(r"=?\s*(true|false)", f["bedingung"].strip()):
                        g = el.get(f["von"], {})
                        nach = [el.get(x["an"], {}).get("name", "") for x in p["fluesse"] if x["von"] == f["von"]]
                        vor = [el.get(x["von"], {}).get("name", "") for x in p["fluesse"] if x["an"] == f["von"]]
                        kap = self.kapitel_von(p, f["von"]) or next((k for k in (self.kapitel_zu(n) for n in vor + nach + [g.get("name", "")]) if k), None)
                        self.luecke("platzhalter", "unvollstaendig", "bpmn", f"Feste Bedingung an „{g.get('name') or f['von']}“",
                                    f"Die Verzweigung in {mdl['datei']} entscheidet immer gleich ({f['bedingung'].strip()}).",
                                    [f"{mdl['datei']}: {f['id']}"], self.anforderungen(kapitel=(kap,)) if kap else [],
                                    schluessel=f"fest:{mdl['datei']}:{f['von']}",
                                    titel_en=f"Fixed condition at '{g.get('name') or f['von']}'",
                                    beschreibung_en=f"The gateway in {mdl['datei']} always decides the same way ({f['bedingung'].strip()}).")

    def variablen(self):
        """Prozessvariablen, die gelesen, aber unter diesem Namen nie geschrieben werden (Schreibfehler)."""
        geschrieben, gelesen = set(), {}
        for d, k in self.klassen():
            for m in k["methoden"]:
                geschrieben |= set(m.get("schreibt_variablen", []))
                for x in m.get("liest_variablen", []):
                    gelesen.setdefault(x, []).append(f"{k['datei']}: {k['name']}.{m['name']}")
                for p_ in m.get("parameter", []):
                    if any(a["name"] in ("ZeebeVariable", "Variable") for a in p_["annotationen"]):
                        gelesen.setdefault(p_["name"], []).append(f"{k['datei']}: {k['name']}.{m['name']}({p_['name']})")
            geschrieben |= {f["name"] for f in k["felder"]} if k["name"].endswith("Context") else set()
        for mdl, p, e in self.quell_elemente():
            geschrieben |= set((e.get("outputs") or {}))
            if e.get("entscheidung"):                        # Business Rule Task: Eingangszuordnung und Ergebnis
                geschrieben |= set((e.get("inputs") or {})) | ({e["entscheidung"]["ergebnis"]} if e["entscheidung"].get("ergebnis") else set())
        dmn = self.dmn()
        ausgaben = {a["name"] for x in dmn.values() for a in x["ausgaben"] if a.get("name")} | set(dmn)
        for did, x in dmn.items():                           # Eingaben der Entscheidungen lesen Prozessvariablen
            for i in x["eingaben"]:
                for v in i.get("variablen") or []:
                    if v not in ausgaben:
                        gelesen.setdefault(v, []).append(f"{x['_datei']}: Entscheidung {did} (Eingabe {i.get('name') or v})")
        for v, wo in gelesen.items():
            if v in geschrieben:
                continue
            nah = [x for x in geschrieben if x != v and levenshtein(v.lower(), x.lower()) <= 2 and len(v) >= 6]   # auch nur Groß/klein
            if nah:
                de = next((g for g, en_ in self.glossar.items() if en_ and set(tokens(en_)) == set(tokens(nah[0]))), None)
                self.luecke("variable_abweichend", "abweichend", "code", f"Variable {v} statt {nah[0]}",
                            f"{wo[0]} liest {v}; geschrieben wird {nah[0]} – der Wert kommt nicht an.", wo,
                            self.anforderungen(*(x for x in (de,) if x)),
                            titel_en=f"Variable {v} instead of {nah[0]}",
                            beschreibung_en=f"{wo[0]} reads {v}; {nah[0]} is written – the value does not arrive.")

    def dmn(self) -> dict:
        """Entscheidungen der DMN-Dateien im Repository: id -> Entscheidung (mit _datei)."""
        out = {}
        for mdl in self.quelle.get("modelle", []):
            for x in mdl.get("entscheidungen") or []:
                out[x["id"]] = {**x, "_datei": mdl["datei"]}
        return out

    def unlesbar(self):
        """Modelldateien, die kein gültiges XML sind (lassen sich auch nicht deployen)."""
        for mdl in self.quelle.get("modelle", []):
            if mdl.get("unlesbar"):
                self.luecke("modell_unlesbar", "abweichend", "bpmn", f"Modell {mdl['datei']} ist kein gültiges XML",
                            f"Die Datei {mdl['datei']} lässt sich nicht lesen ({mdl['unlesbar']}); die Engine kann sie so "
                            f"nicht deployen, und ihre Prozesse fehlen in allen anderen Prüfungen. Befunde zu Fehlendem (Worker ohne Modell, Start ohne "
                            f"Modell, Entscheidungen) bleiben deshalb aus, bis die Datei repariert ist.",
                            [mdl["datei"]], [], schluessel=f"unlesbar:{mdl['datei']}",
                            titel_en=f"Model {mdl['datei']} is not valid XML",
                            beschreibung_en=f"The file {mdl['datei']} cannot be read ({mdl['unlesbar']}); the engine cannot "
                            f"deploy it like this, and its processes are missing from all other checks. Findings about missing parts "
                            f"(worker without model, start without model, decisions) are therefore held back until the file is fixed.")

    def entscheidungen(self):
        """Business Rule Tasks ↔ DMN: aufgerufene Entscheidung fehlt; Entscheidung ohne Aufruf (Modell, Code, andere Entscheidung)."""
        dmn = self.dmn()
        aufrufe = {}
        for mdl, p, e in self.quell_elemente():
            ent = e.get("entscheidung") or {}
            if ent.get("id") and not str(ent["id"]).startswith("="):
                aufrufe.setdefault(ent["id"], []).append((mdl, e))
        code = {}
        for d, k in self.klassen():
            for m in k["methoden"]:
                for x in m.get("entscheidet") or []:
                    code.setdefault(x, []).append(f"{k['datei']}: {k['name']}.{m['name']}")
        if not dmn and not code and not aufrufe:
            return
        dateien = sorted({x["_datei"] for x in dmn.values()})
        for did, orte in sorted(aufrufe.items()):
            if did in dmn:
                continue
            mdl, e = orte[0]
            nah = sorted(dmn, key=lambda x: levenshtein(x.lower(), did.lower()))[:1]
            hint = f" Ähnlich: {nah[0]}." if nah and levenshtein(nah[0].lower(), did.lower()) <= 3 else ""
            hint_en = f" Similar: {nah[0]}." if hint else ""
            self.luecke("entscheidung_ohne_dmn", "fehlt", "bpmn", f"Entscheidung {did} fehlt",
                        f"„{e['name'] or e['id']}“ ({mdl['datei']}) ruft die Entscheidung {did} auf; "
                        + (f"die DMN-Dateien im Repository ({', '.join(dateien)}) enthalten sie nicht." if dateien
                           else "im Repository gibt es keine DMN-Datei.") + hint,
                        [f"{mdl['datei']}: {e['id']}" for mdl, e in orte[:3]], [], schluessel=f"dmn:{did}",
                        titel_en=f"Decision {did} is missing",
                        beschreibung_en=f"'{e['name'] or e['id']}' ({mdl['datei']}) calls the decision {did}; "
                        + (f"the DMN files in the repository ({', '.join(dateien)}) do not contain it." if dateien
                           else "there is no DMN file in the repository.") + hint_en)
        benoetigt = {b for x in dmn.values() for b in x.get("benoetigt") or []}
        if aufrufe or code:                                  # ohne jeden Aufruf (nur DMN-Dateien) nichts melden
            for did, x in sorted(dmn.items()):
                if did in aufrufe or did in code or did in benoetigt:
                    continue
                self.luecke("dmn_ohne_aufruf", "abweichend", "bpmn", f"Entscheidung {did} wird nicht aufgerufen",
                            f"„{x.get('name') or did}“ ({x['_datei']}) ruft weder ein Business Rule Task noch der Code auf, und keine "
                            f"andere Entscheidung benötigt sie – veraltet, oder der Aufruf fehlt.",
                            [f"{x['_datei']}: {did}"], [], schluessel=f"dmn_frei:{did}",
                            titel_en=f"Decision {did} is not called",
                            beschreibung_en=f"'{x.get('name') or did}' ({x['_datei']}) is called neither by a business rule task nor by the "
                            f"code, and no other decision requires it – outdated, or the call is missing.")

    def benennung(self):
        """Name eines Tasks im vorhandenen BPMN ↔ Nachricht, die sein Worker sendet."""
        w = self.worker()
        for mdl, p, e in self.quell_elemente():
            for d, k, m in w.get(e.get("job"), []):
                for x in m.get("sendet", []):
                    tn, tx = set(tokens(e["name"])), set(tokens(x))
                    if tn and tx and not (tn - tx <= {"goods", "order"} and tx - tn <= {"goods", "order"}) and len(tn & tx) < len(tx):
                        n = next((n for n in self.services.get("nachrichten", []) if stamm(n["name"]) == stamm(x)), None)
                        self.luecke("benennung_abweichend", "abweichend", "bpmn", f"„{e['name']}“ sendet {x}",
                                    f"Der Task heißt „{e['name']}“, sein Worker ({k['name']}) sendet {x}"
                                    + (f" („{n['titel']}“)" if n else "") + f": {', '.join(sorted(tn - tx))} ≠ {', '.join(sorted(tx - tn))}.",
                                    [f"{mdl['datei']}: {e['id']}", f"{k['datei']}: {k['name']}"],
                                    self.anforderungen(x, n["titel"]) if n else [],
                                    titel_en=f"'{e['name']}' sends {x}",
                                    beschreibung_en=f"The task is called '{e['name']}', its worker ({k['name']}) sends {x}"
                                    + (f" ('{n['titel']}')" if n else "") + f": {', '.join(sorted(tn - tx))} ≠ {', '.join(sorted(tx - tn))}.")

    def rest(self):
        """REST-Endpunkte ohne Eingaben, die eine Nachricht mit Daten verschicken (feste Werte im Code)."""
        for d, k in self.klassen():
            for m in k["methoden"]:
                rest = [a for a in m["annotationen"] if a["name"].endswith("Mapping")]
                eingaben = [p_["name"] for p_ in m["parameter"] if any(a["name"] in ("RequestBody", "RequestParam", "PathVariable")
                                                                       for a in p_["annotationen"])]
                genutzt = [x for x in eingaben if x not in m.get("ungenutzte_parameter", [])]
                if rest and m.get("sendet") and not genutzt and (m.get("literale_aufrufe") or not eingaben):
                    n = next((n for n in self.services.get("nachrichten", []) if stamm(n["name"]) in {stamm(x) for x in m["sendet"]}), None)
                    self.luecke("feste_daten", "fehlt", "code", f"{k['name']}.{m['name']}: feste Daten",
                                f"Der Endpunkt {rest[0]['args'].get('path') or rest[0]['args'].get('value') or ''} nutzt keine Eingaben "
                                f"({', '.join(eingaben) or 'keine'} unbenutzt) und verschickt {', '.join(m['sendet'])} mit festen Werten im Code.",
                                [f"{k['datei']}: {k['name']}.{m['name']}"],
                                self.anforderungen(*((n["name"], n["titel"], *[x["name"] for x in n.get("daten", [])] ,
                                                      *[t for x in n.get("daten", []) for t in x.get("teile", [])]) if n else ())),
                                titel_en=f"{k['name']}.{m['name']}: fixed data",
                                beschreibung_en=f"The endpoint {rest[0]['args'].get('path') or rest[0]['args'].get('value') or ''} uses no inputs "
                                f"({', '.join(eingaben) or 'none'} unused) and sends {', '.join(m['sendet'])} with fixed values in the code.")

    def pruefen(self) -> list[dict]:
        """Alle Regeln BPMN ↔ Code; Befunde mit Kennung B01 … (sortiert nach Sicht, Regel, Titel)."""
        for r in self.REGELN:
            getattr(self, r)()
        luecken = self.luecken
        if any(m.get("unlesbar") for m in self.quelle.get("modelle", [])):   # was fehlt, kann im kaputten Modell stehen
            luecken = [x for x in luecken if x["regel"] not in self.FOLGE_UNLESBAR]
        out = []
        for i, x in enumerate(sorted(luecken, key=lambda x: (x["sicht"], x["regel"], x["titel"])), 1):
            out.append({"id": f"B{i:02d}", **{k: v for k, v in x.items() if not k.startswith("_")}, "schluessel": x["_schluessel"]})
        return out


# Anzeigenamen der Regeln (Schlüssel bleiben: Feld regel und schluessel der Befunde) und was im Betrieb passiert
REGEL_TEXT = {
    "start_ohne_modell": ("Prozessstart ohne Modell", "Process start without model",
                          "Der Start schlägt zur Laufzeit fehl.", "The start fails at runtime."),
    "job_ohne_worker": ("Job ohne Worker", "Job without worker",
                        "Instanzen bleiben an diesem Schritt stehen.", "Instances get stuck at this step."),
    "worker_ohne_job": ("Worker ohne Modell", "Worker without model",
                        "Toter Code oder ein Schreibfehler im Job-Typ.", "Dead code, or a typo in the job type."),
    "nachricht_ohne_sender": ("Nachricht ohne Sender", "Message without sender",
                              "Instanzen warten für immer.", "Instances wait forever."),
    "platzhalter": ("Platzhalter statt Fachlogik", "Placeholder instead of logic",
                    "Der Schritt tut nichts – Ergebnisse fehlen still.", "The step does nothing – results silently missing."),
    "variable_abweichend": ("Variable anders geschrieben", "Variable name mismatch",
                            "Der Wert kommt nicht an; Entscheidungen arbeiten mit leeren Daten.",
                            "The value never arrives; decisions work with empty data."),
    "benennung_abweichend": ("Benennung abweichend", "Naming mismatch",
                             "Modell und Code meinen verschiedene Dinge – Verwechslungsgefahr.",
                             "Model and code mean different things – easy to confuse."),
    "feste_daten": ("Feste Daten statt Eingaben", "Hard-coded data instead of input",
                    "Jeder Aufruf schickt dieselben Werte.", "Every call sends the same values."),
    "entscheidung_ohne_dmn": ("Entscheidung fehlt", "Decision missing",
                              "Der Business Rule Task schlägt zur Laufzeit fehl.", "The business rule task fails at runtime."),
    "dmn_ohne_aufruf": ("Entscheidung ohne Aufruf", "Decision never called",
                        "Veraltete Regel – oder ein Aufruf fehlt.", "Outdated rule – or a call is missing."),
    "modell_unlesbar": ("Modell nicht lesbar", "Model not readable",
                        "Die Datei lässt sich nicht deployen.", "The file cannot be deployed."),
}
ART = {"fehlt": ("fehlt", "missing"), "abweichend": ("abweichend", "mismatch"), "unvollstaendig": ("unvollständig", "incomplete")}
SICHT = {"bpmn": ("Modell", "model"), "code": ("Code", "code"), "beide": ("Modell und Code", "model and code")}


def regel_name(regel: str, sprache: str = "en") -> str:
    t = REGEL_TEXT.get(regel)
    return (t[1] if sprache == "en" else t[0]) if t else regel


def bericht(befunde: list[dict], quelle: dict, code: dict, sprache: str = "en") -> str:
    """Befunde als Markdown in der gewählten Sprache (en, de): Übersicht je Regel mit der Folge im Betrieb, dann je
    Regel die Befunde mit Beschreibung und Belegen."""
    en = sprache == "en"
    n_m = sum(len(m.get("prozesse") or []) for m in quelle.get("modelle") or [])
    n_d = sum(len(m.get("entscheidungen") or []) for m in quelle.get("modelle") or [])
    n_k = sum(len(x.get("klassen") or []) for x in (code.get("dienste") or {}).values())
    T = (lambda de, e: e) if en else (lambda de, e: de)

    def z(n, de1, den, en1, enn):                   # Zahl mit Einzahl/Mehrzahl
        return f"{n} {(en1 if n == 1 else enn) if en else (de1 if n == 1 else den)}"
    L = [T("# BPMN ↔ Code: Befunde", "# BPMN ↔ code: findings"), "",
         " · ".join([z(len(befunde), "Befund", "Befunde", "finding", "findings"),
                     z(n_m, "Prozess", "Prozesse", "process", "processes") + T(" und ", " and ")
                     + z(n_d, "Entscheidung", "Entscheidungen", "decision", "decisions") + T(" in den Modellen", " in the models"),
                     z(n_k, "Klasse", "Klassen", "class", "classes") + T(" im Code", " in the code")]), ""]
    if not befunde:
        return "\n".join(L + [T("Keine Befunde – Modell und Code passen zusammen.", "No findings – models and code fit together."), ""])
    regeln = sorted({b["regel"] for b in befunde}, key=lambda r: list(REGEL_TEXT).index(r) if r in REGEL_TEXT else 99)
    L += [T("| Regel | Befunde | Folge im Betrieb |", "| Rule | Findings | What happens in production |"), "|---|---|---|"]
    for r in regeln:
        t = REGEL_TEXT.get(r)
        L.append(f"| {regel_name(r, sprache)} (`{r}`) | {sum(b['regel'] == r for b in befunde)} | {(t[3] if en else t[2]) if t else ''} |")
    L.append("")
    for r in regeln:
        L += [f"## {regel_name(r, sprache)} (`{r}`)", ""]
        for b in [x for x in befunde if x["regel"] == r]:
            titel = (b.get("titel_en") or b["titel"]) if en else b["titel"]
            text = (b.get("beschreibung_en") or b["beschreibung"]) if en else b["beschreibung"]
            art = ART.get(b["art"], (b["art"], b["art"]))[1 if en else 0]
            sicht = SICHT.get(b["sicht"], (b["sicht"], b["sicht"]))[1 if en else 0]
            L += [f"- **{b['id']} {titel}** ({art}, {T('zu ändern', 'fix in')}: {sicht})  ", f"  {text}"]
            L += [f"  - {T('Beleg', 'Evidence')}: `{x}`" for x in b["belege"]]
        L.append("")
    return "\n".join(L) + "\n"


# Schwere je Regel für SARIF und GitHub: error = scheitert zur Laufzeit, warning = Hinweis auf Fehler oder toten Code
FEHLER = {"start_ohne_modell", "job_ohne_worker", "nachricht_ohne_sender", "entscheidung_ohne_dmn", "modell_unlesbar",
          "variable_abweichend"}


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("kanonik-core")
    except Exception:  # noqa: BLE001 – ohne Installation
        m = re.search(r'^version = "([^"]+)"', (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else "0"


def stellen(befund: dict, code: dict, repo: Path | None) -> list[tuple[str, int]]:
    """(Datei relativ zum Repository, Zeile) je Beleg: Java über Klasse/Methode und ihre Zeile, BPMN/DMN über die id des
    Elements in der Datei; sonst Zeile 1."""
    zeilen: dict[tuple[str, str], int] = {}
    for d in (code.get("dienste") or {}).values():
        for k in d.get("klassen") or []:
            zeilen[(k.get("datei") or "", k["name"])] = k.get("zeile") or 1
            for m in k.get("methoden") or []:
                zeilen[(k.get("datei") or "", f"{k['name']}.{m['name']}")] = m.get("zeile") or k.get("zeile") or 1
    out = []
    for b in befund.get("belege") or []:
        datei, _, rest = str(b).partition(": ")
        if not rest or "/" not in datei and "." not in datei:
            continue
        rest = rest.strip()
        zeile = zeilen.get((datei, rest.split("(")[0].strip())) or zeilen.get((datei, rest.split(".")[0]))
        if zeile is None and repo is not None and (repo / datei).is_file():
            wort = re.split(r"[\s(]", rest)[0]
            ziel = rest.split("Entscheidung ", 1)[1].split()[0] if rest.startswith("Entscheidung ") else wort
            try:
                for i, z in enumerate((repo / datei).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if f'id="{ziel}"' in z or f"id='{ziel}'" in z:
                        zeile = i
                        break
            except OSError:
                pass
        out.append((datei, zeile or 1))
    return out


def sarif(befunde: list[dict], code: dict, repo: Path | None, sprache: str = "en") -> dict:
    """Befunde als SARIF 2.1.0 (GitHub Code Scanning, IDEs): Regeln mit Namen und Folge im Betrieb, je Befund Stellen
    und ein stabiler Fingerabdruck (schluessel)."""
    en = sprache == "en"
    regeln = sorted({b["regel"] for b in befunde} | set(REGEL_TEXT), key=lambda r: list(REGEL_TEXT).index(r) if r in REGEL_TEXT else 99)
    rules = []
    for r in regeln:
        t = REGEL_TEXT.get(r, (r, r, "", ""))
        rules.append({"id": r, "name": "".join(w.capitalize() for w in t[1].replace("-", " ").split()),
                      "shortDescription": {"text": t[1] if en else t[0]}, "fullDescription": {"text": t[3] if en else t[2]},
                      "defaultConfiguration": {"level": "error" if r in FEHLER else "warning"},
                      "helpUri": "https://github.com/der-weisse-schwan/kanonik-core#what-it-finds"})
    results = []
    for b in befunde:
        orte = stellen(b, code, repo) or [("", 1)]
        text = (b.get("beschreibung_en") or b["beschreibung"]) if en else b["beschreibung"]
        titel = (b.get("titel_en") or b["titel"]) if en else b["titel"]
        results.append({
            "ruleId": b["regel"], "ruleIndex": regeln.index(b["regel"]), "level": "error" if b["regel"] in FEHLER else "warning",
            "message": {"text": f"{titel}: {text}"},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": u, **({"uriBaseId": "%SRCROOT%"} if u else {})},
                                                **({"region": {"startLine": z}} if u else {})}} for u, z in orte if u] or [],
            "partialFingerprints": {"kanonikKey/v1": b["schluessel"]},
            "properties": {"kanonikId": b["id"], "art": b["art"], "sicht": b["sicht"]}})
    return {"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "Kanonik Core", "version": _version(), "semanticVersion": _version(),
                                          "informationUri": "https://github.com/der-weisse-schwan/kanonik-core", "rules": rules}},
                      "results": results}]}


def _gh(text: str, eigenschaft: bool = False) -> str:
    """Text für GitHub-Workflow-Befehle maskieren (%, Zeilenumbruch; in Eigenschaften auch : und ,)."""
    t = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return t.replace(":", "%3A").replace(",", "%2C") if eigenschaft else t


def github_anmerkungen(befunde: list[dict], code: dict, repo: Path | None, praefix: str = "", sprache: str = "en") -> list[str]:
    """Zeilen ::error/::warning für GitHub Actions – erscheinen als Anmerkungen im Pull Request (ohne Code Scanning)."""
    en = sprache == "en"
    out = []
    for b in befunde:
        art = "error" if b["regel"] in FEHLER else "warning"
        titel = (b.get("titel_en") or b["titel"]) if en else b["titel"]
        text = (b.get("beschreibung_en") or b["beschreibung"]) if en else b["beschreibung"]
        kopf = f"{regel_name(b['regel'], sprache)}: {titel}"
        orte = stellen(b, code, repo)
        if orte:
            u, z = orte[0]
            pfad = f"{praefix.rstrip('/')}/{u}" if praefix and praefix not in (".", "./") else u
            out.append(f"::{art} file={_gh(pfad, True)},line={z},title={_gh(kopf, True)}::{_gh(text)}")
        else:
            out.append(f"::{art} title={_gh(kopf, True)}::{_gh(text)}")
    return out


def schreiben(out_dir: Path, quelle: dict, code: dict, sprache: str = "en") -> list[dict]:
    befunde = ModellCode(out_dir, quelle=quelle, code=code).pruefen()
    out_dir.mkdir(parents=True, exist_ok=True)
    repo = paths.aus_ausgabe(quelle.get("repo"))         # in out/code/*.json relativ zur Domäne
    (out_dir / "befunde.json").write_text(json.dumps({"befunde": befunde}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "befunde.md").write_text(bericht(befunde, quelle, code, sprache), encoding="utf-8")
    (out_dir / "befunde.sarif").write_text(json.dumps(sarif(befunde, code, repo, sprache), ensure_ascii=False, indent=1), encoding="utf-8")
    return befunde


AUSLASSEN = {".git", ".svn", "target", "build", "node_modules", ".venv", "venv", "dist", "out", ".idea", ".gradle", "bin", "obj"}


def modelle_im_repo(repo: Path) -> list[Path]:
    """BPMN- und DMN-Dateien eines Repositorys (ohne Build-, Abhängigkeits- und Versionsordner)."""
    return sorted(f for f in repo.rglob("*") if f.suffix.lower() in (".bpmn", ".dmn") and f.is_file()
                  and not AUSLASSEN & set(f.relative_to(repo).parts[:-1]))


def aus_repo(repo: Path, dienste: list[str] = ()) -> tuple[dict, dict]:
    """(Modelle, Code) eines Repositorys in einem Schritt: BPMN/DMN lesen (quelle.py), Code lesen (java_leser.py)."""
    import xml.etree.ElementTree as ET
    from bpmn_code import quelle as Q
    from quellcode import java_leser as J
    repo = repo.resolve()
    modelle = []
    for f in modelle_im_repo(repo):
        try:
            x = Q.lesen(f)
        except ET.ParseError as e:
            x = {"unlesbar": str(e)}
        x["datei"] = f.relative_to(repo).as_posix()
        modelle.append(x)
    d = {n: repo / p for n, _, p in (x.partition("=") for x in dienste)} or {repo.name: repo}
    return {"repo": str(repo), "modelle": modelle}, J.lesen(repo, d)


def main(argv=None):
    from kanonik.konsole import utf8
    utf8()                                       # Windows: Umleitung sonst cp1252 (UnicodeEncodeError)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=None, help="Projekt prüfen (liest Code und BPMN/DMN selbst) – ein Befehl")
    ap.add_argument("--dienst", action="append", default=[], metavar="NAME=PFAD",
                    help="mit --repo: Dienst und Ordner (mehrfach); ohne: das ganze Repository als ein Dienst")
    ap.add_argument("--sprache", "--lang", choices=["en", "de"], default="en", help="Sprache von befunde.md (Standard en)")
    ap.add_argument("--bpmn-quelle", type=Path, default=None, help="Standard: out/code/bpmn_quelle.json der Domäne")
    ap.add_argument("--java", type=Path, default=None, help="Standard: out/code/java.json der Domäne")
    ap.add_argument("--out", type=Path, default=None, help="Standard: out/pruefung der Domäne")
    ap.add_argument("--streng", action="store_true", help="Rückgabewert 1, wenn es Befunde gibt (CI-Prüfung)")
    ap.add_argument("--github", action="store_true",
                    help="GitHub Actions: Befunde als Anmerkungen (::error/::warning), Bericht in die Zusammenfassung, Ausgaben")
    a = ap.parse_args(argv)
    if a.repo:
        if not a.repo.is_dir():
            ap.error(f"--repo {a.repo}: kein Ordner")
        q, c = aus_repo(a.repo, a.dienst)
        out = a.out or Path("kanonik-befunde")
    else:
        q = _laden(a.bpmn_quelle or paths.OUT / "code" / "bpmn_quelle.json", {"modelle": []})
        c = _laden(a.java or paths.OUT / "code" / "java.json", {"dienste": {}})
        out = a.out or paths.OUT / "pruefung"
    befunde = schreiben(out, q, c, a.sprache)
    if a.repo:
        print(f"{len(q['modelle'])} BPMN/DMN-Dateien, {sum(len(d['klassen']) for d in c['dienste'].values())} Klassen")
    if a.github:
        import os
        repo = paths.aus_ausgabe(q.get("repo"))
        praefix = os.path.relpath(repo, Path.cwd()).replace("\\", "/") if repo else ""
        for z in github_anmerkungen(befunde, c, repo, "" if praefix == "." else praefix, a.sprache):
            print(z)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write((out / "befunde.md").read_text(encoding="utf-8") + "\n")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"findings={len(befunde)}\nerrors={sum(b['regel'] in FEHLER for b in befunde)}\n"
                        f"report={out / 'befunde.md'}\nsarif={out / 'befunde.sarif'}\n")
    print(f"{len(befunde)} Befunde -> {out}")
    return 1 if a.streng and befunde else 0


if __name__ == "__main__":
    sys.exit(main())
