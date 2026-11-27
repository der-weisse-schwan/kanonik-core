# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Markdown-Bericht für den Fokus-Service."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from .text import display


def _tbl(head: list[str], rows: list[list]) -> str:
    def c(x):
        return str("" if x is None else x).replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(c(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


def write_report(path: Path, cfg, ss, docs, elements, cls, va, m, findings, occ_rules, stats):
    svc = ss.services.get(cfg.focus_service)
    if svc is None:
        path.write_text(f"Fokus-Service {cfg.focus_service} nicht gefunden.\n", encoding="utf-8")
        return
    L: list[str] = []
    msgs = [o.message_code for o in svc.operations if o.message_code]
    occ = [f for c in msgs for f in ss.messages[c].fields[1:]]
    ids = {f.de_id for f in occ if f.de_id}
    status = Counter(f.status for f in occ)
    rules = sum(occ_rules(f) for c in msgs for f in ss.messages[c].fields)
    used_cl = sorted({c for f in occ for c in f.codelists})
    with_vals = [c for c in used_cl if c in cls and cls[c].codes]

    L += [f"# Bericht: {svc.short_name}", "",
          f"> {svc.documentation}", "",
          f"Richtung: **{svc.direction.replace('_', ' ')}** · PortType `{svc.port_type}` · "
          f"Artefaktversion {svc.artefakt_version}", "",
          "## Eingaben", "",
          _tbl(["Eingabe", "Wert"], [
              ["WSDL-Pfade", ", ".join(Path(x).name for x in stats["inputs"]["wsdl_paths"])],
              ["Services geladen", len(stats["inputs"]["services"])],
              ["Nachrichten mit XSD", stats["inputs"]["messages_xsd"]],
              ["Nachrichtenstrukturen (JSON)", stats["inputs"]["messages_json"]],
              ["… davon ohne XSD (nicht im Graphen)", stats["inputs"]["messages_json_only"]],
              ["… XSD ohne JSON (ohne Titel)", stats["inputs"]["messages_xsd_only"]],
              ["Codelisten", stats["inputs"]["codelists"]],
          ]), "",
          "Jede gelesene Datei: `schema/inventory.csv`; Abdeckung je Nachricht: `schema/message_coverage.csv`.", "",
          "## Kennzahlen", "",
          _tbl(["Größe", "Wert"], [
              ["Operationen", len(svc.operations)],
              ["Nachrichten (Eingang)", len(msgs)],
              ["Feldvorkommen", len(occ)],
              ["verschiedene Datenelemente (Kennung)", len(ids)],
              ["Status R / O / D", f"{status['R']} / {status['O']} / {status['D']}"],
              ["Prüfregeln je Feldvorkommen (Kardinalität, Datentyp, Länge, Muster, Werteliste, Bereich)", rules],
              ["referenzierte Codelisten", len(used_cl)],
              ["… davon mit Werten in codelisten.zip", len(with_vals)],
              ["… davon nur extern veröffentlicht", len(used_cl) - len(with_vals)],
          ]), "",
          "Alle Operationen sind *fire-and-forget* mit leerer Antwort: Benachrichtigungen des Systems an "
          "das System des Teilnehmers (BPMN: eingehende Nachrichtenereignisse).", ""]

    # Operationen -> Kapitel
    rk = m.message_ranking
    rows = []
    for o in svc.operations:
        d = docs.get(o.message_code)
        r = rk.get(o.message_code, {})
        sc = r.get("scope", [])
        gl = r.get("global", [])
        def fmt(x):
            return ", ".join(f"{va.sections[s].number} ({v / x[0][0]:.2f})" for v, s in x[:3]) if x else "–"
        rows.append([o.name, o.message_code, d.short if d else "", d.title if d else "", fmt(sc),
                     f"{va.sections[gl[0][1]].number}" if gl else "–"])
    L += [f"## Operation → Nachricht → VA-Kapitel", "",
          f"Rangfolge per BM25 über Kapitelüberschrift und Absätze. Anfrage: Nachrichtentitel (aus "
          f"den Nachrichtenstrukturen) und die spezifischsten Datenelemente der Nachricht. Spalte "
          f"*Kapitel {cfg.scope_prefix}* zeigt die drei besten Kapitel innerhalb von {cfg.scope_prefix} "
          f"(relativer Wert), *global* das beste Kapitel der gesamten VA. Alle Zuordnungen sind Kandidaten.", "",
          _tbl(["Operation", "Nachricht", "Kürzel", "Titel", f"Kapitel {cfg.scope_prefix}", "global"], rows), ""]

    # Abdeckung der Datenelemente
    term_of_el: dict[str, list] = defaultdict(list)
    for t in m.terms.values():
        for s in t.sources:
            if s["type"] == "DataElement":
                term_of_el[s["id"]].append(t)
    links_by_term = defaultdict(list)
    for l in m.links:
        if l.source_type == "Term":
            links_by_term[l.source_id].append(l)
    scope = cfg.scope_prefix + "."
    def sec_of(l):
        if l.target_type == "Block":
            return m.block_by_id[l.target_id].section_number
        if l.target_type == "Section":
            return va.sections[l.target_id].number
        return None
    cov = Counter()
    per_section = defaultdict(Counter)
    for i in ids:
        ts = term_of_el.get(i, [])
        ls = [l for t in ts for l in links_by_term[t.id]]
        auto = [l for l in ls if l.status == "auto"]
        if any(l.rel == "MATCHES" and l.target_type == "Concept" and l.status == "auto" for l in ls):
            cov["concept"] += 1
        if auto:
            cov["any_auto"] += 1
        if ls:
            cov["any"] += 1
        if any((sec_of(l) or "") .startswith(scope) or sec_of(l) == cfg.scope_prefix for l in auto):
            cov["scope"] += 1
        for l in auto:
            s = sec_of(l)
            if s and ((s + ".").startswith(scope)):
                for t in ts:
                    per_section[s][t.label] += 1
    n = len(ids)
    L += ["## Abdeckung der Datenelemente durch die VA", "",
          _tbl(["Kriterium", "Datenelemente", "Anteil"], [
              ["mit Begriff im Glossar/Abkürzungsverzeichnis (exakt/Abkürzung/Komposita)", cov["concept"], f"{cov['concept'] / n:.0%}"],
              ["wörtlich in der VA erwähnt oder Begriff (automatisch)", cov["any_auto"], f"{cov['any_auto'] / n:.0%}"],
              [f"davon im Kapitel {cfg.scope_prefix}", cov["scope"], f"{cov['scope'] / n:.0%}"],
              ["mit irgendeinem Treffer inkl. Kandidaten", cov["any"], f"{cov['any'] / n:.0%}"],
          ]), "",
          "Die Labels der Datenelemente sind häufig generisch (z. B. *Identifikationsnummer*, *Code*, "
          "*Name*). Die Zahlen beziehen sich deshalb auf Benennungen; ob ein Treffer zum konkreten Kontext "
          "passt (Leser vs. Bürge), entscheidet erst der Pfad in der Nachricht.", ""]

    rows = []
    for s in sorted(per_section, key=lambda x: [int(p) for p in x.split(".")]):
        sec = va.section_by_number.get(s)
        top = ", ".join(f"{k}" for k, _ in per_section[s].most_common(12))
        rows.append([s, sec.title if sec else "", len(per_section[s]), top])
    L += [f"## Begriffe der Fokus-Nachrichten je Kapitel {cfg.scope_prefix}", "",
          _tbl(["Kapitel", "Titel", "Begriffe", "Beispiele"], rows), ""]

    # Begriffstreffer (Glossar)
    rows = []
    for i in sorted(ids, key=lambda x: (0, int(x), "") if str(x).isdigit() else (1, 0, str(x))):
        for t in term_of_el.get(i, []):
            for l in links_by_term[t.id]:
                if l.rel == "MATCHES" and l.status == "auto" and l.target_type in ("Concept", "IdStructure"):
                    rows.append([i, t.label, l.method, l.relation, l.target_label])
    seen, uniq = set(), []
    for r in rows:
        k = (r[1], r[4], r[2])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    L += ["## Datenelemente ↔ VA-Begriffe (automatisch)", "",
          _tbl(["Kennung (erste)", "Benennung", "Methode", "SKOS", "Begriff des Dokuments"], uniq[:80]), ""]

    # Codelisten
    corr = defaultdict(list)
    for l in m.links:
        if l.rel == "CORRESPONDS_TO":
            corr[l.source_id].append(f"{l.target_label} ({l.score:.2f})")
    rows = []
    for c in used_cl:
        cl = cls.get(c)
        rows.append([c, cl.name if cl else "?", "extern" if cl and cl.external else len(cl.codes) if cl else "fehlt",
                     " ".join(cl.procedure_areas) if cl else "", "; ".join(corr.get(c, []))])
    L += ["## Codelisten des Services", "",
          _tbl(["Codeliste", "Name", "Codes", "Verfahrensbereiche", "Entsprechung in der VA"], rows), ""]
    allcorr = [l for l in m.links if l.rel == "CORRESPONDS_TO"]
    if allcorr:
        L += ["VA-Codelisten mit Entsprechung in codelisten.zip (alle Listen, nicht nur dieser Service):", "",
              _tbl(["VA-Codeliste", "Codeliste", "Wert", "Beleg"],
                   [[l.target_label, f"{l.source_id} {l.source_label}", l.score, l.evidence] for l in allcorr]), ""]

    # Befunde
    fk = Counter(f["kind"] for f in findings)
    L += ["## Befunde zur Datenqualität", ""]
    explain = {
        "json_xsd_renamed": "Feld in JSON und XSD an gleicher Position, Name abweichend",
        "json_xsd_json_only": "Feld nur in der Nachrichtenstruktur (JSON), nicht im XSD",
        "json_xsd_exact": "gleiches Feld, aber Status/Wiederholung/Gruppe abweichend",
        "de_id_conflict": "gleiche Kennung mit unterschiedlicher Bedeutung",
        "type_structure_variant": "gleicher Typ mit abweichender Struktur (eigene SHACL-Variante)",
        "enumeration_not_in_codelist": "XSD-Enumeration enthält Werte, die die Codeliste nicht kennt",
        "codelist_missing": "referenzierte Codeliste fehlt",
    }
    L.append(_tbl(["Befund", "Anzahl", "Bedeutung"], [[k, v, explain.get(k, "")] for k, v in fk.most_common()]))
    L.append("")
    for f in findings:
        if f["kind"] in ("json_xsd_renamed", "json_xsd_json_only", "json_xsd_exact", "de_id_conflict"):
            if f["kind"] == "de_id_conflict":
                L.append(f"- `Kennung {f['de_id']}`: {', '.join(f['names'])} ({', '.join(f['kinds'])}) in {', '.join(f['messages'])}")
            else:
                L.append(f"- {f['message']} Feld {f.get('feld_nr')}: JSON „{f.get('json_name')}“ ↔ XSD "
                         f"„{f.get('xsd_name_de') or '–'}“ {'; '.join(f.get('issues') or [])}")
    L += ["", f"Bedingte Felder (Status D) im Service: **{status['D']}**. Für sie enthält das Schema keine "
          "Bedingung; die SHACL-Shapes tragen dafür einen Hinweis (`rdfs:comment`) statt einer Regel.", ""]

    L += ["## Lesehilfe Methoden", "",
          _tbl(["Methode", "Bedeutung", "Status"], [
              ["exact", "gleiche Stammformen (Flexion normalisiert)", "auto"],
              ["abbreviation", "Benennung = Abkürzung aus dem Abkürzungsverzeichnis", "auto"],
              ["compound_equal", "gleiche Kompositateile (Ausleihtheke ~ Theke der Ausleihe)", "auto"],
              ["contains_concept", "VA-Begriff steckt als Teilphrase in der Benennung (skos:broadMatch)", "auto"],
              ["fuzzy", "Zeichen-n-Gramme + Levenshtein", "Kandidat"],
              ["phrase / phrase_abbr", "Benennung wörtlich im Absatz, ggf. über aufgelöste Abkürzung (EGB → ergänzende Bestellung)", "auto"],
              ["proximity*", "alle Wörter im Fenster von 6 (Komposita: 4) Wörtern", "Kandidat"],
              ["bm25 / bm25_scope", "Rangfolge Nachricht → Kapitel", "Kandidat"],
          ]), ""]
    path.write_text("\n".join(L), encoding="utf-8")
