#!/usr/bin/env python3
"""Holt Meldungen und Ergebnisse eines Wettkampfs von ergebnisse.leichtathletik.de
und schreibt sie als kompakte JSON-Datei für den Medaillenspiegel.

Aufruf:  python abholen.py <Wettkampf-URL oder -ID> <Ausgabeordner>
             [--zustand zustand.json]   Zwischenstand des letzten Laufs (nur Geändertes neu holen)
             [--modus modus.json]       Betriebsart für den Workflow (live / ruhe / fertig)
             [--wertung verein|lv]      Medaillenspiegel in der Discord-Zusammenfassung nach Verein oder Landesverband
             [--seit JJJJ-MM-TT]        Tag, an dem der Wettkampf eingestellt wurde (siehe ablauf)
         Umgebungsvariable AUSBLENDEN: Personen, die nicht erscheinen sollen (eine je Zeile, siehe ausblenden_lesen)
         Schreibt <Ausgabeordner>/ergebnisse.json und <Ausgabeordner>/version.json.
         (jede Seite des Wettkampfs geht, z.B. .../Competitions/Resultoverview/18429)
"""
import argparse
import hashlib
import html
import os
import json
import re
import sys
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZEITZONE = ZoneInfo("Europe/Berlin")  # Zeitangaben auf ergebnisse.leichtathletik.de
UA = "Mozilla/5.0 Medaillenspiegel"
BASIS = "https://ergebnisse.leichtathletik.de"

VORLAUF = re.compile(r"vorl(ä|ae)uf|vorlauf|zwischenl(ä|ae)uf|zwischenlauf|halbfinal|qualifikation|ausscheidung", re.I)
RUNDE = re.compile(r"\s+(Vor/Endkampf|Vorkampf|Endkampf|[A-D]{1,2}-Finale|Finale|Endlauf|Vorl(ä|ae)ufe|Vorlauf|Zwischenl(ä|ae)ufe|Zwischenlauf|"
                   r"Halbfinale|Zeitl(ä|ae)ufe|Zeitlauf|L(ä|ae)ufe|Qualifikation|Ausscheidung|Entscheidung)$", re.I)
CODE = re.compile(r"^([MW]|[MW]J?U\d+|[MW]K?U\d+|[MW]\d+|X)$")
nur_code = lambda k: k if CODE.match(k or "") else ""   # nur echte Klassenkürzel (sonst z. B. Punkte)
# Staffeln erkennen (Kopfzeile der Meldeliste sagt bei Staffeln trotzdem "Verein")
STAFFEL = re.compile(r"staffel|\d+\s*x\s*\d+", re.I)
# Disziplinen, bei denen ein höherer Meldewert besser ist (Sprung, Wurf, Mehrkampf)
HOEHER_BESSER = re.compile(r"sprung|wurf|sto(ß|ss)|kugel|speer|diskus|hammer|ball|kampf|punkte", re.I)


# ---------------------------------------------------------------- Hilfen
def hole(url, versuche=3):
    for i in range(versuche):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            if i == versuche - 1:
                raise
            time.sleep(2 * (i + 1))


def text(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def firstline(block, col, nr=0):
    treffer = re.findall(r'<div class="%s">\s*<div class="firstline">(.*?)</div>' % col, block, re.S)
    return text(treffer[nr]) if len(treffer) > nr else ""


def secondline(block, col):
    m = re.search(r'<div class="%s">\s*<div class="firstline">.*?</div>\s*<div class="secondline">(.*?)</div>' % col, block, re.S)
    return text(m.group(1)) if m else ""


def ist_team(block, disziplin=""):
    if STAFFEL.search(disziplin or ""):
        return True
    # Kopfzeile: bei Einzelstartern "Name / Verein", bei Mannschaften steht dort etwas anderes.
    # Wird sie nicht erkannt (z. B. nach einem Umbau der DLV-Seiten), gilt Einzelstarter – das ist der häufige Fall.
    kopf = re.search(r'class="blockheader">(.*?)<div class="entryline"', block, re.S)
    zweite = kopf and re.search(r'<div class="col-2">.*?class="secondline">(.*?)</div>', kopf.group(1), re.S)
    beschriftung = text(zweite.group(1)).lower() if zweite else ""
    return bool(beschriftung) and "verein" not in beschriftung


# "LSV Pirna II", "LSV Pirna 2", "StG Hünfeld-1", "Eintracht Frankfurt WU20 I" -> Verein (mehrere Staffeln eines
# Vereins zählen für den Verein). Nur eine einzelne Ziffer – "VfL Pirna-Copitz 07" bleibt; "e. V." ist keine römische Fünf.
TEAM_ZUSATZ = re.compile(r"(?:\s+(?i:[mw]j?u?\d{2})(?:\s+(?:[IVX]{1,4}|[1-9])\.?)?|(?<!\be\.)(?:\s+|-)(?:[IVX]{1,4}|[1-9])\.?)$")


def deutsch(s):
    """Sortierschlüssel wie localeCompare(…, 'de') auf der Seite: Groß/Klein egal, Ä wie A, ß wie ss"""
    s = unicodedata.normalize("NFD", (s or "").casefold().replace("ß", "ss"))
    return "".join(c for c in s if not unicodedata.combining(c)), s


def vereins_schluessel(v):
    """zum Vergleichen: Groß/Klein, Leerzeichen und "e.V." egal"""
    return re.sub(r"\s+", " ", re.sub(r"\be\.\s?V\.?$", "", v or "").strip()).casefold()


def staffel_vereine(liste):
    """Mannschaften dem Verein der Einzelstarter zuordnen: "Eintracht Frankfurt" (Staffel, Zusatz abgeschnitten)
    -> "Eintracht Frankfurt e.V.", wenn es im Wettkampf genau einen solchen Verein gibt – sonst zählen Staffel- und
    Einzelmedaillen im Medaillenspiegel getrennt."""
    eintraege = [e for w in liste for gruppe in (*w["klassen"].values(), w.get("gesamt") or [], w["meldungen"],
                                                  w.get("startliste") or []) for e in gruppe]
    vereine = {e["verein"] for e in eintraege if not e["team"] and e["verein"]}
    nach_schluessel = {}
    for v in vereine:
        nach_schluessel.setdefault(vereins_schluessel(v), set()).add(v)
    for e in eintraege:
        if not e["team"] or e["verein"] in vereine:
            continue
        s = vereins_schluessel(e["verein"])
        passend = nach_schluessel.get(s) or {v for k, vs in nach_schluessel.items() if k.startswith(s + " ") for v in vs}
        if len(passend) == 1:
            e["verein"] = next(iter(passend))


ZUSATZ = re.compile(r"^(.*?)\s*\[([^\]]+)\]$")


def person(name1, zweite, team_block):
    """Name, Verein und Mannschaftsmitglieder eines Eintrags (Mitglieder durch ';' getrennt = Mannschaft).
    Ein Zusatz in eckigen Klammern ("Muster-Weiß Sina [GK]") kommt in ein eigenes Feld – die Melde- und
    Startlisten führen ihn nicht, sonst fände die Namenssuche die Person dort nicht."""
    team = team_block or ";" in zweite
    m = ZUSATZ.match(name1 or "")
    if m and m.group(1):
        p = person(m.group(1), zweite, team_block)
        p["zusatz"] = m.group(2).strip()
        return p
    if team:
        verein = name1
        for _ in range(2):   # "StG Wetterau 2 - mJU18" -> "StG Wetterau 2" -> "StG Wetterau"
            verein = TEAM_ZUSATZ.sub("", verein).rstrip(" -–")
        return {"name": name1, "verein": verein or name1, "mitglieder": zweite, "team": True}
    return {"name": name1, "verein": zweite, "mitglieder": "", "team": False}


def klassen_name(code):
    m = re.match(r"^([MW])(K?)(J?)U(\d+)$", code)
    if m:
        g = "Männliche" if m.group(1) == "M" else "Weibliche"
        return "%s %s U%s" % (g, "Kinder" if m.group(2) else "Jugend", m.group(4))
    m = re.match(r"^([MW])(\d+)$", code)
    if m:
        return ("Jugend %s" if int(m.group(2)) < 30 else "Senioren %s") % code
    return {"M": "Männer", "W": "Frauen", "X": "Männer & Frauen"}.get(code, code)


def klassen_sortierung(code):
    """Männer/Frauen, Senioren, dann Jugend absteigend (U20 … U8), Sonstiges zuletzt."""
    g = 0 if code.startswith("M") else 1
    if code in ("M", "W"):
        return (0, 0, g)
    m = re.match(r"^[MW]K?J?U(\d+)$", code) or re.match(r"^[MW](\d+)$", code)
    if m:
        n = int(m.group(1))
        if n >= 30:
            return (1, n, g)
        # Einzeljahrgänge (M13, W12) gehören zur nächsthöheren U-Klasse: U14, M13, M12, U12 …
        return (2, -(n + 0.5) if re.match(r"^[MW]\d+$", code) else -n, g)
    return (3, 0, g)


def disziplin_und_runde(name, klassen_namen):
    """'Weitsprung M, MJU20, MJU18 Vor/Endkampf' -> ('Weitsprung', 'Vor/Endkampf')"""
    runde = ""
    m = RUNDE.search(name)
    if m:
        runde = m.group(1)
        name = name[:m.start()]
    woerter = name.split()
    for i in range(1, len(woerter)):
        rest = " ".join(woerter[i:])
        if CODE.match(woerter[i].rstrip(",")) or any(rest.startswith(k) for k in klassen_namen):
            return " ".join(woerter[:i]), runde
    return name.strip(), runde


def offiziell_seit(info):
    """'08.03.2026 14:10 Resultate Offiziell 14:04:23' -> ISO-Zeitpunkt oder None"""
    m = re.search(r"\bOffiziell\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", info)
    d = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", info)
    if not m or not d:
        return None
    t = datetime(int(d.group(3)), int(d.group(2)), int(d.group(1)),
                 int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), tzinfo=ZEITZONE)
    return t.isoformat()


