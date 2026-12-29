#!/usr/bin/env python3
"""Einzeltests für die Logik von abholen.py (ohne Netz): Betriebsart, Discord-Nachrichten, Staffeln, Zahlen …

Aufruf:  python tests/einheiten.py
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
import abholen as a  # noqa: E402
import aufraeumen as auf  # noqa: E402
import einstellen as e  # noqa: E402
import rechtliches as r  # noqa: E402

Z = a.ZEITZONE


def lesen(pfad):
    with open(pfad, encoding="utf-8") as f:
        return f.read()


def zeit(tag, h, m=0, monat=3):
    return datetime(2026, monat, tag, h, m, tzinfo=Z).timestamp()


def wb(i, uhr, off=None, status="Offiziell", ergebnis=True, tag=8):
    """Wettbewerb wie in ergebnisse.json (nur die Felder, die die Betriebsart braucht)"""
    return {"id": str(i), "name": "WB %s" % i,
            "info": "%02d.03.2026 %s Resultate%s" % (tag, uhr, " Offiziell " + off if off else ""),
            "offiziell": datetime(2026, 3, tag, *map(int, off.split(":")), tzinfo=Z).isoformat() if off else None,
            "status": status, "klassen": {"M": [{"rang": 1}]} if ergebnis else {},
            "datum": "2026-03-%02d" % tag, "zeit": uhr}


class Betriebsart(unittest.TestCase):
    def modus(self, liste, *wann):
        return a.betriebsart(liste, zeit(*wann), 2026)[0]

    def test_normaler_tag(self):
        liste = [wb(1, "10:00", "10:30"), wb(2, "12:00", "12:40")]
        self.assertEqual(self.modus(liste, 8, 6), "ruhe")      # mehr als 3 Std. vor Beginn
        self.assertEqual(self.modus(liste, 8, 7, 30), "live")
        self.assertEqual(self.modus(liste, 8, 13, 30), "live")  # noch keine Stunde seit dem letzten "offiziell"
        self.assertEqual(self.modus(liste, 8, 13, 41), "fertig")

    def test_liste_wird_nie_offiziell(self):
        # ausgefallener Wettbewerb: fertig, sobald er 3 Std. über der Zeit ist und sich nichts mehr tut
        liste = [wb(1, "10:00", "10:30"), wb(2, "12:00", "12:40"), wb(3, "14:00", None, "Angesetzt", False)]
        self.assertEqual(self.modus(liste, 8, 16, 59), "live")
        self.assertEqual(self.modus(liste, 8, 17, 1), "fertig")
        self.assertEqual(a.betriebsart(liste, zeit(8, 17, 1), 2026)[1], "alle Wettbewerbe offiziell oder ausgefallen")

    def test_verspaetung_bleibt_live(self):
        # Wettbewerb 3 Std. über der Zeit, aber vor 30 Min. wurde noch etwas offiziell -> live bleiben
        liste = [wb(1, "10:00", "16:30"), wb(2, "12:00", None, "Startliste", False)]
        self.assertEqual(self.modus(liste, 8, 17, 0), "live")
        self.assertEqual(self.modus(liste, 8, 17, 31), "fertig")

    def test_live_liste_haengt(self):
        liste = [wb(1, "10:00", "10:30"), wb(2, "11:00", None, "Live!", True)]
        self.assertEqual(self.modus(liste, 8, 23, 59), "live")
        self.assertEqual(self.modus(liste, 9, 0, 1), "fertig")   # am Tag danach ist Schluss

    def test_zwei_tage(self):
        liste = [wb(1, "10:00", "10:30"), wb(2, "10:00", None, "Angesetzt", False, tag=9)]
        self.assertEqual(a.betriebsart(liste, zeit(8, 12), 2026), ("ruhe", "heute alles offiziell"))
        self.assertEqual(self.modus(liste, 9, 5), "ruhe")
        self.assertEqual(self.modus(liste, 9, 8), "live")

    def test_vor_dem_wettkampf_naechster_tag(self):
        liste = [wb(1, "10:00", None, "Meldeliste", False, tag=9)]
        self.assertEqual(a.betriebsart(liste, zeit(7, 12), 2026), ("ruhe", "nächster Wettkampftag: 09.03.2026"))

    def test_ohne_zeitplan(self):
        self.assertEqual(a.betriebsart([], zeit(8, 12), 2026), ("ruhe", "noch kein Zeitplan"))

    def test_beendet_mit_ergebnissen_bleibt_offen(self):
        # abends gesammelt freigegeben: die Liste darf nicht als ausgefallen gelten
        liste = [wb(1, "10:00", "10:30"), wb(2, "17:00", None, "Beendet", True)]
        self.assertEqual(self.modus(liste, 8, 19, 59), "live")
        # 3 Std. nach dem Start wird nur noch auf "offiziell" gewartet: alle 30 Min. statt alle 45 s
        self.assertEqual(a.betriebsart(liste, zeit(8, 20, 1), 2026), ("ruhe", "wartet auf Freigabe"))
        self.assertEqual(self.modus(liste, 8, 23, 30), "ruhe")
        self.assertEqual(self.modus(liste, 9, 0, 30), "fertig")             # Schleife endet nach dem Wettkampftag …
        self.assertFalse(a.komplett(liste, zeit(9, 0, 30), 2026))           # … der stündliche Start sieht aber nach
        self.assertFalse(a.komplett(liste, zeit(10, 23), 2026))
        self.assertTrue(a.komplett(liste, zeit(11, 0, 30), 2026))           # nach 2 Tagen gibt er auf
        self.assertTrue(a.komplett([wb(1, "10:00", "10:30"), wb(2, "17:00", "23:30")], zeit(9, 0, 30), 2026))

    def test_spaete_freigabe_kein_erneutes_live(self):
        # Start 17:00, Ergebnisse da, offiziell erst 23:30 -> danach nicht noch eine Stunde "live"
        vorher = [wb(1, "10:00", "10:30"), wb(2, "17:00", None, "Beendet", True)]
        nachher = [wb(1, "10:00", "10:30"), wb(2, "17:00", "23:30")]
        zwei_tage = nachher + [wb(3, "10:00", None, "Meldeliste", False, tag=9)]
        # Abfolge der Läufe wie im Betrieb, mit dem Merker aus dem Zwischenstand
        merker = None
        for liste, wann, soll in [(vorher, zeit(8, 20, 1), ("ruhe", "wartet auf Freigabe")),
                                  (vorher, zeit(8, 22, 0), ("ruhe", "wartet auf Freigabe")),
                                  (zwei_tage, zeit(8, 23, 36), ("ruhe", "heute alles offiziell")),
                                  (zwei_tage, zeit(8, 23, 50), ("ruhe", "heute alles offiziell"))]:   # bleibt ruhe
            modus, grund, merker = a.betriebsart_mit_merker(liste, wann, 2026, merker)
            self.assertEqual((modus, grund), soll)
        _, _, merker = a.betriebsart_mit_merker(vorher, zeit(8, 20, 1), 2026, None)
        self.assertEqual(a.betriebsart_mit_merker(nachher, zeit(8, 23, 36), 2026, merker)[0], "fertig")
        # am nächsten Tag gilt der Merker nicht mehr
        self.assertEqual(a.betriebsart(zwei_tage, zeit(9, 8), 2026, wartete=False)[0], "live")

    def test_verschobener_zeitplan_behaelt_korrekturstunde(self):
        # letzter Start 15:00, letzte Freigabe 18:30 – ohne vorheriges Warten: noch 1 Std. live (Protest, Korrektur)
        liste = [wb(1, "10:00", "10:30"), wb(2, "15:00", "18:30")]
        modus, grund, merker = a.betriebsart_mit_merker(liste, zeit(8, 18, 31), 2026, None)
        self.assertEqual((modus, merker), ("live", None))
        self.assertFalse(a.komplett(liste, zeit(8, 18, 31), 2026) and modus == "fertig")
        self.assertEqual(self.modus(liste, 8, 19, 31), "fertig")
        # normaler Tag: nach dem letzten "offiziell" (12:40) noch 1 Std. live für Korrekturen
        normal = [wb(1, "10:00", "10:30"), wb(2, "12:00", "12:40")]
        self.assertEqual(self.modus(normal, 8, 13, 30), "live")

    def test_beendet_ohne_ergebnisse_gilt_als_ausgefallen(self):
        liste = [wb(1, "10:00", "10:30"), wb(2, "12:00", None, "Beendet", False)]
        self.assertEqual(self.modus(liste, 8, 15, 1), "fertig")
        self.assertTrue(a.komplett(liste, zeit(8, 15, 1), 2026))


class Nachrichten(unittest.TestCase):
    def nachrichten(self, liste, modus, vorher, erste, wann, grund=""):
        zn = {}
        n = a.info_nachrichten("06. Dez 2026 Testfest - Ort", liste, modus, grund,
                               {"modus": vorher, "erste_ergebnisse": erste} if vorher else {}, zn, wann)
        return [t for _, t, _ in n], zn

    def test_erste_ergebnisse_einmal_je_tag(self):
        liste = [{"name": "Weit M11", "offiziell": "2026-12-06T10:05:00+01:00", "klassen": {"M11": [1]}, "datum": "2026-12-06"}]
        wann = datetime(2026, 12, 6, 11, tzinfo=Z).timestamp()
        self.assertEqual(self.nachrichten(liste, "live", "live", None, wann)[0], ["Testfest: erste Ergebnisse online"])
        self.assertEqual(self.nachrichten(liste, "live", "live", "2026-12-06", wann)[0], [])
        # nach dem Wettkampf (Reserve-Start am nächsten Tag): nichts
        morgen = datetime(2026, 12, 7, 3, tzinfo=Z).timestamp()
        self.assertEqual(self.nachrichten(liste, "fertig", "fertig", "2026-12-06", morgen)[0], [])
        self.assertEqual(self.nachrichten(liste, "ruhe", "ruhe", "2026-12-06", morgen)[0], [])

    def test_zeitzonen_als_datum_vergleichen(self):
        liste = [{"name": "A", "offiziell": "2026-12-06T09:45:00+00:00", "klassen": {"M": [1]}},   # 10:45 Berlin
                 {"name": "B", "offiziell": "2026-12-06T10:30:00+01:00", "klassen": {"M": [1]}}]
        n = a.info_nachrichten("x", liste, "live", "", {"modus": "live"}, {}, datetime(2026, 12, 6, 12, tzinfo=Z).timestamp())
        self.assertEqual(n[0][2], "Als Erstes: B.")

    def test_erster_lauf_mit_ergebnissen_von_gestern(self):
        liste = [{"name": "gestern", "offiziell": "2026-12-05T10:00:00+01:00", "klassen": {"M": [1]}}]
        _, zn = self.nachrichten(liste, "live", None, None, datetime(2026, 12, 6, 9, tzinfo=Z).timestamp())
        self.assertIsNone(zn["erste_ergebnisse"])   # heute darf noch gemeldet werden

    def test_jetzt_live_nur_vor_dem_ersten_offiziell(self):
        liste = [{"name": "A", "offiziell": None, "klassen": {}, "datum": "2026-12-06", "zeit": "10:00"}]
        wann = datetime(2026, 12, 6, 7, 30, tzinfo=Z).timestamp()
        self.assertEqual(self.nachrichten(liste, "live", "ruhe", None, wann)[0], ["Testfest: jetzt live"])
        liste[0].update(offiziell="2026-12-06T10:30:00+01:00", klassen={"M": [1]})
        spaet = datetime(2026, 12, 6, 23, 36, tzinfo=Z).timestamp()
        self.assertNotIn("Testfest: jetzt live", self.nachrichten(liste, "live", "ruhe", "2026-12-06", spaet)[0])

    def test_wettkampf_beendet_einmal(self):
        self.assertEqual(self.nachrichten([], "fertig", "live", None, zeit(8, 20))[0], ["Testfest: Wettkampf beendet"])
        self.assertEqual(self.nachrichten([], "fertig", "fertig", None, zeit(8, 21))[0], [])


class Personen(unittest.TestCase):
    def test_zusatz_in_eckigen_klammern(self):
        p = a.person("Muster-Weiß Sina [GK]", "Eintracht Frankfurt e.V.", False)
        self.assertEqual((p["name"], p["zusatz"], p["verein"]), ("Muster-Weiß Sina", "GK", "Eintracht Frankfurt e.V."))
        self.assertNotIn("zusatz", a.person("Muster Till", "DSC", False))

    def test_ausser_wertung(self):
        self.assertEqual(a.platz_text("aW"), {"platz": "aW"})
        self.assertEqual(a.platz_text("3"), {})
        nur_aw = [{"name": "400m H", "status": "Offiziell", "klassen": {"M": [{"rang": None, "platz": "aW", "name": "X"}]}, "meldungen": []}]
        self.assertEqual(a.pruefung(nur_aw), [])
        kaputt = [{"name": "400m H", "status": "Offiziell", "klassen": {"M": [{"rang": None, "name": "X"}]}, "meldungen": []}]
        self.assertEqual(len(a.pruefung(kaputt)), 1)
        # Plätze plötzlich als "1." -> kein Kürzel, sondern Lesefehler: muss auffallen
        self.assertEqual(a.platz_text("1."), {})
        punkt = [{"name": "100m", "status": "Offiziell", "klassen": {"M": [{"rang": None, **a.platz_text(p), "name": "X"}
                                                                          for p in ("1.", "2.", "3.")]}, "meldungen": []}]
        self.assertEqual(len(a.pruefung(punkt)), 1)
        self.assertEqual(a.platz_text("DNS"), {"platz": "DNS"})


    def test_staffel_zusatz(self):
        verein = lambda n: a.person(n, "A; B; C; D", False)["verein"]
        self.assertEqual(verein("LSV Pirna II"), "LSV Pirna")
        self.assertEqual(verein("LSV Pirna 2"), "LSV Pirna")
        self.assertEqual(verein("Eintracht Frankfurt WU20 I"), "Eintracht Frankfurt")
        self.assertEqual(verein("StG Wetterau 2 - mJU18"), "StG Wetterau")
        self.assertEqual(verein("VfL Pirna-Copitz 07"), "VfL Pirna-Copitz 07")
        self.assertEqual(verein("Dresdner SC 1898"), "Dresdner SC 1898")
        self.assertEqual(verein("Post SV"), "Post SV")
        self.assertEqual(verein("StG Hünfeld-Baunatal-Friedrichstein-1"), "StG Hünfeld-Baunatal-Friedrichstein")
        self.assertEqual(verein("SV Fortschritt Pirna e. V."), "SV Fortschritt Pirna e. V.")
        self.assertEqual(verein("SV Fortschritt Pirna e. V. II"), "SV Fortschritt Pirna e. V.")
        self.assertEqual(verein("SG Blau-Weiß"), "SG Blau-Weiß")

    def test_staffel_dem_verein_der_einzelstarter_zuordnen(self):
        e = lambda n, v, team: {"name": n, "verein": v, "team": team}
        eintraege = [e("A", "Eintracht Frankfurt e.V.", False), e("Eintracht Frankfurt WU20 I", "Eintracht Frankfurt", True),
                     e("B", "SC Hessen Dreieich", False), e("C", "SC Neubrandenburg", False), e("SC", "SC", True),
                     e("D", "LSV Pirna", False), e("LSV Pirna II", "LSV Pirna", True)]
        a.staffel_vereine([{"klassen": {"M": eintraege}, "meldungen": []}])
        self.assertEqual([x["verein"] for x in eintraege if x["team"]], ["Eintracht Frankfurt e.V.", "SC", "LSV Pirna"])

    def test_einzelstarter_und_team_je_eintrag(self):
        self.assertEqual(a.person("Muster Till", "Dresdner SC 1898", False),
                         {"name": "Muster Till", "verein": "Dresdner SC 1898", "mitglieder": "", "team": False})
        self.assertTrue(a.person("LSV Pirna", "A; B", False)["team"])

    def test_kopfzeile_unbekannt_heisst_einzelstarter(self):
        self.assertFalse(a.ist_team('<div class="blockheader">ganz anders</div><div class="entryline">'))
        self.assertTrue(a.ist_team("", "4x100m Staffel"))


class Hilfen(unittest.TestCase):
    def test_leistung_zahl(self):
        self.assertEqual(a.leistung_zahl("1.234"), 1234)
        self.assertEqual(a.leistung_zahl("5123"), 5123)
        self.assertEqual(a.leistung_zahl("12.34"), 12.34)
        self.assertEqual(a.leistung_zahl("6,22"), 6.22)
        self.assertEqual(a.leistung_zahl("2:03,93"), 123.93)
        self.assertIsNone(a.leistung_zahl("o.Z."))
        self.assertEqual(a.leistung_zahl("2.337 Pkt."), 2337)
        self.assertEqual(a.leistung_zahl("1162"), 1162)
        self.assertEqual(a.leistung_zahl("6,22 m"), 6.22)
        self.assertEqual(a.leistung_zahl("10,5 s"), 10.5)

    def test_status_text(self):
        self.assertEqual(a.status_text(" "), "Angesetzt")
        self.assertEqual(a.status_text(None), "Angesetzt")
        self.assertEqual(a.status_text("rd-CertificatePrinted"), "Offiziell")
        self.assertEqual(a.status_text("rd-MultiOfficial"), "Offiziell")

    def test_deutsche_sortierung_bei_gleichstand(self):
        liste = [{"vorlauf": False, "offiziell": "2026-03-08T10:00:00+01:00",
                  "klassen": {"M": [{"rang": 1, "verein": v, "lv": ""}]}} for v in ("Zwickau", "aachen", "Ölwerk", "Oberhausen")]
        self.assertEqual([x[0] for x in a.medaillenspiegel(liste, zeit(8, 12))], ["aachen", "Oberhausen", "Ölwerk", "Zwickau"])

    def test_uhrzeit_minuten(self):
        self.assertLess(a.uhrzeit_minuten("9:30"), a.uhrzeit_minuten("10:00"))
        self.assertEqual(a.uhrzeit_minuten(""), 24 * 60)

    def test_klassen_ergaenzen(self):
        start = [{"bib": "5", "name": "A", "verein": "V", "klasse": ""}, {"bib": "", "name": "B", "verein": "W", "klasse": ""},
                 {"bib": "9", "name": "C", "verein": "X", "klasse": ""}]
        meld = [{"bib": "5", "name": "A", "verein": "V", "klasse": "M13"}, {"bib": "7", "name": "B", "verein": "W", "klasse": "W13"}]
        self.assertEqual([e["klasse"] for e in a.klassen_ergaenzen(start, meld)], ["M13", "W13", ""])
        einzig = [{"bib": "1", "name": "D", "verein": "Y", "klasse": ""}]
        self.assertEqual(a.klassen_ergaenzen(einzig, [{"bib": "", "name": "E", "verein": "Z", "klasse": "M"}])[0]["klasse"], "M")


class Mehrkampf(unittest.TestCase):
    def test_zusatz_im_namen(self):
        zeile = ('<div class="entryline"> <div class="col-1"><div class="firstline">1</div></div>'
                 '<div class="col-2"><div class="firstline">Muster Max [GK]</div><div class="secondline">DSC</div></div>'
                 '<div class="col-3"><div class="firstline">SN</div><div class="secondline">2012</div></div>'
                 '<div class="col-4"><div class="firstline">1.234</div></div></div>')
        _, _, eintraege = a.parse_mehrkampf('<div class="multiblock">' + zeile)
        self.assertEqual((eintraege[0]["name"], eintraege[0]["zusatz"]), ("Muster Max", "GK"))


class MehrereTage(unittest.TestCase):
    """Der DLV-Zeitplan hat je Tag einen Reiter – alle Tage müssen gelesen werden."""
    def test_alle_tage(self):
        B = a.BASIS + "/Competitions/"
        kopf = '<h1><div style="flex: 1;">06. - 07. Jun 2026 Testfest - Ort</div></h1>'
        reiter = '<li><a href="/Competitions/Details/77777/1">Tag 1</a></li><li><a href="/Competitions/Details/77777/2">Tag 2</a></li>'
        runde = lambda lid, uhr, name: ('<a href=/Competitions/CurrentList/%s/77777> <div class="blockround"> <div class="roundtime"> %s </div>'
                                         ' <div class="mainname">%s</div> <div class="typename">Finale</div> </div></a>') % (lid, uhr, name)
        seiten = {B + "Details/77777": kopf + reiter + runde("1", "10:00", "100m M"),
                  B + "Details/77777/1": kopf + reiter + runde("1", "10:00", "100m M"),
                  B + "Details/77777/2": kopf + reiter + runde("2", "11:00", "200m W")}
        echt = a.hole
        a.hole = lambda url, versuche=3: seiten.get(url, "")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                a.main("77777", tmp)
                d = json.loads(lesen(os.path.join(tmp, "ergebnisse.json")))
        finally:
            a.hole = echt
        self.assertEqual(sorted(w["name"] for w in d["wettbewerbe"]), ["100m M Finale", "200m W Finale"])
        # der Tag, den die Seite ohne Angabe zeigt ("selected"), wird nicht doppelt geholt
        seiten[B + "Details/77777"] = kopf + reiter.replace('<li><a href="/Competitions/Details/77777/1"',
                                                            '<li class="button selected"><a href="/Competitions/Details/77777/1"') + runde("1", "10:00", "100m M")
        geholt = []
        a.hole = lambda url, versuche=3: geholt.append(url) or seiten.get(url, "")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                a.main("77777", tmp)
                d = json.loads(lesen(os.path.join(tmp, "ergebnisse.json")))
        finally:
            a.hole = echt
        self.assertNotIn(B + "Details/77777/1", geholt)
        self.assertEqual(len(d["wettbewerbe"]), 2)


class Formatnummer(unittest.TestCase):
    def test_neues_format_holt_alles_neu(self):
        B = a.BASIS + "/Competitions/"
        seiten = {B + "Details/55555": '<h1><div style="flex: 1;">06. Jun 2026 Testfest - Ort</div></h1>'
                  '<a href=/Competitions/CurrentList/1/55555> <div class="blockround"> <div class="roundtime"> 10:00 </div>'
                  ' <div class="mainname">100m M</div> <div class="typename">Finale</div> </div></a>'}
        geholt = []
        echt = a.hole
        seiten[B + "CurrentList/1/55555"] = '<div class="listheader"></div>'
        a.hole = lambda url, versuche=3: geholt.append(url) or seiten.get(url, "")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                zustand = os.path.join(tmp, "zustand.json")
                a.main("55555", tmp, zustand)
                liste = B + "CurrentList/1/55555"
                geholt.clear()
                a.main("55555", tmp, zustand)
                self.assertNotIn(liste, geholt)          # gleiches Format: Liste ist aktuell, nicht neu holen
                z = json.loads(lesen(zustand))
                z["format"] = a.FORMAT - 1
                with open(zustand, "w", encoding="utf-8") as f:
                    json.dump(z, f)
                geholt.clear()
                a.main("55555", tmp, zustand)
                self.assertIn(liste, geholt)             # altes Format: sofort neu holen
        finally:
            a.hole = echt


class Vorrunden(unittest.TestCase):
    def test_zeitlaeufe_mit_finale_ohne_medaillen(self):
        w = lambda haupt, runde, vorlauf=False: {"haupt": haupt, "runde": runde, "vorlauf": vorlauf}
        liste = [w("200m M", "Zeitläufe"), w("200m M", "AB-Finale"), w("60m M", "Zeitläufe"), w("60m W", "Halbfinale", True),
                 w("60m W", "Finale"), w("Weit M", "Vorkampf"), w("Weit M", "Endkampf"), w("Weit W", "Vor/Endkampf"),
                 w("Hoch W", "")]
        a.vorrunden_erkennen(liste)
        self.assertEqual([x["vorlauf"] for x in liste], [True, False, False, True, False, True, False, False, False])

    def ausfall(self, runden, wann, merker=None):
        """runden: (haupt, runde, tag, uhr, offiziell, hat Ergebnisse, vorlauf) -> Runden, die Medaillen vergeben"""
        liste = []
        for i, (haupt, runde, tag, uhr, off, erg, vor) in enumerate(runden):
            w = wb(i, uhr, off, "Offiziell" if off else "Startliste", erg, tag)
            disziplin, codes = haupt.split(" ", 1)
            w.update(haupt=haupt, runde=runde, vorlauf=vor, disziplin=disziplin, meldungen=[{"klasse": c} for c in codes.split(", ")],
                     klassen={c: [{"rang": 1}] for c in codes.split(", ")} if erg else {})
            liste.append(w)
        a.finale_ausgefallen(liste, wann, 2026, merker)
        return [w["runde"] for w in liste if not w["vorlauf"] and any(w["klassen"].values())]

    def test_finale_faellt_aus(self):
        V, H = ("60m M", "Vorläufe", 8, "10:00", "10:30", True, True), ("60m M", "Halbfinale", 8, "11:00", "11:20", True, True)
        F = ("60m M", "Finale", 8, "12:00", None, False, False)
        self.assertEqual(self.ausfall([V, F], zeit(8, 11, 45)), [])                 # Finale steht noch bevor
        self.assertEqual(self.ausfall([V, F], zeit(8, 14, 59)), [])                 # nur verspätet?
        self.assertEqual(self.ausfall([V, F], zeit(8, 15, 1)), ["Vorläufe"])        # ausgefallen
        self.assertEqual(self.ausfall([V, H, F], zeit(8, 15, 1)), ["Halbfinale"])   # nur die letzte Runde davor
        andere = ("Weit W", "Vor/Endkampf", 8, "13:00", "14:40", True, False)
        self.assertEqual(self.ausfall([V, F, andere], zeit(8, 15, 1)), ["Vor/Endkampf"])   # Betrieb läuft noch: abwarten
        self.assertEqual(self.ausfall([V, F[:4] + ("12:20", True, False)], zeit(8, 15, 1)), ["Finale"])   # hat stattgefunden
        self.assertEqual(self.ausfall([V, F[:4] + (None, True, False)], zeit(8, 15, 1)), ["Finale"])      # nur nicht offiziell
        morgen = F[:2] + (9,) + F[3:]
        self.assertEqual(self.ausfall([V, morgen], zeit(8, 20)), [])                # Finale erst am zweiten Tag
        self.assertEqual(self.ausfall([V, morgen], zeit(10, 0, 5)), ["Vorläufe"])

    def test_finale_geloescht(self):
        V, H = ("60m M", "Vorläufe", 8, "10:00", "10:30", True, True), ("60m M", "Halbfinale", 8, "11:00", None, False, True)
        offen = ("Weit W", "Vor/Endkampf", 8, "15:00", None, False, False)
        seit = {"60m M": zeit(8, 10, 40)}
        self.assertEqual(self.ausfall([V, offen], zeit(8, 10, 44), seit), [])             # erst 4 Min. weg
        self.assertEqual(self.ausfall([V, offen], zeit(8, 10, 45), seit), ["Vorläufe"])   # trotz laufendem Betrieb
        self.assertEqual(self.ausfall([V, H, offen], zeit(8, 10, 50), seit), [])          # Halbfinale kommt noch
        self.assertEqual(self.ausfall([V, offen], zeit(8, 10, 50), {"60m M": 0}), [])
        # Merker: steht im Zeitplan -> gelöscht -> bleibt beim ersten Zeitpunkt -> wieder angelegt
        w = lambda *r: [{"haupt": "60m M", "runde": x} for x in r]
        m = a.finale_merken(w("Vorläufe", "Finale"), 100, None)
        self.assertEqual(m, {"60m M": 0})
        m = a.finale_merken(w("Vorläufe"), 200, m)
        self.assertEqual(a.finale_merken(w("Vorläufe"), 300, m), {"60m M": 200})
        self.assertEqual(a.finale_merken(w("Vorläufe", "Finale"), 400, m), {"60m M": 0})
        self.assertEqual(a.finale_merken(w("Vorläufe"), 100, None), {})

    def test_finale_fehlt_im_zeitplan(self):
        V = ("60m M", "Vorläufe", 8, "10:00", "10:30", True, True)
        offen = ("Weit W", "Vor/Endkampf", 8, "15:00", None, False, False)
        self.assertEqual(self.ausfall([V], zeit(8, 11, 0)), [])
        self.assertEqual(self.ausfall([V, offen], zeit(8, 13, 0)), [])              # es stehen noch Wettbewerbe aus
        self.assertEqual(self.ausfall([V], zeit(8, 12, 0)), ["Vorläufe"])
        # spät freigegeben (die Schleife endet dann sofort): muss im selben Lauf zählen
        self.assertEqual(self.ausfall([V[:4] + ("18:00", True, True)], zeit(8, 18, 1)), ["Vorläufe"])
        # Finale heißt anders (Klassen zusammengelegt): nicht doppelt werten
        self.assertEqual(self.ausfall([V, ("60m M, MJU20", "Finale", 8, "11:00", "11:10", True, False)], zeit(8, 13)), ["Finale"])

    def test_stoerseite_ist_keine_ergebnisliste(self):
        with self.assertRaises(ValueError):
            a.seite_pruefen("<html><body>Wartungsarbeiten</body></html>")


class UnvollstaendigerZeitplan(unittest.TestCase):
    def test_grenzen(self):
        alt = {str(i): {} for i in range(20)}
        ids = lambda n: {str(i) for i in range(n)}
        self.assertEqual(a.zeitplan_unvollstaendig(alt, ids(20), []), 0)
        self.assertEqual(a.zeitplan_unvollstaendig(alt, ids(18), []), 0)      # zwei Finals gelöscht: normal
        self.assertEqual(a.zeitplan_unvollstaendig(alt, ids(10), []), 10)
        self.assertEqual(a.zeitplan_unvollstaendig({"1": {}, "2": {}}, {"1"}, []), 0)   # kleiner Wettkampf
        mk = dict(alt, m={"teilIds": ["1"]})
        self.assertEqual(a.zeitplan_unvollstaendig(mk, ids(20), []), 1)       # Mehrkampf-Übersicht nicht lesbar
        self.assertEqual(a.zeitplan_unvollstaendig(alt, ids(20), []), 0)

    def test_alter_stand_bleibt_dann_uebernehmen(self):
        zeile = lambda i: ('<a href=/Competitions/CurrentList/%d/55555> <div class="blockround"> <div class="roundtime"> 10:00 </div>'
                           ' <div class="mainname">Lauf%d M</div> <div class="typename">Finale</div> </div></a>') % (i, i)
        anzahl, uhr = [10], [zeit(8, 12)]
        seite = lambda url, versuche=3: ('<h1><div style="flex: 1;">08. Mrz 2026 Testfest - Ort</div></h1>' +
                                         "".join(zeile(i) for i in range(1, anzahl[0] + 1))) if "/Details/" in url else '<div class="listheader"></div>'
        echt, echt_zeit = a.hole, a.time.time
        a.hole, a.time.time = seite, lambda: uhr[0]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                z, m = os.path.join(tmp, "z.json"), os.path.join(tmp, "m.json")
                zahl = lambda: len(json.loads(lesen(os.path.join(tmp, "ergebnisse.json")))["wettbewerbe"])
                a.main("55555", tmp, z, m)
                anzahl[0] = 4
                uhr[0] += 120
                with self.assertRaises(SystemExit):
                    a.main("55555", tmp, z, m)
                self.assertEqual(zahl(), 10)
                uhr[0] += 3600   # bleibt es dabei, ist es gewollt: übernehmen und einmal melden
                a.main("55555", tmp, z, m)
                self.assertEqual(zahl(), 4)
                self.assertEqual([n[0] for n in json.loads(lesen(m))["nachrichten"]].count("warnung"), 1)
                a.main("55555", tmp, z, m)
                self.assertEqual([n[0] for n in json.loads(lesen(m))["nachrichten"]].count("warnung"), 0)
        finally:
            a.hole, a.time.time = echt, echt_zeit


class KeinWettkampf(unittest.TestCase):
    def test_leere_url(self):
        echt = a.hole
        a.hole = lambda url, versuche=3: self.fail("ohne Wettkampf darf nichts beim DLV abgefragt werden")
        try:
            for eingabe in ("", "  ", "keiner"):
                with tempfile.TemporaryDirectory() as tmp:
                    with open(os.path.join(tmp, "zustand.json"), "w", encoding="utf-8") as f:
                        f.write('{"wid": "1", "listen": {}}')
                    a.main(eingabe, os.path.join(tmp, "site"), os.path.join(tmp, "zustand.json"), os.path.join(tmp, "modus.json"))
                    m = json.loads(lesen(os.path.join(tmp, "modus.json")))
                    v = json.loads(lesen(os.path.join(tmp, "site", "version.json")))
                    d = json.loads(lesen(os.path.join(tmp, "site", "ergebnisse.json")))
                    self.assertEqual((m["modus"], m["melden"], m["nachrichten"]), ("aus", False, []))
                    self.assertEqual((v["modus"], v["wid"], v["komplett"]), ("aus", "", True))
                    self.assertTrue(d["keinWettkampf"])
                    self.assertFalse(os.path.exists(os.path.join(tmp, "zustand.json")))   # Teilnehmerdaten des letzten Wettkampfs sind weg
        finally:
            a.hole = echt


class Ausblenden(unittest.TestCase):
    """Personen, die nicht erscheinen möchten (Secret AUSBLENDEN)"""
    @staticmethod
    def eintrag(name, jg="2012", **mehr):
        return {"rang": 1, "name": name, "verein": "SV Test", "mitglieder": "", "lv": "SN", "jg": jg, "bib": "17", "meldewert": "8,40",
                "ergebnis": "8,31", "klasse": "M13", "team": False, **mehr}

    def test_schreibweisen(self):
        gleich = ["Müller-Weiß Änne", "Änne Müller-Weiß", "MÜLLER-WEISS, Aenne", "mueller weiss änne", "Mu\u0308ller-Weiß A\u0308nne"]
        self.assertEqual(len({a.namen_schluessel(n) for n in gleich}), 1)
        self.assertEqual(a.namen_schluessel("René Šmíd"), a.namen_schluessel("Smid Rene"))
        for anders in ("Müller Änne", "Müller-Weiß", "Müller-Weiß Anne", ""):
            self.assertNotEqual(a.namen_schluessel(anders), a.namen_schluessel(gleich[0]))

    def test_zeilen(self):
        self.assertEqual(a.ausblenden_lesen("Max Muster\r\n\r\n# Notiz\nMuster, Eva (2012)  # Mail vom 3.5.\n2013\n"),
                         [(1, ("max", "muster"), ""), (4, ("eva", "muster"), "2012")])
        self.assertEqual((a.ausblenden_lesen(""), a.ausblenden_lesen(None)), ([], []))

    def test_alle_listen(self):
        E = self.eintrag
        w = {"klassen": {"M13": [E("Muster Max", zusatz="GK"), E("Muster Moritz")]}, "gesamt": [E("Muster Max")],
             "meldungen": [E("Muster Max"), E("Muster Eva")], "startliste": [E("Muster Max", lauf="1", bahn="3")]}
        self.assertEqual(a.ausblenden([w], a.ausblenden_lesen("Max Muster\nPaul Niemand")), {1: 4, 2: 0})
        weg = w["klassen"]["M13"][0]
        self.assertEqual(weg, {**E("Name ausgeblendet", jg="", bib="", meldewert=""), "ausgeblendet": True})   # Verein, Platz, Ergebnis bleiben
        self.assertEqual((w["startliste"][0]["lauf"], w["startliste"][0]["bahn"]), ("1", "3"))
        self.assertNotIn("Muster Max", json.dumps(w))
        self.assertEqual([e["name"] for e in (w["klassen"]["M13"][1], w["meldungen"][1])], ["Muster Moritz", "Muster Eva"])

    def test_staffel(self):
        w = {"klassen": {"M13": [self.eintrag("SV Test I", jg="", team=True, mitglieder="Muster, Max (2012); Muster, Moritz (2011); Test Tim;")]},
             "meldungen": []}
        a.ausblenden([w], a.ausblenden_lesen("Tim Test\nMax Muster 2012\nMoritz Muster 2012"))
        e_ = w["klassen"]["M13"][0]
        self.assertEqual((e_["name"], e_["mitglieder"]), ("SV Test I", "Name ausgeblendet; Muster, Moritz (2011); Name ausgeblendet;"))

    def test_jahrgang_bei_gleichem_namen(self):
        w = {"klassen": {"M13": [self.eintrag("Muster Max", jg=j) for j in ("2012", "1975", "")]}, "meldungen": []}
        a.ausblenden([w], a.ausblenden_lesen("Max Muster 2012"))
        self.assertEqual([e_["name"] for e_ in w["klassen"]["M13"]], ["Name ausgeblendet", "Muster Max", "Name ausgeblendet"])

    def test_seite_kennt_denselben_text(self):
        self.assertIn("replace(/%s/g" % a.AUSGEBLENDET, lesen(os.path.join(os.path.dirname(HIER), "index.html")))
        self.assertIn("„%s“" % a.AUSGEBLENDET, lesen(os.path.join(os.path.dirname(HIER), "datenschutz.html")))

    def test_ganzer_ablauf(self):
        """mit den gespeicherten DLV-Seiten: Wertung gleich, Name nirgends – auch nicht im Zwischenstand und im Protokoll"""
        import pruefen
        medaillen = lambda d: sorted((e_["verein"], w["id"], k, e_["rang"]) for w in d["wettbewerbe"] if not w["vorlauf"]
                                     for k, v in w["klassen"].items() for e_ in v if e_["rang"] in (1, 2, 3))
        with tempfile.TemporaryDirectory() as tmp, pruefen.offline("18429"):
            def lauf(ohne):
                aus = io.StringIO()
                with contextlib.redirect_stdout(aus):
                    a.main("18429", os.path.join(tmp, "site"), os.path.join(tmp, "z.json"), os.path.join(tmp, "m.json"), ohne=ohne)
                roh = lesen(os.path.join(tmp, "site", "ergebnisse.json"))
                return roh, lesen(os.path.join(tmp, "z.json")), aus.getvalue()
            vorher, _, aus = lauf("")
            self.assertNotIn("Ausblenden", aus)
            d = json.loads(vorher)
            staffel = next(e_ for w in d["wettbewerbe"] for v in w["klassen"].values() for e_ in v if e_["team"] and "(" in e_["mitglieder"])
            person = staffel["mitglieder"].split(";")[0]                                # "Nachname, Vorname (Jahr)"
            nach, vor = re.match(r"(.*?), (.*?) \(", person).groups()
            formen = ("%s %s" % (nach, vor), "%s, %s" % (nach, vor))
            self.assertIn(formen[1], vorher)
            for nr in (1, 2):                                                           # frisch geholt und aus dem Zwischenstand
                roh, zwischenstand, aus = lauf("%s %s" % (vor, nach))
                for t in (roh, zwischenstand, aus):
                    self.assertFalse([f for f in formen if f in t])
                self.assertEqual(medaillen(json.loads(roh)), medaillen(d))
                self.assertEqual("Ausblenden: Zeile 1 " in aus, nr == 1)
            self.assertEqual({k: v for k, v in json.loads(lauf("")[0]).items() if k != "stand"}, {k: v for k, v in d.items() if k != "stand"})


class Ablauf(unittest.TestCase):
    """14 Tage nach dem Wettkampf "Kein Wettkampf" (Datenschutz)"""
    def test_tag(self):
        liste = [wb(1, "10:00", "10:30"), wb(2, "11:00", "11:30", tag=9), {"info": "", "datum": ""}]
        self.assertEqual(a.ablauf(liste, 2026), "2026-03-23")                 # 14 Tage nach dem letzten Wettkampftag
        self.assertEqual(a.ablauf(liste, 2026, "2026-02-01"), "2026-03-23")   # vorher eingestellt: egal
        self.assertEqual(a.ablauf(liste, 2026, "2026-12-29"), "2027-01-12")   # älterer Wettkampf noch einmal gezeigt
        self.assertEqual(a.ablauf(liste, 2026, "gestern"), "2026-03-23")
        self.assertEqual(a.ablauf([], 2026, "2026-12-29"), "")                # noch kein Zeitplan

    def test_ueberall_dieselbe_frist(self):
        wurzel = os.path.dirname(HIER)
        for pfad, wo in (("datenschutz.html", "%d&nbsp;Tage nach dem letzten Wettkampftag"), ("settings.html", "%d Tage nach dem letzten Wettkampftag"),
                         ("README.md", "%d Tage nach dem letzten Wettkampftag"), (".github/workflows/aktualisieren.yml", "seit %d Tagen vorbei")):
            self.assertIn(wo % a.ZEIGEN_TAGE, re.sub(r"\s+", " ", lesen(os.path.join(wurzel, pfad))), pfad)

    def test_workflow(self):
        yml = lesen(os.path.join(os.path.dirname(HIER), ".github", "workflows", "aktualisieren.yml"))
        self.assertIn('--seit "$EINGESTELLT"', yml)
        self.assertEqual(yml.count("secrets.AUSBLENDEN"), 1)
        self.assertNotIn("$AUSBLENDEN", yml)          # nie in einem Befehl, sonst stünden die Namen im Protokoll


class Einstellungen(unittest.TestCase):
    def setUp(self):
        self.echt = (a.hole, e.DATEI)
        self.tmp = tempfile.TemporaryDirectory()
        e.DATEI = os.path.join(self.tmp.name, "einstellungen.json")
        a.hole = lambda url, versuche=3: '<h1 class="x"><div style="flex: 1;">12. Dez 2026 Sportfest `$(x)` @alle - Dresden</div></h1>'

    def tearDown(self):
        a.hole, e.DATEI = self.echt
        self.tmp.cleanup()

    def test_links(self):
        B = "https://ergebnisse.leichtathletik.de/Competitions/"
        for link, soll in ((B + "Resultoverview/21306", "21306"), (B + "CurrentList/944122/18429", "18429"), (B + "Details/19600/2", "19600"),
                           (B + "Details/21306?x=1#y", "21306"), (" 21306 ", "21306"), ("", ""), ("keiner", "")):
            self.assertEqual(e.wettkampf_id(link), soll)
        for falsch in ("https://boese.example/21306", "https://ergebnisse.leichtathletik.de.boese.example/21306", "21306; rm -rf x",
                       "21306\nDESIGN=x", "$(id)", B, "https://ergebnisse.leichtathletik.de@boese.example/21306"):
            with self.assertRaises(e.Ungueltig, msg=falsch):
                e.wettkampf_id(falsch)

    def test_anfrage_uebernehmen(self):
        titel, design = e.setzen(*e.anfrage_lesen("Wettkampf: 21306\r\nDesign: dsc-modern\r\n"))
        self.assertEqual((titel, design), ("12. Dez 2026 Sportfest (x) alle - Dresden", "dsc-modern"))
        self.assertEqual(e.lesen(), ("21306", "dsc-modern"))
        e.setzen(*e.anfrage_lesen("Wettkampf: keiner\nDesign: standard"))
        self.assertEqual(e.lesen(), ("", "standard"))

    def test_ablehnen_aendert_nichts(self):
        e.setzen("21306", "dsc")
        for text in ("", "Wettkampf: 21306", "Wettkampf: x\nDesign: dsc", "Wettkampf: 21306\nDesign: ../dsc"):
            with self.assertRaises(e.Ungueltig):
                e.setzen(*e.anfrage_lesen(text))
        a.hole = lambda url, versuche=3: "keine Wettkampfseite"
        with self.assertRaises(e.Ungueltig):
            e.setzen("99999", "dsc")
        self.assertEqual(e.lesen(), ("21306", "dsc"))

    def test_seit(self):
        heute = datetime.now(a.ZEITZONE).date().isoformat()
        e.setzen("21306", "dsc")
        self.assertEqual((e.laden()["seit"], e.eingestellt_am()), (heute, heute))
        def stelle(d):
            with open(e.DATEI, "w", encoding="utf-8") as f:
                json.dump(d, f)
        stelle({"wettkampf": "21306", "design": "dsc", "seit": "2026-01-02"})
        e.setzen("21306", "standard")
        self.assertEqual(e.eingestellt_am(), "2026-01-02")      # nur das Design geändert: Frist läuft weiter
        e.setzen("21307", "standard")
        self.assertEqual(e.eingestellt_am(), heute)
        e.setzen("", "standard")
        self.assertEqual(e.laden(), {"wettkampf": "", "design": "standard"})
        stelle({"wettkampf": "21306", "design": "dsc"})         # von Hand eingetragen
        e.setzen("21306", "standard")
        self.assertEqual(e.eingestellt_am(), "")
        stelle({"wettkampf": "21306", "design": "dsc", "seit": "2026-01-02\nDESIGN=x"})
        self.assertEqual(e.eingestellt_am(), "")

    def test_beenden(self):
        e.setzen("21306", "dsc-modern")
        self.assertFalse(e.beenden("21280"))                    # inzwischen ist ein anderer Wettkampf eingestellt
        self.assertEqual(e.lesen(), ("21306", "dsc-modern"))
        self.assertTrue(e.beenden("21306"))
        self.assertEqual(e.laden(), {"wettkampf": "", "design": "dsc-modern"})
        self.assertFalse(e.beenden(""))

    def test_designs_ueberall_gleich(self):
        wurzel = os.path.dirname(HIER)
        admin = lesen(os.path.join(wurzel, "settings.html"))
        block = re.search(r"const BASIS = \{(.*?)\};", admin).group(1)
        self.assertEqual(set(re.findall(r"'([\w-]+)':", block)), {d for d in e.designs() if not d.endswith(e.VARIANTEN[1:])})
        yml = lesen(os.path.join(wurzel, ".github", "workflows", "einstellen.yml"))
        auswahl = re.search(r"options: \[(.*?)\]", yml, re.S).group(1)
        self.assertEqual(set(re.split(r"[\s,]+", auswahl.strip())), set(e.designs()))
        # Standard hat nur einen Teil der Varianten: Einstellungsseite und Zuschauerseite müssen dieselben kennen
        nur = set(re.findall(r"'([\w-]*)'", re.search(r"const NUR_STANDARD = \[(.*?)\];", admin).group(1)))
        self.assertEqual({"standard" + v for v in nur}, set(e.STANDARD))
        index = lesen(os.path.join(wurzel, "index.html"))
        self.assertEqual({"standard"} | set(re.findall(r"DESIGNS\['(standard-[\w-]+)'\] =", index)), set(e.STANDARD))
        for d in e.STANDARD:
            self.assertEqual(e.design_pruefen(d), d)
        with self.assertRaises(e.Ungueltig):
            e.design_pruefen("standard-hell")


class Rechtliches(unittest.TestCase):
    SEITEN = ("index.html", "settings.html", "impressum.html", "datenschutz.html")

    def seite(self, name):
        return lesen(os.path.join(os.path.dirname(HIER), name))

    def einsetzen(self, impressum):
        """wie im Workflow: beide Seiten in einem Ordner bearbeiten"""
        with tempfile.TemporaryDirectory() as tmp:
            for name in r.OHNE:
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(self.seite(name))
            aus = io.StringIO()
            with contextlib.redirect_stdout(aus):
                r.main(tmp, impressum)
            return [lesen(os.path.join(tmp, name)) for name in r.OHNE] + [aus.getvalue()]

    def test_impressum_einsetzen(self):
        impressum, datenschutz, aus = self.einsetzen("Max <b>Muster</b>\r\n\r\nWeg 1\nE-Mail: max@example.org\n")
        for s in (impressum, datenschutz):          # die Datenschutzhinweise nennen Name und Kontakt selbst
            self.assertIn("<p>Max &lt;b&gt;Muster&lt;/b&gt;<br>", s)
            self.assertIn('<a href="mailto:max@example.org">max@example.org</a></p>', s)
            self.assertNotIn(r.MARKE, s)
        self.assertNotIn("Weg 1", aus)              # Anschrift nie ins Protokoll

    def test_ohne_secret(self):
        impressum, datenschutz, aus = self.einsetzen(" \n")
        self.assertIn("<p>Das Impressum ist noch nicht hinterlegt.</p>", impressum)
        self.assertIn("<p>Betreiber dieser Seite.</p>", datenschutz)
        self.assertIn("::warning::", aus)

    def test_getrennt(self):
        impressum, datenschutz = self.seite("impressum.html"), self.seite("datenschutz.html")
        self.assertEqual((impressum.count(r.MARKE), datenschutz.count(r.MARKE)), (1, 1))
        self.assertNotIn("DSGVO", impressum)
        for s in (impressum, datenschutz):
            self.assertIn('<meta name="robots" content="noindex">', s)
            self.assertNotIn('href="#', s)          # keine Verweise auf Abschnitte der anderen Seite

    def test_links_auf_jeder_seite(self):
        for name in self.SEITEN:
            self.assertEqual(self.seite(name).count('<a href="impressum.html">Impressum</a> · <a href="datenschutz.html">Datenschutz</a>'), 1, name)

    def test_werden_veroeffentlicht(self):
        yml = self.seite(os.path.join(".github", "workflows", "aktualisieren.yml"))
        kopieren = re.search(r"cp -r (.*) site/", yml).group(1).split()
        vergleichen = re.search(r"dateien = \[(.*)\]", yml).group(1)
        for name in self.SEITEN:
            self.assertIn(name, kopieren)
            self.assertIn('"%s"' % name, vergleichen)
        for name in ("impressum", "datenschutz"):   # nicht als "Startseite ohne Netz" speichern
            self.assertRegex("/%s.html" % name, re.search(r"if \(/(.*?)/\.test\(url\.pathname\)", self.seite("sw.js")).group(1).replace("\\/", "/"))

    def test_nichts_von_dritten(self):
        """die Datenschutzhinweise versprechen: keine Cookies, nichts von anderen Anbietern"""
        for name in (*self.SEITEN, "sw.js"):
            t = lesen(os.path.join(os.path.dirname(HIER), name))
            self.assertNotIn("document.cookie", t)
            self.assertEqual(re.findall(r"""(?:src|srcset)=["']?(?:https?:)?//|@import|url\(["']?(?:https?:)?//|fetch\(["'`]https?:""", t), [])


class Aufraeumen(unittest.TestCase):
    """Alte Kopien der Teilnehmerdaten bei GitHub löschen"""
    C = staticmethod(lambda *laeufe: [{"id": 1000 + i, "key": "zustand-%d-%d" % (r if isinstance(r, tuple) else (r, 1))}
                                      for i, r in enumerate(laeufe)])

    def weg(self, laeufe, lauf, modus):
        c = self.C(*laeufe)
        return [x["key"][8:] for x in c if x["id"] in auf.alte_zwischenstaende(c, lauf, modus)]

    def test_nur_der_neueste_bleibt(self):
        self.assertEqual(self.weg([100, 101, 102], (102, 1), "live"), ["100-1", "101-1"])
        self.assertEqual(self.weg([(102, 1), (102, 2)], (102, 2), "ruhe"), ["102-1"])         # Lauf wiederholt
        self.assertEqual(self.weg([100, 102, 105], (102, 1), "live"), ["100-1"])              # neuerer Lauf läuft schon
        self.assertEqual(self.weg([99, 100], (100, 1), "fertig"), ["99-1"])

    def test_ohne_wettkampf_bleibt_keiner(self):
        self.assertEqual(self.weg([100, 101, 102], (103, 1), "aus"), ["100-1", "101-1", "102-1"])
        self.assertEqual(self.weg([100, 105], (103, 1), "aus"), ["100-1"])                    # schon wieder neu eingestellt

    def test_letzten_stand_nicht_verlieren(self):
        # Speichern des neuen Zwischenstands hat nicht geklappt -> der alte wird noch gebraucht
        self.assertEqual(self.weg([100, 101], (102, 1), "live"), [])
        # fremde Einträge (z. B. von setup-python) gehen uns nichts an
        fremd = [{"id": 1, "key": "setup-python-Linux"}, {"id": 2, "key": "zustand-alt"}, {"id": 3, "key": "zustand-5-1"}]
        self.assertEqual(auf.alte_zwischenstaende(fremd, (9, 1), "aus"), [3])

    def test_pakete(self):
        p = lambda i, lauf, uhr, name="github-pages", weg=False: {
            "id": i, "name": name, "expired": weg, "created_at": "2026-12-29T%s:00Z" % uhr, "workflow_run": {"id": lauf}}
        jetzt = datetime.fromisoformat("2026-12-29T10:00:00+00:00").timestamp()
        liste = [p(1, 50, "09:59"), p(2, 49, "09:50"), p(3, 48, "09:40"), p(4, 47, "09:00", "anderes"), p(5, 46, "08:00", weg=True)]
        self.assertEqual(auf.alte_pakete(liste, 50, "success", jetzt), [1, 3])   # 2 wird vielleicht gerade noch veröffentlicht
        self.assertEqual(auf.alte_pakete(liste, 50, "failure", jetzt), [3])      # 1 wird für "Re-run failed jobs" gebraucht
        self.assertEqual(auf.alte_pakete(liste, 48, "failure", jetzt), [])

    def lauf(self, api, modus):
        alt = dict(os.environ)
        os.environ.update(GITHUB_RUN_ID="5000", GITHUB_RUN_ATTEMPT="1", MODUS=modus, VEROEFFENTLICHT="success")
        try:
            return auf.main(api, datetime.fromisoformat("2026-12-29T10:00:00+00:00").timestamp())
        finally:
            os.environ.clear()
            os.environ.update(alt)

    def test_ablauf_mit_mehreren_seiten(self):
        caches, geloescht = self.C(*range(4000, 4230)), []

        def api(methode, pfad, versuche):
            if methode == "DELETE":
                return geloescht.append(pfad)
            seite = int(re.search(r"&page=(\d+)", pfad).group(1))
            if pfad.startswith("actions/caches?key=zustand-&per_page=100"):
                return {"actions_caches": caches[(seite - 1) * 100:seite * 100]}
            return {"artifacts": []}
        self.assertEqual(self.lauf(api, "aus"), 0)
        self.assertEqual(geloescht, ["actions/caches/%d" % c["id"] for c in caches])

    def test_fehler_beim_loeschen(self):
        for modus, rueckgabe, erwartet, wie_oft in (("aus", 1, ["1000", "1002", "1003"], 3), ("live", 1, ["1000"], 1)):
            geloescht, anzahl = [], set()

            def api(methode, pfad, versuche):
                anzahl.add(versuche)
                if methode == "GET":
                    return {"actions_caches": self.C(1, 2, 3, 5000), "artifacts": []}
                if pfad.endswith("/1001"):
                    raise OSError("HTTP 503")
                geloescht.append(pfad[len("actions/caches/"):])
            # ohne Wettkampf wird der Rest trotzdem gelöscht; am Wettkampftag geht die Schleife vor
            self.assertEqual((self.lauf(api, modus), geloescht, anzahl), (rueckgabe, erwartet, {wie_oft}))

    def test_anfragelimit_schont_die_schleife(self):
        for modus, erwartet in (("live", 0), ("aus", 3)):
            geloescht = []

            def api(methode, pfad, versuche):
                if methode == "DELETE":
                    return geloescht.append(pfad)
                return {"actions_caches": self.C(1, 2, 5000), "artifacts": []}
            api.uebrig = auf.RESERVE - 1
            self.assertEqual((self.lauf(api, modus), len(geloescht)), (0, erwartet))

    def test_passt_zum_workflow(self):
        yml = lesen(os.path.join(os.path.dirname(HIER), ".github", "workflows", "aktualisieren.yml"))
        self.assertIn("key: zustand-${{ github.run_id }}-${{ github.run_attempt }}", yml)
        self.assertRegex(yml, r"modus != 'aus'\n\s+uses: actions/cache/save@")
        self.assertRegex(yml, r"sparse-checkout: \|\n\s+melden\.py\n\s+aufraeumen\.py")
        self.assertIn("VEROEFFENTLICHT: ${{ needs.veroeffentlichen.result }}", yml)


class LeererZeitplan(unittest.TestCase):
    def setUp(self):
        self.echt = a.hole
        a.hole = lambda url, versuche=3: '<h1 class="x"><div style="flex: 1;">10. Mai 2027 Testfest - Ort</div></h1>'
        self.tmp = tempfile.TemporaryDirectory()
        self.pfad = lambda n: os.path.join(self.tmp.name, n)

    def tearDown(self):
        a.hole = self.echt
        self.tmp.cleanup()

    def lauf(self):
        a.main("99999", self.pfad("site"), self.pfad("zustand.json"), self.pfad("modus.json"))
        return json.loads(lesen(self.pfad("modus.json")))

    def test_kein_fehler_sondern_ruhe(self):
        m = self.lauf()
        self.assertEqual((m["modus"], m["melden"]), ("ruhe", True))
        self.assertFalse(self.lauf()["melden"])   # die Auffälligkeit nur einmal melden

    def test_abbruch_wenn_vorher_wettbewerbe(self):
        self.lauf()
        z = json.loads(lesen(self.pfad("zustand.json")))
        z["listen"] = {"1": {}}
        with open(self.pfad("zustand.json"), "w", encoding="utf-8") as f:
            json.dump(z, f)
        vorher = lesen(self.pfad("zustand.json"))
        with self.assertRaises(SystemExit):
            self.lauf()
        self.assertEqual(lesen(self.pfad("zustand.json")), vorher)   # nichts überschrieben


if __name__ == "__main__":
    with contextlib.redirect_stdout(io.StringIO()):   # Ausgaben von abholen.main nicht mitdrucken
        programm = unittest.main(exit=False, verbosity=0)
    print("Einzeltests: %d ausgeführt, %d Fehler" % (programm.result.testsRun,
                                                     len(programm.result.failures) + len(programm.result.errors)))
    sys.exit(0 if programm.result.wasSuccessful() else 1)
