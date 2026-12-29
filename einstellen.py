#!/usr/bin/env python3
"""Wettkampf und Design einstellen (einstellungen.json).

  python einstellen.py lesen     -> prüft die Datei und gibt ERGEBNIS_URL=… und DESIGN=… aus (für $GITHUB_ENV)
  python einstellen.py setzen    -> übernimmt eine Anfrage der Einstellungsseite. Eingaben kommen nur über Umgebungsvariablen:
                                    ANFRAGE (Text des GitHub-Issues, bei GITHUB_EVENT_NAME=issues) oder WETTKAMPF und DESIGN (Run workflow).
                                    Schreibt einstellungen.json und die Antwort nach antwort.md; Rückgabewert 1 = abgelehnt.
"""
import json
import os
import re
import sys

import abholen

HIER = os.path.dirname(os.path.abspath(__file__))
DATEI = os.path.join(HIER, "einstellungen.json")
VARIANTEN = ("", "-modern", "-hell", "-geteilt")
STANDARD = ["standard", "standard-modern"]      # ohne Logo, deshalb ohne -hell und -geteilt


class Ungueltig(Exception):
    pass


def designs():
    ordner = sorted(d for d in os.listdir(os.path.join(HIER, "designs")) if os.path.isdir(os.path.join(HIER, "designs", d)))
    return STANDARD + [d + v for d in ordner for v in VARIANTEN]


def wettkampf_id(eingabe):
    """Link oder ID -> ID; leer -> '' (kein Wettkampf). Nur Links von ergebnisse.leichtathletik.de."""
    e = (eingabe or "").strip()
    if e.lower() in abholen.KEIN_WETTKAMPF:
        return ""
    if re.fullmatch(r"[0-9]{4,9}", e):
        return e
    m = re.fullmatch(r"https?://ergebnisse\.leichtathletik\.de(/[\w./-]*)(?:[?#]\S*)?", e, re.I | re.A)
    pfad = m.group(1) if m else ""
    m = re.search(r"/([0-9]{4,9})/?$", pfad) or re.search(r"/([0-9]{4,9})(?:/|$)", pfad)
    if not m:
        raise Ungueltig("Das ist kein Wettkampf-Link von ergebnisse.leichtathletik.de und keine Wettkampf-ID.")
    return m.group(1)


def design_pruefen(name):
    name = (name or "").strip().lower() or "standard"
    if name not in designs():
        raise Ungueltig("Dieses Design gibt es nicht. Möglich sind: %s." % ", ".join(designs()))
    return name


def anfrage_lesen(text):
    """'Wettkampf: …' und 'Design: …' aus dem Issue-Text; beide Zeilen müssen da sein."""
    werte = {}
    for k in ("wettkampf", "design"):
        m = re.search(r"^[ \t]*%s:[ \t]*(.*?)[ \t]*$" % k, (text or "").replace("\r", ""), re.I | re.M)
        if not m:
            raise Ungueltig("In der Anfrage fehlt die Zeile „%s:“." % k.capitalize())
        werte[k] = m.group(1)
    return werte["wettkampf"], werte["design"]


def lesen():
    with open(DATEI, encoding="utf-8") as f:
        d = json.load(f)
    return wettkampf_id(str(d.get("wettkampf") or "")), design_pruefen(d.get("design"))


def setzen(wettkampf, design):
    wid, design = wettkampf_id(wettkampf), design_pruefen(design)
    titel = "kein Wettkampf"
    if wid:
        try:
            seite = abholen.hole("%s/Competitions/Details/%s" % (abholen.BASIS, wid))
        except Exception:  # noqa: BLE001
            raise Ungueltig("Der Wettkampf %s ist beim DLV nicht abrufbar (falsche Nummer oder Seite gestört)." % wid)
        m = re.search(r'<h1[^>]*>\s*<div style="flex: 1;">(.*?)</div>', seite, re.S)
        titel = re.sub(r"[^\w .,:/+()–-]", "", abholen.text(m.group(1)) if m else "").strip()
        if not titel:
            raise Ungueltig("Unter der Nummer %s gibt es beim DLV keinen Wettkampf." % wid)
    with open(DATEI, "w", encoding="utf-8") as f:
        json.dump({"wettkampf": "%s/Competitions/Details/%s" % (abholen.BASIS, wid) if wid else "", "design": design},
                  f, ensure_ascii=False, indent=2)
        f.write("\n")
    return titel, design


def main():
    if sys.argv[1:] == ["lesen"]:
        try:
            wid, design = lesen()
        except (Ungueltig, ValueError, AttributeError) as e:
            sys.exit("::error::einstellungen.json ist ungültig: %s" % e)
        print("ERGEBNIS_URL=%s\nDESIGN=%s" % (wid, design))
    elif sys.argv[1:] == ["setzen"]:
        abgelehnt = False
        try:
            werte = anfrage_lesen(os.environ.get("ANFRAGE")) if os.environ.get("GITHUB_EVENT_NAME") == "issues" else \
                (os.environ.get("WETTKAMPF", ""), os.environ.get("DESIGN", ""))
            antwort = "✅ Übernommen: **%s**, Design `%s`. Die Seite ist in etwa 1–2 Minuten aktualisiert." % setzen(*werte)
        except Ungueltig as e:
            abgelehnt, antwort = True, "❌ Nicht übernommen: %s Es wurde nichts geändert." % e
        with open("antwort.md", "w", encoding="utf-8") as f:
            f.write(antwort + "\n")
        print(antwort)
        sys.exit(1 if abgelehnt else 0)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