def uhrzeit_minuten(z):
    """'9:30' -> 570 – Uhrzeiten als Zahl vergleichen, nicht als Text ('9:30' < '10:00'); ohne Uhrzeit ans Ende"""
    m = re.match(r"(\d{1,2}):(\d{2})", z or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else 24 * 60


def leistung_zahl(s):
    """'2:03,93' -> 123.93, '6,22' -> 6.22, '2.337 Pkt.' -> 2337, sonst None"""
    # nur die erste Zahl (mit : , .) – Zusätze wie "Pkt." oder "m" samt ihrem Punkt stören dann nicht
    m = re.search(r"\d[\d:,.]*\d|\d", s or "")
    s = m.group(0) if m else ""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):   # Punkte mit Tausenderpunkt: '5.123' -> 5123
        s = s.replace(".", "")
    s = s.replace(",", ".")
    if not re.search(r"\d", s):
        return None
    try:
        teile = [float(x) for x in s.split(":")]
    except ValueError:
        return None
    wert = 0.0
    for t in teile:
        wert = wert * 60 + t
    return wert


def platz_text(rang):
    """Platz, der keine Zahl ist (aW = außer Wertung, DNS, DQ …), als Text behalten – sonst stünde nur "–" da.
    Enthält er Ziffern ("1."), ist das kein Kürzel, sondern ein Lesefehler: dann nicht übernehmen, damit die
    Plausibilitätsprüfung "ohne Platzierungen" anschlägt."""
    return {"platz": rang} if rang and not re.search(r"\d", rang) else {}


# ---------------------------------------------------------------- Ergebnisliste
def wind_der_laeufe(block):
    """'Wind: I:-1,5, II:+0,3, m/s' -> {'I': '-1,5', 'II': '+0,3'}; 'Wind: -2,7 m/s' -> {'': '-2,7'}"""
    m = re.search(r'class="rightwind">(.*?)</div>', block, re.S)
    w = text(m.group(1)) if m else ""
    laeufe = dict(re.findall(r"\b([IVXL]+):\s*([+-]?\d+,\d)", w))
    if laeufe:
        return laeufe
    einzeln = re.search(r"Wind:\s*([+-]?\d+,\d)", w)
    return {"": einzeln.group(1)} if einzeln else {}


def seite_pruefen(seite):
    """Wartungs- oder Fehlerseiten kommen teils mit HTTP 200. Ohne Listenkopf ist es keine Ergebnisliste: Fehler melden,
    dann bleibt der letzte Stand stehen – sonst verschwänden die Ergebnisse und Medaillen dieser Liste."""
    if 'class="listheader"' not in seite:
        raise ValueError("keine Ergebnisliste (Störung oder Umbau der DLV-Seite?)")
    return seite


FINALRUNDE = re.compile(r"finale$|^endlauf$|^endkampf$", re.I)


def vorrunden_erkennen(liste):
    """Gibt es zum selben Wettbewerb ein Finale (z. B. "Zeitläufe" + "AB-Finale", "Vorkampf" + "Endkampf"), vergibt nur
    das Finale Medaillen. "Zeitläufe" ohne Finale zählen weiter."""
    finale = lambda w: bool(FINALRUNDE.search(w["runde"] or "")) and not VORLAUF.search(w["runde"])
    mit_finale = {w["haupt"] for w in liste if finale(w)}
    for w in liste:
        if w["haupt"] in mit_finale and not finale(w):
            w["vorlauf"] = True


def parse_ergebnisse(seite, disziplin=""):
    info = text((re.search(r'class="listheader">.*?<div style="font-weight: normal;">(.*?)</div>', seite, re.S) or [None, ""])[1])
    bloecke = []
    teile = re.split(r'<div class="runblock ', seite)[1:]
    # Wind je Lauf aus dem Gesamtergebnis (Klassenblöcke haben ihn oft nicht)
    rundenwind = next((wind_der_laeufe(t) for t in teile if t.startswith("roundblock")), {})
    for teil in teile:
        art = teil.split('"', 1)[0]
        team = ist_team(teil, disziplin)
        blockwind = wind_der_laeufe(teil) or rundenwind
        eintraege = []
        for e in teil.split('<div class="entryline"')[1:]:
            rang = firstline(e, "col-1")
            p = person(firstline(e, "col-2"), secondline(e, "col-2"), team)
            # Wind: bei Sprüngen unter der Weite "(-1,2)", bei Läufen über die Laufnummer ("1./II")
            wind = re.search(r"\(([+-]?\d+,\d)\)", secondline(e, "col-4"))
            if wind:
                wind = wind.group(1)
            elif blockwind:
                lauf = firstline(e, "col-6").split("/")[-1].strip()
                wind = blockwind.get(lauf) or blockwind.get("")
            eintraege.append({
                "rang": int(rang) if rang.isdigit() else None,
                **platz_text(rang),
                **({"zusatz": p["zusatz"]} if p.get("zusatz") else {}),
                "name": p["name"],
                "verein": p["verein"],
                "mitglieder": p["mitglieder"],
                "lv": firstline(e, "col-3"),
                "jg": secondline(e, "col-3"),
                "ergebnis": firstline(e, "col-4", 0),
                # bei Mehrkampf-Disziplinen stehen dort Punkte statt der Klasse -> nur echte Klassenkürzel
                "klasse": nur_code(firstline(e, "col-4", 1)),
                "team": p["team"],
            })
            if wind:
                eintraege[-1]["wind"] = wind
        m = re.search(r"\bc-(\S+)", art)
        bloecke.append({
            "art": "gesamt" if "roundblock" in art else ("klasse" if "classblock" in art else "lauf"),
            "klasse": m.group(1) if m else None,
            "eintraege": eintraege,
        })
    return info, bloecke


def ergebnisse_aufbereiten(bloecke):
    """-> (Ergebnis je Altersklasse, Gesamtergebnis oder None)"""
    gesamt = next((b["eintraege"] for b in bloecke if b["art"] == "gesamt"), [])
    klassen = {b["klasse"]: b["eintraege"] for b in bloecke if b["art"] == "klasse" and b["klasse"]}
    codes = []
    for e in gesamt:
        if e["klasse"] and e["klasse"] not in codes:
            codes.append(e["klasse"])
    if not klassen and gesamt:
        if len(codes) <= 1:
            klassen = {(codes[0] if codes else "?"): gesamt}
        else:  # keine Klassenblöcke: Klassenplätze aus dem Gesamtergebnis ableiten
            for c in codes:
                rest, platz, vorher, n = [], 0, None, 0
                for e in gesamt:
                    if e["klasse"] != c:
                        continue
                    e = dict(e)
                    if e["rang"] is not None:
                        n += 1
                        if e["rang"] != vorher:
                            platz = n
                        vorher = e["rang"]
                        e["rang"] = platz
                    rest.append(e)
                klassen[c] = rest
    mehrere = len([k for k, v in klassen.items() if v]) > 1
    return klassen, (gesamt if mehrere else None)


