#!/usr/bin/env python3
"""Selbsttest: liest abgeschlossene Wettkämpfe und vergleicht mit gespeicherten Sollwerten.

Zwei Arten:
  offline  liest gespeicherte DLV-Seiten (tests/html/, Sollwerte tests/erwartet-offline.json).
           Schlägt er fehl, steckt der Fehler im Abholskript – die DLV-Seiten sind ja unverändert.
  live     holt dieselben Wettkämpfe von ergebnisse.leichtathletik.de (Sollwerte tests/erwartet.json).
           Schlägt nur er fehl, hat der DLV etwas geändert (Seitenaufbau, Daten korrigiert, Wettkampf archiviert).

Aufruf:  python tests/pruefen.py [--offline]            -> prüfen (Rückgabewert 1 bei Abweichungen)
         python tests/pruefen.py [--offline] --neu      -> Sollwerte neu erzeugen (nur nach bewusster Änderung!)
Gespeicherte Seiten neu aufnehmen: python tests/aufnehmen.py
"""
import contextlib
import gzip
import json
import os
import re
import sys
import tempfile
import time

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
import abholen  # noqa: E402

FAELLE = {
    "18429": "Hallenkreismeisterschaft 2026 (Vorläufe, Finals, gemeinsame Wettbewerbe, Staffel)",
    "21235": "DSC Sprintabend 2026 (viele Klassen in gemeinsamen Läufen)",
    "21185": "Ostsächsische Hallenmehrkampf-Meisterschaft 2026 (Mehrkämpfe)",
    "19600": "Hessische Meisterschaften U20/U18 2026 (Freiluft: Wind, Startlisten)",
}


def kennzahlen(d, mit_namen):
    """Die Werte, die sich bei einem abgeschlossenen Wettkampf nicht mehr ändern sollten.
    mit_namen: nur offline (erfundene Namen). Live kommen echte – die sollen weder in den Sollwerten noch im Protokoll stehen,
    dort genügt, dass es nach einem Namen aussieht."""
    def name(e):
        if mit_namen or e["team"]:
            return e["name"]
        if not e["name"]:
            return "(leer)"
        return "(kein Name)" if re.search(r"[\d;:/<>]", e["name"]) else "(Name aus %d Wörtern)" % len(e["name"].split())

    ws = d["wettbewerbe"]
    sieger = {}
    for w in ws:
        for code, eintraege in sorted(w["klassen"].items()):
            erster = next((e for e in eintraege if e["rang"] == 1), None)
            if erster:
                sieger["%s %s" % (w["name"], code)] = [name(erster), erster["verein"], erster["ergebnis"], erster.get("einzeln", [])]
    erste_meldung = {}
    for w in ws:
        if w["meldungenZeigen"] and w["meldungen"]:
            e = w["meldungen"][0]
            erste_meldung[w["name"]] = [e["bib"], name(e), e["verein"], e["meldewert"], e["klasse"], e["team"]]
    startlisten = [w for w in ws if w.get("startliste")]
    erste_startliste = {}
    for w in startlisten:
        e = w["startliste"][0]
        erste_startliste[w["name"]] = [w.get("startlisteKopf", ""), e["lauf"], e["bahn"], e["bib"], name(e), e["verein"], e["klasse"]]
    wind = {}
    for w in ws:
        for code, eintraege in sorted(w["klassen"].items()):
            mit = [e for e in eintraege if e.get("wind")]
            if mit:
                wind["%s %s" % (w["name"], code)] = [name(mit[0]), mit[0]["wind"]]
    return {
        "wettkampf": d["wettkampf"],
        "startlisten": len(startlisten),
        "startlisten_eintraege": sum(len(w["startliste"]) for w in startlisten),
        "startlisten_ohne_klasse": sum(1 for w in startlisten for e in w["startliste"] if not e["klasse"]),
        "erste_startliste": erste_startliste,
        "wind_eintraege": sum(1 for w in ws for v in w["klassen"].values() for e in v if e.get("wind")),
        "wind": wind,
        "wettbewerbe": len(ws),
        "mehrkaempfe": sum(1 for w in ws if w.get("mehrkampf")),
        "teile_von_mehrkaempfen": sum(1 for w in ws if w.get("teilVon")),
        "vorlaeufe": sum(1 for w in ws if w["vorlauf"]),
        "gemeinsame": sum(1 for w in ws if w["gesamt"]),
        "klassen": [k["code"] for k in d["klassen"]],
        "ergebniszeilen": sum(len(v) for w in ws for v in w["klassen"].values()),
        "meldungen": sum(len(w["meldungen"]) for w in ws if w["meldungenZeigen"]),
        "staffeln": sum(1 for w in ws for v in w["klassen"].values() for e in v if e["team"]),
        "offiziell": sum(1 for w in ws if w["offiziell"]),
        "disziplinen": sorted({w["disziplin"] for w in ws}),
        "sieger": sieger,
        "erste_meldung": erste_meldung,
    }


