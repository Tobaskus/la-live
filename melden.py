#!/usr/bin/env python3
"""Schickt eine Nachricht an Discord.

Aufruf:  python melden.py <problem|ok|warnung|info> "Titel" ["Text"]

Der Webhook kommt aus der Umgebungsvariable DISCORD_WEBHOOK (GitHub: Repository-Secret).
Ist sie nicht gesetzt, passiert nichts. Ein Fehler beim Senden bricht den Workflow nie ab.
"""
import json
import os
import sys
import time
import urllib.request

FARBEN = {"problem": 0xD22323, "ok": 0x1C7A3D, "warnung": 0xE08A00, "info": 0x1F5AA6}
SYMBOLE = {"problem": "🔴", "ok": "🟢", "warnung": "🟠", "info": "ℹ️"}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    art, titel = sys.argv[1], sys.argv[2]
    text = sys.argv[3] if len(sys.argv) > 3 else ""
    url = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not url:
        print("DISCORD_WEBHOOK nicht gesetzt – keine Discord-Nachricht.")
        return

    links = []
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo, lauf = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    if repo and lauf:
        links.append("[Lauf ansehen](%s/%s/actions/runs/%s)" % (server, repo, lauf))
    seite = os.environ.get("SEITE_URL", "").strip()
    if not seite and repo and "/" in repo:   # Standard-Adresse von GitHub Pages
        besitzer, name = repo.split("/", 1)
        seite = "https://%s.github.io/%s/" % (besitzer.lower(), name)
    if seite:
        links.append("[Seite öffnen](%s)" % seite)
    beschreibung = text + ("\n\n" + " · ".join(links) if links else "")

    nachricht = {
        "username": "Medaillenspiegel",
        "embeds": [{
            "title": ("%s %s" % (SYMBOLE.get(art, ""), titel)).strip()[:256],
            "description": beschreibung[:4000],
            "color": FARBEN.get(art, 0x5D6670),
        }],
    }
    anfrage = urllib.request.Request(url, data=json.dumps(nachricht).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "User-Agent": "Medaillenspiegel"})
    for versuch in range(1, 4):
        try:
            with urllib.request.urlopen(anfrage, timeout=20):
                print("Discord-Nachricht gesendet:", titel)
                return
        except Exception as e:  # noqa: BLE001
            print("Discord-Fehler (Versuch %d/3): %s" % (versuch, e))
            time.sleep(3 * versuch)


if __name__ == "__main__":
    main()