# ---------------------------------------------------------------- Mehrkampf
def parse_mehrkampf(seite):
    """Mehrkampf-Ergebnisliste -> (Kopfzeile, [(Listen-ID, Kürzel) der Einzeldisziplinen], [Einträge])"""
    info = text((re.search(r'class="listheader">.*?<div style="font-weight: normal;">(.*?)</div>', seite, re.S) or [None, ""])[1])
    kopf = re.search(r'class="blockheader">(.*?)<div class="entryline"', seite, re.S)
    kopf = kopf.group(1) if kopf else seite[:seite.find('<div class="col-last">', seite.find('class="blockheader"'))]
    teile = [(lid, text(k)) for lid, k in
             re.findall(r'<div class="col-subev">\s*<div>\s*<a href="/Competitions/CurrentList/(\d+)/\d+">(.*?)</a>', kopf, re.S)]
    i = seite.find('<div class="multiblock')
    j = seite.find("Mannschaftswertung", i)
    teil = seite[i:j if j > 0 else len(seite)] if i >= 0 else ""
    eintraege = []
    for e in teil.split('<div class="entryline"')[1:]:
        rang = firstline(e, "col-1")
        einzeln = []
        for wert, pkt in re.findall(r'<div class="col-subev">\s*<div>(.*?)</div>.*?<div class="thirdline">(.*?)</div>', e, re.S):
            einzeln.append((text(wert) + " " + text(pkt)).strip())
        punkte = firstline(e, "col-4")
        p = person(firstline(e, "col-2"), secondline(e, "col-2"), False)
        eintraege.append({
            "rang": int(rang) if rang.isdigit() else None,
            **platz_text(rang),
            **({"zusatz": p["zusatz"]} if p.get("zusatz") else {}),
            "name": p["name"],
            "verein": p["verein"],
            "mitglieder": "",
            "lv": firstline(e, "col-3"),
            "jg": secondline(e, "col-3"),
            "ergebnis": (punkte + " Pkt.") if re.search(r"\d", punkte) else punkte,
            "klasse": "",
            "team": False,
            "einzeln": einzeln,
        })
    return info, teile, eintraege


# ---------------------------------------------------------------- Startliste
def parse_startliste(seite, disziplin):
    """Startliste -> (Spaltenname 'Bahn'/'Pos.', [Einträge mit Lauf und Bahn])"""
    kopf, liste = "", []
    for block in seite.split('<div class="startlistblock"')[1:]:
        lauf = text((re.search(r'class="leftname">(.*?)</div>', block, re.S) or [None, ""])[1])
        k = re.search(r'class="blockheader">\s*<div class="col-1">\s*<div>(.*?)</div>', block, re.S)
        kopf = kopf or (text(k.group(1)) if k else "")
        team = ist_team(block, disziplin)
        for e in block.split('<div class="entryline"')[1:]:
            p = person(firstline(e, "col-2"), secondline(e, "col-2"), team)
            liste.append({
                **({"zusatz": p["zusatz"]} if p.get("zusatz") else {}),
                "lauf": lauf,
                "bahn": firstline(e, "col-1"),
                "bib": secondline(e, "col-1"),
                "name": p["name"],
                "verein": p["verein"],
                "mitglieder": p["mitglieder"],
                "lv": firstline(e, "col-3"),
                "jg": secondline(e, "col-3"),
                "meldewert": firstline(e, "col-4"),
                "klasse": nur_code(firstline(e, "col-5")),
                "team": p["team"],
            })
    return kopf, liste


def klassen_ergaenzen(startliste, meldungen):
    """Fehlt in der Startliste die Klasse, kommt sie aus der Meldeliste (über Startnummer, sonst Name und Verein);
    hat der Wettbewerb nur eine Klasse, gilt diese. Sonst würde der Wettbewerb bei "Meldungen" verschwinden."""
    if all(e["klasse"] for e in startliste):
        return startliste
    nach_bib = {m["bib"]: m["klasse"] for m in meldungen if m["bib"] and m["klasse"]}
    nach_name = {(m["name"], m["verein"]): m["klasse"] for m in meldungen if m["klasse"]}
    einzige = {m["klasse"] for m in meldungen if m["klasse"]}
    einzige = einzige.pop() if len(einzige) == 1 else ""
    for e in startliste:
        if not e["klasse"]:
            e["klasse"] = nach_bib.get(e["bib"]) or nach_name.get((e["name"], e["verein"])) or einzige
    return startliste


# ---------------------------------------------------------------- Meldeliste
def parse_meldungen(seite, disziplin):
    teil = seite.split('<div class="registerblock"', 1)
    if len(teil) < 2:
        return []
    teil = teil[1]
    team = ist_team(teil, disziplin)
    liste = []
    for e in teil.split('<div class="entryline"')[1:]:
        p = person(firstline(e, "col-2"), secondline(e, "col-2"), team)
        liste.append({
            **({"zusatz": p["zusatz"]} if p.get("zusatz") else {}),
            "bib": firstline(e, "col-1"),
            "name": p["name"],
            "verein": p["verein"],
            "mitglieder": p["mitglieder"],
            "lv": firstline(e, "col-3"),
            "jg": secondline(e, "col-3"),
            "meldewert": firstline(e, "col-4"),
            "klasse": nur_code(firstline(e, "col-5", 0)),
            "team": p["team"],
        })
    # nach Meldewert sortieren (Lauf: kleiner besser, Sprung/Wurf: größer besser), bei Gleichstand nach Startnummer
    hoeher = bool(HOEHER_BESSER.search(disziplin))

    def schluessel(e):
        w = leistung_zahl(e["meldewert"])
        bib = int(e["bib"]) if e["bib"].isdigit() else 10 ** 9
        if w is None:
            return (1, 0, bib, e["name"])
        return (0, -w if hoeher else w, bib, e["name"])

    liste.sort(key=schluessel)
    return liste


# ---------------------------------------------------------------- Ausblenden
# Wer auf der Seite nicht stehen möchte (Secret AUSBLENDEN): Name, Jahrgang, Startnummer und Meldeleistung verschwinden aus
# allen Listen, auch aus dem Zwischenstand. Verein, Platz und Ergebnis bleiben, sonst stimmten Reihenfolge und
# Medaillenspiegel nicht. Die Namen nie ausgeben – die Protokolle der Workflows sind öffentlich.
AUSGEBLENDET = "Name ausgeblendet"
JAHRGANG = re.compile(r"\b(?:19|20)\d{2}\b")


def namen_schluessel(name):
    """'Müller-Weiß, Anna' = 'anna mueller weiss': Reihenfolge, Groß/Klein, Umlaute, Akzente und Satzzeichen egal"""
    s = unicodedata.normalize("NFC", name or "").casefold()
    for umlaut, ersatz in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        s = s.replace(umlaut, ersatz)
    s = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))
    return tuple(sorted(re.findall(r"[^\W\d_]+", s)))


def ausblenden_lesen(zeilen):
    """'Anna Müller-Weiß' oder bei Namensgleichheit 'Anna Müller-Weiß 2012' je Zeile (# = Kommentar)
    -> [(Zeilennummer, Namensschlüssel, Jahrgang oder "")]"""
    personen = []
    for nr, zeile in enumerate((zeilen or "").replace("\r", "").split("\n"), 1):
        zeile = zeile.split("#")[0]
        jahrgang = JAHRGANG.search(zeile)
        if namen_schluessel(zeile):
            personen.append((nr, namen_schluessel(zeile), jahrgang.group(0) if jahrgang else ""))
    return personen


def ausblenden(liste, personen):
    """Macht die Personen in allen Listen unkenntlich, auch als Mitglied einer Staffel. Liefert {Zeilennummer: Treffer}."""
    treffer = {nr: 0 for nr, _, _ in personen}

    def gemeint(name, jg):
        schluessel = namen_schluessel(name)
        for nr, gesucht, jahrgang in personen:
            if schluessel == gesucht and (not jahrgang or not jg or jahrgang == jg):   # Jahrgang unbekannt: lieber ausblenden
                treffer[nr] += 1
                return True
        return False

    def mitglied(m):   # " Muster, Max (2012)"
        jg = JAHRGANG.search(m)
        return re.match(r"\s*", m).group(0) + AUSGEBLENDET if gemeint(m, jg.group(0) if jg else "") else m

    for w in liste if personen else ():
        for gruppe in (*w["klassen"].values(), w.get("gesamt") or [], w["meldungen"], w.get("startliste") or []):
            for e in gruppe:
                if e["team"]:
                    e["mitglieder"] = ";".join(map(mitglied, e["mitglieder"].split(";")))
                elif gemeint(e["name"], e["jg"]):
                    e.update(name=AUSGEBLENDET, ausgeblendet=True, **{k: "" for k in ("jg", "bib", "meldewert") if k in e})
                    e.pop("zusatz", None)
    return treffer


# ---------------------------------------------------------------- Ablauf
# Status im Zeitplan (wie auf ergebnisse.leichtathletik.de angezeigt)
STATUS_TEXT = {"None": "Angesetzt", "RoundSet": "Meldeliste", "Protest": "Prüfung", "StartlistSetting": "Meldeliste",
               "StartlistSet": "Meldeliste", "StartlistOfficial": "Startliste", "InProgress": "Live!", "Finished": "Beendet",
               "ResultsOfficial": "Offiziell", "CertificatePrinted": "Offiziell", "MultiSet": "Angesetzt"}