class FehltInAufnahme(Exception):
    pass


@contextlib.contextmanager
def offline(wid):
    """abholen.hole und die Uhr auf die Aufnahme umbiegen – so ist alles reproduzierbar."""
    with gzip.open(os.path.join(HIER, "html", "%s.json.gz" % wid), "rt", encoding="utf-8") as f:
        aufnahme = json.load(f)

    def hole(url, versuche=3):
        if url not in aufnahme["seiten"]:
            raise FehltInAufnahme("Seite nicht in der Aufnahme: %s (Testseiten neu aufnehmen: tests/aufnehmen.py)" % url)
        return aufnahme["seiten"][url]

    echt_hole, echt_zeit = abholen.hole, time.time
    abholen.hole, time.time = hole, lambda: aufnahme["aufgenommen"]
    try:
        yield
    finally:
        abholen.hole, time.time = echt_hole, echt_zeit


def main():
    neu = "--neu" in sys.argv
    ist_offline = "--offline" in sys.argv
    pfad = os.path.join(HIER, "erwartet-offline.json" if ist_offline else "erwartet.json")
    erwartet = {} if neu else json.load(open(pfad, encoding="utf-8"))
    fehler = []
    ergebnis = {}
    for wid, beschreibung in FAELLE.items():
        soll = erwartet.get(wid, {})
        # bis zu 2 Versuche: einzelne, kurz nicht erreichbare DLV-Seiten sollen keinen Fehlalarm auslösen
        for versuch in (1, 2):
            print("== %s: %s%s%s" % (wid, beschreibung, " [offline]" if ist_offline else "", "" if versuch == 1 else " (2. Versuch)"))
            with tempfile.TemporaryDirectory() as tmp, (offline(wid) if ist_offline else contextlib.nullcontext()):
                abholen.main(wid, tmp, None, os.path.join(tmp, "modus.json"))
                d = json.load(open(os.path.join(tmp, "ergebnisse.json"), encoding="utf-8"))
                modus = json.load(open(os.path.join(tmp, "modus.json"), encoding="utf-8"))
            k = kennzahlen(d, ist_offline)
            k["modus"], k["warnungen"] = modus["modus"], modus["warnungen"]
            if neu or ist_offline or k == soll or not any("nicht lesbar" in w for w in k["warnungen"]):
                break
        ergebnis[wid] = k
        if neu:
            continue
        for schluessel in sorted(set(soll) | set(k)):
            if soll.get(schluessel) != k.get(schluessel):
                a, b = soll.get(schluessel), k.get(schluessel)
                if isinstance(a, dict) and isinstance(b, dict):
                    diff = [x for x in sorted(set(a) | set(b)) if a.get(x) != b.get(x)]
                    detail = "%d Abweichung(en), z. B. %s: %s -> %s" % (len(diff), diff[0], a.get(diff[0]), b.get(diff[0]))
                else:
                    detail = "%s -> %s" % (str(a)[:200], str(b)[:200])
                fehler.append("%s %s: %s" % (wid, schluessel, detail))
    if neu:
        with open(pfad, "w", encoding="utf-8") as f:
            json.dump(ergebnis, f, ensure_ascii=False, indent=1)
        print("Sollwerte gespeichert:", pfad)
        return
    if fehler:
        print("\nABWEICHUNGEN (%d):" % len(fehler))
        for f in fehler:
            print("  -", f)
        with open(os.environ.get("PRUEF_BERICHT", os.devnull), "w", encoding="utf-8") as f:
            f.write("\n".join("• " + (x if len(x) <= 220 else x[:217] + "…") for x in fehler[:10]) + ("\n…" if len(fehler) > 10 else ""))
        sys.exit(1)
    print("\nAlles wie erwartet.")


if __name__ == "__main__":
    main()