def status_text(roh):
    """'rd-CertificatePrinted' -> 'Offiziell' (Mehrkampf-Werte wie 'MultiOfficial' sinngemäß)"""
    teile = (roh or "").split()
    roh = re.sub(r"^rd-", "", teile[0] if teile else "None")
    if roh in STATUS_TEXT:
        return STATUS_TEXT[roh]
    for teil, txt in (("Official", "Offiziell"), ("Progress", "Live!"), ("Finished", "Beendet"), ("Startlist", "Startliste")):
        if teil in roh:
            return txt
    return "Angesetzt"

# Bei jeder Änderung am Datenformat (Parser) hochzählen: dann werden alle Listen sofort neu geholt, statt bis zu
# 30 Minuten alte und neue Form gemischt zu zeigen (die "offiziell"-Zeitpunkte aus dem Zwischenstand bleiben erhalten).
FORMAT = 2

# Wann eine Liste spätestens neu geholt wird (Sekunden). Listen mit geändertem Status im Zeitplan sofort.
NEU_HOLEN_LAUFEND = 600    # laufende Wettbewerbe und Meldelisten
NEU_HOLEN_FERTIG = 1800    # seit über 30 Minuten offizielle Wettbewerbe


def medaillenspiegel(liste, jetzt, wertung="verein"):
    """Wie auf der Seite: je Wettbewerb und Altersklasse ein Satz, ohne Vorläufe und Mehrkampf-Einzeldisziplinen,
    nur freigegebene Ergebnisse (5 Minuten nach offiziell). wertung: 'verein' oder 'lv' (Landesverband).
    Liefert [(Verein bzw. LV, G, S, B)] sortiert."""
    tabelle = {}
    for w in liste:
        if w["vorlauf"] or w.get("teilVon") or not w["offiziell"]:
            continue
        if jetzt - datetime.fromisoformat(w["offiziell"]).timestamp() < 300:
            continue
        for eintraege in w["klassen"].values():
            for e in eintraege:
                if e["rang"] in (1, 2, 3):
                    z = tabelle.setdefault((e["lv"] if wertung == "lv" else e["verein"]) or "(unbekannt)", [0, 0, 0])
                    z[e["rang"] - 1] += 1
    return sorted(((v, *z) for v, z in tabelle.items()), key=lambda x: (-x[1], -x[2], -x[3], deutsch(x[0])))


def info_nachrichten(titel, liste, modus, grund, zustand, zustand_neu, jetzt, wertung="verein"):
    """Info-Nachrichten für Discord: Live gestartet, erste Ergebnisse, Tag/Wettkampf fertig – jeweils nur einmal."""
    # '02. Dez 2026 Hallen-Schüler-Mehrkampf des DSC 1898 - Dresden' -> 'Hallen-Schüler-Mehrkampf des DSC 1898'
    name = re.sub(r"\s+-\s+(?:(?!\s-\s).)+$", "", re.sub(r"^.*?\b\d{4}\s+", "", titel)).strip() or titel
    heute = datetime.fromtimestamp(jetzt, ZEITZONE).date().isoformat()
    vorher = zustand.get("modus")
    nachrichten = []

    def zusammenfassung():
        n_wb = sum(1 for w in liste if any(w["klassen"].values()))
        n_erg = sum(len(v) for w in liste for v in w["klassen"].values())
        spiegel = medaillenspiegel(liste, jetzt, wertung)
        zeilen = ["%d Wettbewerbe mit Ergebnissen, %d Ergebniszeilen." % (n_wb, n_erg)]
        if spiegel:
            zeilen.append("\n**Medaillenspiegel%s:**" % (" (Landesverbände)" if wertung == "lv" else ""))
            for i, (v, g, si, b) in enumerate(spiegel[:3], 1):
                zeilen.append("%d. %s – %d × Gold, %d × Silber, %d × Bronze" % (i, v, g, si, b))
        return "\n".join(zeilen)

    heute_offiziell = any(w.get("offiziell") and datetime.fromisoformat(w["offiziell"]).astimezone(ZEITZONE).date().isoformat() == heute
                          for w in liste)
    if modus == "live" and vorher and vorher != "live" and not heute_offiziell:
        heutige = sorted((w["zeit"] for w in liste if w.get("datum") == heute and w.get("zeit")), key=uhrzeit_minuten)
        nachrichten.append(("info", "%s: jetzt live" % name,
                            "Die Seite wird ab jetzt etwa alle 1–2 Minuten aktualisiert." +
                            (" Erster Wettbewerb heute: %s Uhr." % heutige[0] if heutige else "")))
    # Zeitpunkte als Datum vergleichen, nicht als Text (die Angaben haben teils verschiedene Zeitzonen)
    zeit = lambda w: datetime.fromisoformat(w["offiziell"])
    # nur Ergebnisse, die heute offiziell wurden – sonst meldet der stündliche Reserve-Start nach dem
    # Wettkampf an jedem neuen Tag wieder "erste Ergebnisse" (mit den Ergebnissen von gestern)
    frei_heute = [w for w in liste if w["offiziell"] and any(w["klassen"].values())
                  and jetzt - zeit(w).timestamp() >= 300 and zeit(w).astimezone(ZEITZONE).date().isoformat() == heute]
    if frei_heute and modus != "fertig" and zustand.get("erste_ergebnisse") != heute and vorher:
        erste = min(frei_heute, key=zeit)
        nachrichten.append(("info", "%s: erste Ergebnisse online" % name,
                            "Als Erstes: %s." % erste["name"]))
        zustand_neu["erste_ergebnisse"] = heute
    else:
        # allererster Lauf (kein Zwischenstand): heutige Ergebnisse gelten als schon gemeldet, frühere nicht
        zustand_neu["erste_ergebnisse"] = zustand.get("erste_ergebnisse") or (heute if frei_heute and not vorher else None)
    if modus == "fertig" and vorher and vorher != "fertig":
        nachrichten.append(("ok", "%s: Wettkampf beendet" % name, zusammenfassung() + "\n\nDie automatische Aktualisierung endet."))
    elif modus == "ruhe" and vorher == "live" and grund == "heute alles offiziell":
        nachrichten.append(("ok", "%s: Wettkampftag beendet" % name, zusammenfassung()))
    zustand_neu["modus"] = modus
    return nachrichten


def pruefung(liste):
    """Plausibilitätsprüfung – findet typische Folgen eines Umbaus der DLV-Seiten. Liefert eine Liste von Warnungen."""
    warnungen = []
    namen = lambda ws: ", ".join(w["name"] for w in ws[:4]) + (" …" if len(ws) > 4 else "")
    fehler = [w for w in liste if w.get("fehler")]
    if fehler:
        warnungen.append("%d Liste(n) nicht lesbar: %s" % (len(fehler), namen(fehler)))
    leer = [w for w in liste if w.get("status") == "Offiziell" and not any(w["klassen"].values())]
    if leer:
        warnungen.append("%d offizielle Liste(n) ohne erkannte Ergebnisse: %s" % (len(leer), namen(leer)))
    # nur auffällig, wenn es Einträge ganz ohne Platz gibt – "aW" (außer Wertung), "DNS" usw. sind in Ordnung
    ohne_platz = [w for w in liste if w.get("status") == "Offiziell" and any(w["klassen"].values())
                  and not any(e["rang"] for v in w["klassen"].values() for e in v)
                  and not all(e.get("platz") for v in w["klassen"].values() for e in v)]
    if ohne_platz:
        warnungen.append("%d offizielle Liste(n) ohne Platzierungen: %s" % (len(ohne_platz), namen(ohne_platz)))
    ohne_name = sum(1 for w in liste for e in [x for v in w["klassen"].values() for x in v] + w["meldungen"] if not e["name"])
    if ohne_name:
        warnungen.append("%d Einträge ohne Namen" % ohne_name)
    return warnungen


def termin(info, jahr):
    """'08.03.2026 14:10 …' oder 'Riege 3 (29.11. 11:25, …)' -> (Datum, Startzeit als Zeitstempel oder None)"""
    d = re.search(r"(\d{2})\.(\d{2})\.(\d{4})?,?\s*(?:(\d{1,2}):(\d{2}))?", info or "")
    if not d:
        return None, None
    try:
        tag = datetime(int(d.group(3) or jahr), int(d.group(2)), int(d.group(1)))
    except ValueError:
        return None, None
    start = None
    if d.group(4):
        start = tag.replace(hour=int(d.group(4)), minute=int(d.group(5)), tzinfo=ZEITZONE).timestamp()
    return tag.date(), start


# Wettbewerbe, die so lange nach ihrer geplanten Startzeit noch keine Ergebnisse haben, gelten als ausgefallen –
# sie sollen die Schleife nicht festhalten. Listen MIT Ergebnissen bleiben offen, bis sie offiziell sind (manche
# Wettkämpfe geben abends alles gesammelt frei; deren Medaillen sollen nicht verloren gehen).
# Das gilt nur, solange sich beim Wettkampf nichts mehr tut (nichts live, seit 1 Std. nichts neu offiziell) –
# bei großer Verspätung bleibt die Seite also live.
HAENGT_NACH = 3 * 3600


def startzeit(w, jahr):
    """Geplante Startzeit (Zeitstempel) aus der Kopfzeile, sonst aus Datum und Uhrzeit des Zeitplans."""
    _, start = termin(w.get("info"), jahr)
    if start is None and w.get("datum") and re.fullmatch(r"\d{1,2}:\d{2}", w.get("zeit") or ""):
        h, m = w["zeit"].split(":")
        start = datetime.fromisoformat(w["datum"]).replace(hour=int(h), minute=int(m), tzinfo=ZEITZONE).timestamp()
    return start


def erledigt(w, jetzt, jahr, ruhig):
    """offiziell – oder (wenn sich nichts mehr tut) seit HAENGT_NACH nach der Startzeit ohne Ergebnisse (ausgefallen)"""
    if w.get("offiziell"):
        return True
    if not ruhig:
        return False
    start = startzeit(w, jahr)
    if start is None or jetzt < start + HAENGT_NACH:
        return False
    ohne_ergebnis = not any(w.get("klassen", {}).values())
    return ohne_ergebnis and w.get("status") in ("Angesetzt", "Meldeliste", "Startliste", "Beendet", None, "")


# So lange nach dem letzten Wettkampftag schaut der stündliche Reserve-Start noch nach Listen, die noch nicht
# offiziell sind (danach gibt er auf). Siehe komplett().
NACHSEHEN_TAGE = 2


def wettkampftage(liste, jahr):
    """Tage, an denen laut Kopfzeile (sonst laut Zeitplan) etwas stattfindet"""
    tage = [termin(w.get("info"), jahr)[0] or (datetime.fromisoformat(w["datum"]).date() if w.get("datum") else None)
            for w in liste]
    return [t for t in tage if t]


# So viele Tage nach dem letzten Wettkampftag bleiben die Teilnehmerdaten höchstens auf der Seite (steht auch in
# datenschutz.html). Danach stellt der stündliche Reserve-Start auf "Kein Wettkampf" um (Workflow, Job "beenden").
ZEIGEN_TAGE = 14


def ablauf(liste, jahr, seit=""):
    """Tag (ISO), ab dem auf "Kein Wettkampf" umgestellt wird, "" ohne Termine. Wurde ein älterer Wettkampf erst später
    eingestellt (seit), zählen die Tage ab dann – sonst verschwände er sofort wieder."""
    tage = wettkampftage(liste, jahr)
    if not tage:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", seit or ""):
        tage.append(date.fromisoformat(seit))
    return (max(tage) + timedelta(days=ZEIGEN_TAGE)).isoformat()


def komplett(liste, jetzt, jahr=None):
    """Ist nichts mehr zu erwarten? Alles offiziell oder ausgefallen (ohne Ergebnisse) – oder der Wettkampf ist
    schon NACHSEHEN_TAGE vorbei. Nur dann endet auch der stündliche Reserve-Start sofort (Workflow, Job "vorab")."""
    heute = datetime.fromtimestamp(jetzt, ZEITZONE).date()
    jahr = jahr or heute.year
    tage = wettkampftage(liste, jahr)
    if tage and (heute - max(tage)).days > NACHSEHEN_TAGE:
        return True
    return all(erledigt(w, jetzt, jahr, True) for w in liste)


# Ein aus dem Zeitplan gelöschtes Finale gilt nach dieser Zeit (Sekunden) als ausgefallen – nicht sofort, falls es nur
# neu angelegt wird oder der DLV kurz einen unvollständigen Zeitplan liefert.
FINALE_GELOESCHT_NACH = 300


def finale_merken(liste, jetzt, merker):
    """Merker für den Zwischenstand: {Wettbewerb: 0 = Finale steht im Zeitplan, sonst Zeitpunkt, seit dem es fehlt}"""
    mit_finale = {w["haupt"] for w in liste if FINALRUNDE.search(w["runde"] or "") and not VORLAUF.search(w["runde"])}
    neu = {h: 0 if h in mit_finale else (seit or jetzt) for h, seit in (merker or {}).items()}
    neu.update({h: 0 for h in mit_finale})
    return neu


def finale_ausgefallen(liste, jetzt, jahr, merker=None):
    """Findet ein Finale nicht statt, vergibt die letzte Runde davor (Vorlauf, Zeitläufe, Halbfinale) die Medaillen.
    Ausgefallen heißt: keine Ergebnisse, 3 Std. über der Startzeit und beim Wettkampf tut sich nichts mehr (siehe erledigt)
    – oder der letzte Wettkampftag ist vorbei. Fehlt das Finale ganz im Zeitplan, gilt das erst, wenn alles erledigt ist –
    war es vorher drin und wurde gelöscht (merker, siehe finale_merken), schon nach FINALE_GELOESCHT_NACH.
    Kommen doch noch Ergebnisse des Finales, zählen beim nächsten Lauf wieder diese."""
    tag = lambda w: termin(w.get("info"), jahr)[0] or (datetime.fromisoformat(w["datum"]).date() if w.get("datum") else None)
    heute = datetime.fromtimestamp(jetzt, ZEITZONE).date()
    tage = [t for t in map(tag, liste) if t]
    vorbei = bool(tage) and heute > max(tage)
    letzte = max((datetime.fromisoformat(w["offiziell"]).timestamp() for w in liste if w.get("offiziell")), default=0)
    ruhig = jetzt - letzte > 3600 and not any(w.get("status") == "Live!" for w in liste)
    hat = lambda w: any(w["klassen"].values())
    # auch wenn alles offiziell ist, 1 Std. abwarten (oder 3 Std. nach dem letzten Start) – ein Finale kann noch dazukommen
    starts = [st for st in (startzeit(w, jahr) for w in liste) if st]
    ende = ruhig or (bool(starts) and jetzt >= max(starts) + HAENGT_NACH)
    alles_erledigt = vorbei or (ende and all(erledigt(w, jetzt, jahr, ruhig) for w in liste))
    codes = lambda w: {c for c, v in w["klassen"].items() if v} | {e["klasse"] for e in w["meldungen"] if e["klasse"]}
    for haupt in {w["haupt"] for w in liste if w["vorlauf"]}:
        runden = [w for w in liste if w["haupt"] == haupt]
        vorrunden = [w for w in runden if w["vorlauf"] and hat(w) and not w.get("teilVon")]
        finale = [w for w in runden if not w["vorlauf"]]
        if not vorrunden:
            continue
        letzte_vorrunde = max(vorrunden, key=lambda w: startzeit(w, jahr) or 0)
        if finale:
            ausgefallen = all(not hat(w) and not w.get("fehler") and (vorbei or erledigt(w, jetzt, jahr, ruhig)) for w in finale)
        else:
            # das Finale kann anders heißen (z. B. Klassen zusammengelegt): gleiche Disziplin und Klasse suchen
            seit = (merker or {}).get(haupt)
            geloescht = bool(seit) and jetzt - seit >= FINALE_GELOESCHT_NACH \
                and all(hat(w) or erledigt(w, jetzt, jahr, ruhig) for w in runden)   # z. B. Halbfinale kommt noch
            ausgefallen = (alles_erledigt or geloescht) and not any(
                w["disziplin"] == letzte_vorrunde["disziplin"] and not w["vorlauf"] and codes(w) & codes(letzte_vorrunde) for w in liste)
        if ausgefallen:
            letzte_vorrunde["vorlauf"], letzte_vorrunde["finaleAusgefallen"] = False, True


def betriebsart(liste, jetzt, jahr=None, wartete=False):
    """live = heute ist Wettkampftag, ruhe = vorher / zwischen zwei Tagen, fertig = alles erledigt (seit 1 Std.) oder vorbei."""
    heute = datetime.fromtimestamp(jetzt, ZEITZONE).date()
    jahr = jahr or heute.year
    tage = set()
    for w in liste:
        tag, _ = termin(w.get("info"), jahr)
        if not tag and w.get("datum"):
            tag = datetime.fromisoformat(w["datum"]).date()
        if tag:
            tage.add(tag)
    if not tage:
        return "ruhe", "noch kein Zeitplan" if not liste else "keine Termine gefunden"
    letzter_tag = max(tage)
    offiziell = [datetime.fromisoformat(w["offiziell"]).timestamp() for w in liste if w.get("offiziell")]
    letzte = max(offiziell, default=0)
    ruhig = jetzt - letzte > 3600 and not any(w.get("status") == "Live!" for w in liste)
    # Nach dem letzten "offiziell" bleibt die Seite noch 1 Std. live (für Korrekturen, z. B. Disqualifikation nach
    # Protest). Ausnahme: Es wurde heute schon nur noch auf die Freigabe gewartet ("wartet auf Freigabe", siehe
    # wartete) und der letzte Start ist über 3 Std. her – dann gleich ruhe/fertig statt noch einmal "live".
    spaet = lambda starts: wartete and bool(starts) and jetzt >= max(starts) + HAENGT_NACH
    starts = [s for s in (startzeit(w, jahr) for w in liste) if s]
    if all(erledigt(w, jetzt, jahr, ruhig) for w in liste):
        if ((jetzt - letzte > 3600 or spaet(starts)) and heute >= letzter_tag) or heute > letzter_tag:
            return "fertig", "alle Wettbewerbe offiziell" + ("" if all(w.get("offiziell") for w in liste) else " oder ausgefallen")
    if heute > letzter_tag:
        return "fertig", "Wettkampf ist vorbei"
    if heute in tage:
        # nur ab 3 Std. vor dem ersten Wettbewerb des Tages, bis der Tag seit 1 Std. komplett erledigt ist
        beginn, offen, nur_freigabe, letzte_heute, starts_heute = None, False, True, 0, []
        for w in liste:
            tag, _ = termin(w.get("info"), jahr)
            if (tag.isoformat() if tag else w.get("datum")) != heute.isoformat():
                continue
            start = startzeit(w, jahr)
            if start:
                beginn = start if beginn is None else min(beginn, start)
                starts_heute.append(start)
            if w.get("offiziell"):
                letzte_heute = max(letzte_heute, datetime.fromisoformat(w["offiziell"]).timestamp())
            if not erledigt(w, jetzt, jahr, ruhig):
                offen = True
                # wartet nur noch auf "offiziell": Ergebnisse da, Start 3 Std. her, beim Wettkampf tut sich nichts mehr
                if not (ruhig and start and jetzt >= start + HAENGT_NACH and any(w.get("klassen", {}).values())
                        and w.get("status") != "Live!"):
                    nur_freigabe = False
        if beginn is not None and jetzt < beginn - 3 * 3600:
            return "ruhe", "heute ab %s Uhr live" % datetime.fromtimestamp(beginn - 3 * 3600, ZEITZONE).strftime("%H:%M")
        if not offen and (jetzt - letzte_heute > 3600 or spaet(starts_heute)):
            return "ruhe", "heute alles offiziell"
        if offen and nur_freigabe:
            # Listen haben Ergebnisse, sind aber nicht offiziell (z. B. abends gesammelt freigegeben): nicht mehr alle
            # 45 s, sondern alle 30 Min. nachsehen – danach holt der stündliche Reserve-Start sie noch ab
            return "ruhe", "wartet auf Freigabe"
        return "live", "heute ist Wettkampftag"
    return "ruhe", "nächster Wettkampftag: %s" % min(t for t in tage if t > heute).strftime("%d.%m.%Y")


def betriebsart_mit_merker(liste, jetzt, jahr, merker):
    """betriebsart() mit dem Merker aus dem Zwischenstand: an welchem Tag zuletzt "wartet auf Freigabe" galt.
    Liefert (modus, grund, neuer Merker)."""
    heute = datetime.fromtimestamp(jetzt, ZEITZONE).date().isoformat()
    wartete = merker == heute
    modus, grund = betriebsart(liste, jetzt, jahr, wartete)
    return modus, grund, heute if (wartete or grund == "wartet auf Freigabe") else None


KEIN_WETTKAMPF = ("", "-", "kein", "keiner", "aus")


def kein_wettkampf(ordner, modus_datei, zustand_datei=None):
    """ERGEBNIS_URL leer: Seite zeigt "kein Wettkampf", Betriebsart "aus" (Schleife endet, keine Nachrichten).
    Der Zwischenstand des letzten Wettkampfs wird gelöscht: Er enthält Teilnehmerdaten und wird nicht mehr gebraucht."""
    if zustand_datei and os.path.exists(zustand_datei):
        os.remove(zustand_datei)
    jetzt_iso = datetime.fromtimestamp(int(time.time()), ZEITZONE).isoformat(timespec="seconds")
    os.makedirs(ordner, exist_ok=True)
    daten = {"wettkampf": "", "keinWettkampf": True, "quelle": "", "stand": jetzt_iso, "klassen": [], "wettbewerbe": []}
    with open(os.path.join(ordner, "ergebnisse.json"), "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(ordner, "version.json"), "w", encoding="utf-8") as f:
        json.dump({"version": "kein-wettkampf", "stand": jetzt_iso, "geprueft": jetzt_iso, "modus": "aus", "wid": "",
                   "komplett": True}, f)
    if modus_datei:
        with open(modus_datei, "w", encoding="utf-8") as f:
            json.dump({"modus": "aus", "grund": "kein Wettkampf eingestellt", "warnungen": [], "melden": False,
                       "nachrichten": []}, f, ensure_ascii=False)
    print("Kein Wettkampf eingestellt – die Seite zeigt einen Hinweis.")
    print("Betriebsart: aus (kein Wettkampf eingestellt)")


def zeitplan_unvollstaendig(alt, ids, mehrkaempfe):
    """Fehlt gegenüber dem letzten Lauf (alt = dessen Listen) auffällig viel? Mindestens 5 und mehr als 30 % der Listen –
    oder alle Mehrkämpfe (ohne sie bekämen deren Einzeldisziplinen Medaillen). Liefert die Zahl der fehlenden Listen oder 0.
    Einzelne gelöschte Wettbewerbe (z. B. ein ausgefallenes Finale) sind normal."""
    fehlen = [i for i in alt if i not in ids]
    if len(fehlen) >= 5 and len(fehlen) > 0.3 * len(alt):
        return len(fehlen)
    if fehlen and not mehrkaempfe and any("teilIds" in a for a in alt.values()):
        return len(fehlen)
    return 0


# So lange nach dem letzten guten Lauf bleibt bei unvollständigem Zeitplan der alte Stand stehen (Sekunden); danach gilt
# die Änderung als gewollt (z. B. Wettkampf beim DLV neu angelegt). In "ruhe" länger, weil nur alle 30 Min. nachgesehen wird.
UNVOLLSTAENDIG_WARTEN = {"ruhe": 3600}
UNVOLLSTAENDIG_WARTEN_SONST = 1200


def main(eingabe, ordner, zustand_datei=None, modus_datei=None, wertung="verein", seit="", ohne=""):
    wertung = "lv" if wertung == "lv" else "verein"   # 'club' (wie CONFIG.mode in index.html) = 'verein'
    if (eingabe or "").strip().lower() in KEIN_WETTKAMPF:
        return kein_wettkampf(ordner, modus_datei, zustand_datei)
    m = re.search(r"(\d{4,})/?$", eingabe.strip()) or re.search(r"/(\d{4,})(?:/|$)", eingabe)
    if not m:
        sys.exit("Wettkampf-ID nicht erkannt: " + eingabe)
    wid = m.group(1)
    jetzt = time.time()

    zustand = {}
    if zustand_datei and os.path.exists(zustand_datei):
        try:
            with open(zustand_datei, encoding="utf-8") as f:
                zustand = json.load(f)
        except ValueError:
            zustand = {}
    if zustand.get("wid") != wid:
        zustand = {}
    listen_alt = zustand.get("listen", {})
    personen = ausblenden_lesen(ohne)   # im Zwischenstand sind sie schon ausgeblendet -> bei Änderungen alles neu holen
    ohne = hashlib.sha1(repr(personen).encode("utf-8")).hexdigest()[:12] if personen else ""
    ohne_neu = ohne != zustand.get("ohne", "")

    zeitplan = hole("%s/Competitions/Details/%s" % (BASIS, wid))
    titel = text((re.search(r'<h1[^>]*>\s*<div style="flex: 1;">(.*?)</div>', zeitplan, re.S) or [None, ""])[1])
    # Mehrtägige Wettkämpfe: der Zeitplan hat je Tag einen Reiter (.../Details/<ID>/1, /2 …) und zeigt ohne Angabe
    # nur einen Tag – also alle Tagesseiten holen und zusammenführen
    # (den Tag, den die Seite ohne Angabe zeigt – im Menü "selected" –, nicht doppelt holen)
    tage = sorted(set(re.findall(r'href="?/Competitions/Details/%s/(\d+)"?>' % wid, zeitplan)), key=int)
    if len(tage) > 1:
        gezeigt = re.search(r'class="button selected"><a href="?/Competitions/Details/%s/(\d+)"?>' % wid, zeitplan)
        gezeigt = gezeigt.group(1) if gezeigt else None
        zeitplan = "\n".join(zeitplan if n == gezeigt else hole("%s/Competitions/Details/%s/%s" % (BASIS, wid, n))
                              for n in tage)
    jahr = int((re.search(r"\b(20\d{2})\b", titel) or [None, datetime.now(ZEITZONE).year])[1])

    # Klassennamen aus der Ergebnisübersicht (falls schon vorhanden; höchstens stündlich neu)
    namen = zustand.get("namen", {})
    if not namen or jetzt - zustand.get("namen_zeit", 0) > 3600:
        try:
            ov = hole("%s/Competitions/Resultoverview/%s" % (BASIS, wid))
            menue = re.search(r'id="EventMenuHeader".*?</ul>', ov, re.S)
            namen = {}
            for code, label in re.findall(r'<a href="#([^"]+)">(.*?)</a>', menue.group(0) if menue else "", re.S):
                namen[code] = text(label)
            zustand["namen_zeit"] = jetzt
        except Exception:  # noqa: BLE001
            pass

    # Mehrkämpfe (eigene Übersicht, nur wenn der Zeitplan darauf verweist)
    mehrkaempfe = []
    if "/Competitions/Multieventlist/" in zeitplan:
        try:
            mel = hole("%s/Competitions/Multieventlist/%s" % (BASIS, wid))
            for r in re.finditer(r'href=/Competitions/MultiResultList/(\d+)/\d+\s*>\s*<div class="blockround".*?'
                                 r'class="mainname">(.*?)</div>', mel, re.S):
                if any(x["id"] == r.group(1) for x in mehrkaempfe):
                    continue
                st = re.search(r'class="roundstate ([^"]*)"', mel[r.end():r.end() + 800])
                mehrkaempfe.append({"id": r.group(1), "name": text(r.group(2)), "_status": st.group(1) if st else "",
                                    "url": "%s/Competitions/MultiResultList/%s/%s" % (BASIS, r.group(1), wid)})
        except Exception as e:  # noqa: BLE001
            print("Mehrkampf-Übersicht nicht lesbar:", e)

    # Alle Runden aus dem Zeitplan (mit Status)
    runden = []
    for r in re.finditer(r'<a href=(/Competitions/CurrentList/(\d+)/\d+)>\s*<div class="blockround".*?class="roundtime">(.*?)</div>'
                         r'.*?class="mainname">(.*?)</div>.*?class="typename">(.*?)</div>', zeitplan, re.S):
        lid = r.group(2)
        if any(x["id"] == lid for x in runden):
            continue
        st = re.search(r'class="roundstate ([^"]*)"', zeitplan[r.end():r.end() + 600])
        haupt = text(r.group(4))
        runde = re.sub(r"\s*\(.*?\)\s*$", "", text(r.group(5)))
        runden.append({"id": lid, "zeit": text(r.group(3)), "haupt": haupt,
                       "name": (haupt + " " + runde).strip(), "url": BASIS + r.group(1),
                       "_status": st.group(1) if st else ""})

    verschwunden = zeitplan_unvollstaendig(listen_alt, {x["id"] for x in runden + mehrkaempfe}, mehrkaempfe) \
        if runden or mehrkaempfe else 0   # ganz leerer Zeitplan: siehe unten
    if verschwunden and jetzt - zustand.get("gelaufen", 0) < UNVOLLSTAENDIG_WARTEN.get(zustand.get("modus"), UNVOLLSTAENDIG_WARTEN_SONST):
        sys.exit("Zeitplan unvollständig: %d von %d Listen fehlen gegenüber dem letzten Lauf – der letzte Stand bleibt stehen."
                 % (verschwunden, len(listen_alt)))

    beispiel_codes = ["M", "W", "X"] + ["%s%sU%d" % (g, k, n) for g in "MW" for k in ("J", "K") for n in range(8, 24, 2)] \
        + ["%s%d" % (g, n) for g in "MW" for n in range(6, 16)]
    alle_namen = sorted(set(namen.values()) | {klassen_name(c) for c in beispiel_codes}
                        | {"Kinder %s%d" % (g, n) for g in "MW" for n in range(6, 16)}, key=len, reverse=True)
    jetzt_iso = datetime.fromtimestamp(int(jetzt), ZEITZONE).isoformat(timespec="seconds")   # wie die DLV-Zeiten: Berlin

    def offiziell(w, a):
        """Offiziell-Zeit aus der Kopfzeile; fehlt sie (z. B. Mehrkampf), zählt der erste Lauf, der 'Offiziell' sieht."""
        off = offiziell_seit(w["info"])
        if not off and re.search(r"\bOffiziell\b", w["info"] or ""):
            off = (a or {}).get("offiziell_gesehen") or jetzt_iso
        w["_offiziell_gesehen"] = off
        return off

    def muss_holen(w):
        a = listen_alt.get(w["id"])
        if not a or a.get("status") != w["_status"] or a.get("fehler") or zustand.get("format") != FORMAT or ohne_neu:
            return True
        off = offiziell_seit(a.get("info", ""))
        fertig = off and datetime.fromisoformat(off).timestamp() < jetzt - 1800
        grenze = (NEU_HOLEN_FERTIG if fertig else NEU_HOLEN_LAUFEND) - (int(w["id"]) % 5) * 60  # verteilt über mehrere Läufe
        return jetzt - a.get("geholt", 0) >= grenze

    def lade(w):
        w["disziplin"], w["runde"] = disziplin_und_runde(w["name"], alle_namen)
        w["vorlauf"] = bool(VORLAUF.search(w["runde"] or w["name"]))
        a = listen_alt.get(w["id"])
        if not muss_holen(w):
            w.update(info=a["info"], klassen=a["klassen"], gesamt=a["gesamt"], meldungen=a["meldungen"])
            if a.get("startliste"):
                w.update(startliste=a["startliste"], startlisteKopf=a.get("startlisteKopf", ""))
            w["_geholt"], w["_neu"] = a["geholt"], False
        else:
            w["_geholt"], w["_neu"] = jetzt, True
            try:
                info, bloecke = parse_ergebnisse(seite_pruefen(hole(w["url"])), w["disziplin"])
                w["info"] = info
                w["klassen"], w["gesamt"] = ergebnisse_aufbereiten(bloecke)
            except Exception as e:  # noqa: BLE001
                w.update(info=(a or {}).get("info", ""), klassen=(a or {}).get("klassen", {}), gesamt=(a or {}).get("gesamt"),
                         fehler=str(e))
            try:
                w["meldungen"] = parse_meldungen(hole("%s/Competitions/RegisterList/%s/%s" % (BASIS, w["id"], wid)), w["disziplin"])
            except Exception as e:  # noqa: BLE001
                w["meldungen"] = (a or {}).get("meldungen", [])
                w["fehler"] = str(e)
            # Startliste, sobald sie offiziell ist (Lauf, Bahn/Position)
            if status_text(w["_status"]) in ("Startliste", "Live!", "Beendet", "Prüfung", "Offiziell"):
                try:
                    w["startlisteKopf"], w["startliste"] = parse_startliste(
                        hole("%s/Competitions/StartList/%s/%s" % (BASIS, w["id"], wid)), w["disziplin"])
                    klassen_ergaenzen(w["startliste"], w["meldungen"])
                except Exception as e:  # noqa: BLE001
                    w["startlisteKopf"], w["startliste"] = (a or {}).get("startlisteKopf", ""), (a or {}).get("startliste", [])
                    w["fehler"] = str(e)
        if not w.get("startliste"):
            w.pop("startliste", None)
            w.pop("startlisteKopf", None)
        w["offiziell"] = offiziell(w, a)
        return w

    def lade_mehrkampf(w):
        a = listen_alt.get(w["id"])
        w["disziplin"], w["runde"] = disziplin_und_runde(w["name"], alle_namen)
        w["haupt"], w["vorlauf"], w["mehrkampf"] = w["name"], False, True
        codes_im_namen = [x for x in w["name"].split() if CODE.match(x)]
        code = codes_im_namen[-1] if codes_im_namen else "?"
        if not muss_holen(w) and "teile" in a:
            w.update(info=a["info"], klassen=a["klassen"], gesamt=None, meldungen=a["meldungen"], teilIds=a["teilIds"], teile=a["teile"])
            w["_geholt"], w["_neu"] = a["geholt"], False
        else:
            w["_geholt"], w["_neu"] = jetzt, True
            try:
                info, teile, eintraege = parse_mehrkampf(seite_pruefen(hole(w["url"])))
                for e in eintraege:
                    e["klasse"] = code
                w.update(info=info, klassen={code: eintraege} if eintraege else {}, gesamt=None,
                         teilIds=[t[0] for t in teile], teile=[t[1] for t in teile])
            except Exception as e:  # noqa: BLE001
                w.update(info=(a or {}).get("info", ""), klassen=(a or {}).get("klassen", {}), gesamt=None,
                         teilIds=(a or {}).get("teilIds", []), teile=(a or {}).get("teile", []), fehler=str(e))
            try:
                w["meldungen"] = parse_meldungen(hole("%s/Competitions/RegisterList/%s/%s" % (BASIS, w["id"], wid)), w["disziplin"])
            except Exception as e:  # noqa: BLE001
                w["meldungen"] = (a or {}).get("meldungen", [])
                w["fehler"] = str(e)
        w["offiziell"] = offiziell(w, a)
        return w

    with ThreadPoolExecutor(max_workers=6) as ex:
        mk = list(ex.map(lade_mehrkampf, mehrkaempfe))
        einzel = list(ex.map(lade, runden))

    # Einzeldisziplinen eines Mehrkampfs: sichtbar, aber ohne Medaillen; Meldungen einmal beim Mehrkampf
    zu = {lid: w for w in mk for lid in w.get("teilIds", [])}
    for w in einzel:
        if w["id"] in zu:
            m = zu[w["id"]]
            w["teilVon"], w["teilVonName"] = m["id"], m["disziplin"]
            # Klasse der Einzeldisziplin = Klasse des Mehrkampfs (steht in deren Liste nicht drin)
            code = ([x for x in m["name"].split() if CODE.match(x)] or ["?"])[-1]
            if list(w["klassen"]) == ["?"]:
                w["klassen"] = {code: [dict(e, klasse=code) for e in w["klassen"]["?"]]}
    for w in mk:
        zeiten = [x["zeit"] for x in einzel if x.get("teilVon") == w["id"] and x["zeit"]]
        w["zeit"] = min(zeiten, key=uhrzeit_minuten) if zeiten else ""
    liste = mk + einzel
    staffel_vereine(liste)
    vorrunden_erkennen(liste)
    treffer = ausblenden(liste, personen)

    # Meldungen nur in der ersten Runde zeigen (das Finale nach Vorläufen enthält sonst dieselben Athleten nochmal)
    for w in liste:
        w["meldungenZeigen"] = bool(w["meldungen"]) and (
            w["vorlauf"] or not any(x["vorlauf"] and x["haupt"] == w["haupt"] for x in liste))
        # für den Reiter "Zeitplan": Status und Datum
        w["status"] = status_text(w.get("_status"))
        tag, _ = termin(w["info"], jahr)
        w["datum"] = tag.isoformat() if tag else ""
    for w in mk:
        tage = [x["datum"] for x in einzel if x.get("teilVon") == w["id"] and x["datum"]]
        w["datum"] = min(tage) if tage else w["datum"]

    finale = finale_merken(liste, jetzt, zustand.get("finale"))
    finale_ausgefallen(liste, jetzt, jahr, finale)   # erst nach "meldungenZeigen" – die Meldungen bleiben bei der ersten Runde

    codes = set()
    for w in liste:
        codes.update(c for c, v in w["klassen"].items() if v)
        codes.update(e["klasse"] for e in w["meldungen"] if e["klasse"])
    klassen = [{"code": c, "name": namen.get(c) or klassen_name(c)} for c in sorted(codes, key=klassen_sortierung)]

    # Zwischenstand für den nächsten Lauf
    zustand_neu = {"wid": wid, "format": FORMAT, "ohne": ohne, "namen": namen, "namen_zeit": zustand.get("namen_zeit", 0), "finale": finale, "gelaufen": jetzt,
                   "listen": {}}
    for w in liste:
        zustand_neu["listen"][w["id"]] = {"status": w["_status"], "geholt": w["_geholt"], "fehler": bool(w.get("fehler")),
                                          "info": w["info"], "klassen": w["klassen"], "gesamt": w["gesamt"],
                                          "meldungen": w["meldungen"], "offiziell_gesehen": w["_offiziell_gesehen"]}
        if w.get("startliste"):
            zustand_neu["listen"][w["id"]].update(startliste=w["startliste"], startlisteKopf=w.get("startlisteKopf", ""))
        if w.get("mehrkampf"):
            zustand_neu["listen"][w["id"]].update(teilIds=w.get("teilIds", []), teile=w.get("teile", []))
    geholt = sum(1 for w in liste if w["_neu"])
    for w in liste:
        for k in ("_status", "_geholt", "_neu", "_offiziell_gesehen", "teilIds"):
            w.pop(k, None)

    daten = {
        "wettkampf": titel,
        "quelle": "%s/Competitions/Details/%s" % (BASIS, wid),
        "stand": None,
        "klassen": klassen,
        "wettbewerbe": liste,
    }
    # "stand" = Zeitpunkt der letzten inhaltlichen Änderung
    inhalt = json.dumps(daten, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    version = hashlib.sha1(inhalt.encode("utf-8")).hexdigest()[:16]
    daten["stand"] = zustand["stand"] if zustand.get("version") == version and zustand.get("stand") else jetzt_iso
    zustand_neu.update(version=version, stand=daten["stand"])

    # Merker "heute wurde nur noch auf die Freigabe gewartet" – bleibt für den ganzen Tag (nicht nur den nächsten Lauf),
    # sonst wäre der übernächste Lauf wieder eine Stunde "live"
    modus, grund, zustand_neu["wartete"] = betriebsart_mit_merker(liste, jetzt, jahr, zustand.get("wartete"))
    warnungen = pruefung(liste)
    # nur melden, wenn sich die Auffälligkeiten geändert haben (neu oder behoben)
    melden = sorted(warnungen) != sorted(zustand.get("warnungen", []))
    zustand_neu["warnungen"] = warnungen
    if not liste:
        # Zeitplan leer: hatte der letzte Lauf noch Wettbewerbe, ist eher die DLV-Seite gestört oder umgebaut ->
        # abbrechen, bevor etwas geschrieben wird (die veröffentlichte Seite und der Zwischenstand bleiben erhalten).
        if listen_alt:
            sys.exit("Keine Wettbewerbe im Zeitplan gefunden (der letzte Lauf hatte noch %d)." % len(listen_alt))
        # sonst ist der Wettkampf angelegt, der Zeitplan aber noch nicht veröffentlicht: kein Fehler, ruhig weiter warten
        warnungen.append("Noch keine Wettbewerbe im Zeitplan (noch nicht veröffentlicht oder Seitenaufbau geändert)")
        melden = sorted(warnungen) != sorted(zustand.get("warnungen", []))
        zustand_neu["warnungen"] = warnungen
    nachrichten = info_nachrichten(titel, liste, modus, grund, zustand, zustand_neu, jetzt, wertung)
    if verschwunden:
        nachrichten.append(("warnung", "Viele Wettbewerbe aus dem Zeitplan verschwunden",
                            "%d von %d Listen stehen beim DLV nicht mehr im Zeitplan und sind jetzt auch auf der Seite weg. "
                            "Bitte prüfen, ob das so gewollt ist." % (verschwunden, len(listen_alt))))
    os.makedirs(ordner, exist_ok=True)
    with open(os.path.join(ordner, "ergebnisse.json"), "w", encoding="utf-8") as f:
        json.dump(daten, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(ordner, "version.json"), "w", encoding="utf-8") as f:
        json.dump({"version": version, "stand": daten["stand"], "geprueft": jetzt_iso, "modus": modus, "wid": wid,
                   "komplett": modus == "fertig" and komplett(liste, jetzt, jahr), "ablauf": ablauf(liste, jahr, seit)}, f)
    if zustand_datei:
        with open(zustand_datei, "w", encoding="utf-8") as f:
            json.dump(zustand_neu, f, ensure_ascii=False, separators=(",", ":"))
    if modus_datei:
        with open(modus_datei, "w", encoding="utf-8") as f:
            json.dump({"modus": modus, "grund": grund, "warnungen": warnungen, "melden": melden,
                       "nachrichten": nachrichten}, f, ensure_ascii=False)

    n_erg = sum(len(v) for w in liste for v in w["klassen"].values())
    n_meld = sum(len(w["meldungen"]) for w in liste if w["meldungenZeigen"])
    fehler = [w["name"] for w in liste if w.get("fehler")]
    print("%s: %d Wettbewerbe (%d neu geholt), %d Meldungen, %d Ergebniszeilen, %d Fehler"
          % (titel, len(liste), geholt, n_meld, n_erg, len(fehler)))
    print("Betriebsart: %s (%s)" % (modus, grund))
    if personen and ohne_neu:   # nur Zeilennummern, keine Namen
        print("Ausblenden: " + ", ".join("Zeile %d %s" % (nr, "%d-mal gefunden" % n if n else "nicht gefunden") for nr, n in treffer.items()))
    for w in warnungen:
        print("  Warnung:", w)
    for art, t, _ in nachrichten:
        print("  Nachricht (%s): %s" % (art, t))
    for f in fehler:
        print("  Fehler bei:", f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wettkampf")
    ap.add_argument("ordner")
    ap.add_argument("--zustand")
    ap.add_argument("--modus")
    ap.add_argument("--wertung", default="verein", help="verein (= club) oder lv – nur für die Discord-Zusammenfassung")
    ap.add_argument("--seit", default="", help="Tag, an dem der Wettkampf eingestellt wurde (JJJJ-MM-TT)")
    a = ap.parse_args()
    main(a.wettkampf, a.ordner, a.zustand, a.modus, a.wertung, a.seit, os.environ.get("AUSBLENDEN", ""))
