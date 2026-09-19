#!/usr/bin/env python3
"""
panel_pruefadresse.py - das Fenster zum Eintragen einer Pruefadresse.

Sucht, woher sich die Version eines Herstellers abfragen laesst, und
traegt Adresse, Feld, Ausdruck und Ersatz in die product.toml. Drei
Fundstellen, weil keine davon alles kennt - Evergreen, GitHub,
Chocolatey.

Das Abfragen selbst macht versioncheck.py; hier steht nur, wie man zu
den Angaben kommt, die es braucht.
"""

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                       # noqa: E402
import panel_status as stand          # noqa: E402
import review as review_mod          # noqa: E402
import versioncheck                  # noqa: E402


def zeige_pruefadresse(umgebung):
    """
    Sucht die Pruefadresse eines Produkts und traegt sie samt Feld,
    Ausdruck und Ersatz in die product.toml.

    Drei Fundstellen, weil keine davon alles kennt:

      * der Katalog EUCPilots/evergreen-apps - gut gepflegt, aber
        ohne TortoiseGit, FileZilla oder Sizer;
      * GitHub - fuer alles, was dort seine Releases veroeffentlicht.
        Steht in [source] url schon eine github.com-Adresse, ergibt
        sich das Repository daraus ohne jede Anfrage;
      * Chocolatey - deckt praktisch den ganzen Windows-Bestand ab,
        nennt aber die Version des Chocolatey-Pakets.

    Alle drei sind fremde Projekte und bleiben Nachschlagewerk:
    Faellt eines aus, wird von Hand eingetragen. Geraten wird nichts -
    was nicht eindeutig dasteht, waehlt der Benutzer aus.
    """
    import tkinter as tk
    from tkinter import messagebox, ttk

    produkte = umgebung.selected_products()
    if len(produkte) != 1:
        messagebox.showinfo(
            "Ein Produkt auswählen",
            "Bitte genau ein Produkt in der Liste auswählen. Die Prüfadresse "
            "gehört zu einem bestimmten Hersteller und lässt sich nicht für "
            "mehrere Produkte auf einmal eintragen.")
        return
    product_id = produkte[0]
    toml_pfad = os.path.join(stand.ROOT, "products", product_id, "product.toml")
    try:
        source = versioncheck.lies_source(product_id)
    except versioncheck.CheckError as exc:
        messagebox.showerror("product.toml", str(exc))
        return
    anzeigename = (review_mod.lade_toml(product_id).get("product", {})
                   or {}).get("name", "")

    fenster = tk.Toplevel(umgebung.root)
    fenster.title("Prüfadresse suchen - " + product_id)
    fenster.transient(umgebung.root)
    rahmen = ttk.Frame(fenster, padding=10)
    rahmen.pack(fill="both", expand=True)

    url_var = tk.StringVar(value=(source.get("checkUrl") or "").strip())
    json_var = tk.StringVar(value=(source.get("checkJson") or "").strip())
    xml_var = tk.StringVar(value=(source.get("checkXml") or "").strip())
    regex_var = tk.StringVar(value=(source.get("checkRegex") or "").strip())
    ersatz_var = tk.StringVar(value=(source.get("checkReplace") or "").strip())
    suche_var = tk.StringVar(value=anzeigename or product_id)

    # Die Vorschlagsliste ist heterogen: je Eintrag (Anzeige, Art,
    # Nutzlast). Was daraus wird, entscheidet erst die Auswahl -
    # ein Evergreen-Manifest etwa wird dann erst geholt.
    eintraege = []

    ttk.Label(rahmen, text=(
        "Suchbegriff eingeben und eine Fundstelle wählen. Die Auswahl unten "
        "füllt die Felder;\n„Adresse prüfen“ holt die Antwort und stellt die "
        "passenden Felder zur Wahl.")).pack(anchor="w")

    suchzeile = ttk.Frame(rahmen)
    suchzeile.pack(fill="x", pady=(6, 2))
    ttk.Label(suchzeile, text="Suchbegriff", width=12).pack(side="left")
    ttk.Entry(suchzeile, textvariable=suche_var).pack(
        side="left", fill="x", expand=True, padx=(0, 6))

    auswahl = tk.Listbox(rahmen, height=8, exportselection=False)
    auswahl.pack(fill="both", expand=True, pady=(2, 8))

    hinweis = tk.Text(rahmen, height=6, wrap="word")

    def sage(text):
        hinweis.delete("1.0", "end")
        hinweis.insert("1.0", text)

    def zeige(neue):
        eintraege[:] = neue
        auswahl.delete(0, "end")
        for anzeige, _art, _nutzlast in eintraege:
            auswahl.insert("end", anzeige)

    def evergreen_suchen():
        begriff = suche_var.get().strip()
        umgebung.busy(True, "Katalog wird gelesen ...")
        umgebung.root.update_idletasks()
        try:
            namen = versioncheck.evergreen_liste(ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            sage(str(exc))
            return
        finally:
            umgebung.busy(False, "Bereit.")
        treffer = versioncheck.evergreen_suche(namen, begriff)
        if not treffer:
            treffer = versioncheck.evergreen_vorschlaege(
                namen, product_id, anzeigename)
        zeige([("Evergreen: " + name, "evergreen", name) for name in treffer[:60]])
        sage("{0} Manifeste im Katalog, {1} passen zu „{2}“.".format(
            len(namen), len(treffer), begriff)
            if treffer else
            "Nichts gefunden. Kürzeren Suchbegriff versuchen - oder GitHub "
            "bzw. Chocolatey, die kennen anderes.")

    def github_suchen():
        begriff = suche_var.get().strip()
        umgebung.busy(True, "GitHub wird gefragt ...")
        umgebung.root.update_idletasks()
        try:
            treffer = versioncheck.github_suche(begriff, ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            sage(str(exc))
            return
        finally:
            umgebung.busy(False, "Bereit.")
        zeige([("GitHub: {0}  ({1} Sterne) {2}".format(
            voll, sterne, beschreibung[:60]), "github", voll)
            for voll, sterne, beschreibung in treffer])
        sage("Nach Sternen sortiert - der gesuchte Hersteller ist fast immer "
             "das bekannteste Repository dieses Namens. Ohne Anmeldung sind "
             "zehn Suchen je Minute erlaubt.")

    def chocolatey_suchen():
        paket = suche_var.get().strip().lower().replace(" ", "")
        umgebung.busy(True, "Chocolatey wird gefragt ...")
        umgebung.root.update_idletasks()
        try:
            version, fehler = versioncheck.chocolatey_probe(
                paket, ofwhttp.load_config())
            adresse, erklaerung = versioncheck.chocolatey_au_adresse(
                paket, ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            version, fehler, adresse, erklaerung = "", str(exc), "", ""
        finally:
            umgebung.busy(False, "Bereit.")

        if fehler:
            zeige([])
            sage(fehler)
            return

        neue = [("Chocolatey: {0} meldet {1}".format(paket, version),
                 "chocolatey", paket)]
        if adresse:
            neue.append(("Chocolatey-AU verweist auf: " + adresse,
                         "adresse", adresse))
        zeige(neue)
        sage("Chocolatey kennt „{0}“ mit der Version {1}.\n\n".format(
            paket, version)
            + (erklaerung or "Das AU-Skript nennt eine Auskunft, die sich "
               "direkt abfragen lässt - meist die bessere Wahl, weil sie "
               "vom Hersteller selbst kommt."))

    knopfzeile = ttk.Frame(suchzeile)
    knopfzeile.pack(side="left")
    ttk.Button(knopfzeile, text="Evergreen",
               command=evergreen_suchen).pack(side="left")
    ttk.Button(knopfzeile, text="GitHub",
               command=github_suchen).pack(side="left", padx=4)
    ttk.Button(knopfzeile, text="Chocolatey",
               command=chocolatey_suchen).pack(side="left")

    def setze(werte):
        url_var.set(werte.get("url", ""))
        json_var.set(werte.get("json", ""))
        xml_var.set(werte.get("xml", ""))
        if werte.get("regex") or not regex_var.get().strip():
            regex_var.set(werte.get("regex", ""))
        if werte.get("replace") or not ersatz_var.get().strip():
            ersatz_var.set(werte.get("replace", ""))

    def eintrag_waehlen(_event=None):
        if not auswahl.curselection():
            return
        _anzeige, art, nutzlast = eintraege[auswahl.curselection()[0]]
        if art == "github":
            werte = versioncheck.github_einstellungen(nutzlast)
            setze(werte)
            sage(werte["hinweis"])
            return
        if art == "chocolatey":
            werte = versioncheck.chocolatey_einstellungen(nutzlast)
            setze(werte)
            sage(werte["hinweis"])
            return
        if art == "adresse":
            url_var.set(nutzlast)
            sage("Adresse übernommen. Jetzt „Adresse prüfen“.")
            return

        umgebung.busy(True, "Manifest wird gelesen ...")
        umgebung.root.update_idletasks()
        try:
            daten = versioncheck.evergreen_manifest(nutzlast,
                                                    ofwhttp.load_config())
            adresse, ausdruck, erklaerung = versioncheck.manifest_vorschlag(daten)
        except versioncheck.CheckError as exc:
            sage(str(exc))
            return
        finally:
            umgebung.busy(False, "Bereit.")
        if not adresse:
            sage(erklaerung)
            return
        setze({"url": adresse, "json": json_var.get().strip(), "xml": "",
               "regex": ausdruck, "replace": ersatz_var.get().strip()})
        sage("Aus " + nutzlast + ": " + adresse
             + ("\nAusdruck aus dem Manifest übernommen: " + ausdruck
                if ausdruck else "")
             + "\n\nJetzt „Adresse prüfen“ - daraus ergibt sich das Feld.")

    auswahl.bind("<<ListboxSelect>>", eintrag_waehlen)

    for beschriftung, variable in (("checkUrl", url_var),
                                   ("checkJson", json_var),
                                   ("checkXml", xml_var),
                                   ("checkRegex", regex_var),
                                   ("checkReplace", ersatz_var)):
        zeile = ttk.Frame(rahmen)
        zeile.pack(fill="x", pady=2)
        ttk.Label(zeile, text=beschriftung, width=12).pack(side="left")
        ttk.Entry(zeile, textvariable=variable, width=70).pack(
            side="left", fill="x", expand=True)

    hinweis.pack(fill="both", expand=True, pady=(8, 4))
    sage("Eine Fundstelle wählen - oder die Adresse gleich von Hand "
         "eintragen und „Adresse prüfen“ drücken.")

    felder = tk.Listbox(rahmen, height=8, exportselection=False)

    def aktuelle_angaben():
        return {"checkUrl": url_var.get().strip(),
                "checkJson": json_var.get().strip(),
                "checkXml": xml_var.get().strip(),
                "checkRegex": regex_var.get().strip(),
                "checkReplace": ersatz_var.get().strip()}

    def adresse_pruefen():
        angaben = aktuelle_angaben()
        if not angaben["checkUrl"]:
            sage("Erst eine Adresse eintragen oder eine Fundstelle wählen.")
            return
        umgebung.busy(True, "Adresse wird abgerufen ...")
        umgebung.root.update_idletasks()
        try:
            antwort = ofwhttp.get_text(angaben["checkUrl"],
                                       cfg=ofwhttp.load_config())
        except ofwhttp.DownloadError as exc:
            sage(str(exc))
            return
        finally:
            umgebung.busy(False, "Bereit.")

        kandidaten = versioncheck.json_auswahl(antwort)
        art = "checkJson"
        if not kandidaten:
            kandidaten = versioncheck.xml_auswahl(antwort)
            art = "checkXml"
        felder.delete(0, "end")
        for pfad, wert in kandidaten:
            felder.insert("end", "{0} = {1}".format(pfad, wert))

        if not kandidaten:
            # Weder JSON noch XML: YAML, eine Zeile Text, irgendetwas.
            # Dafuer gibt es keinen Pfad - dann macht es der Ausdruck.
            version, fehler = versioncheck.hole_version(angaben,
                                                        ofwhttp.load_config())
            sage("Die Antwort ist weder JSON noch XML - etwa YAML oder eine "
                 "Zeile Text. Dann bleiben checkJson und checkXml leer, und "
                 "checkRegex holt die Version heraus, zum Beispiel "
                 "version:\\s*\"?([0-9.]+)\n\n"
                 "Anfang der Antwort: " + versioncheck.kurz(antwort, 200)
                 + "\n\nErgebnis mit den jetzigen Angaben: "
                 + (version or fehler))
            return
        sage("Aus der Antwort ({0}): unten das Feld anklicken, in dem die "
             "Version steht. Steht dort mehr als die Version (etwa "
             "„140.16.0esr“), gehört ein checkRegex wie ([0-9.]+) dazu. "
             "Steckt das Störende mitten in der Nummer "
             "(„2.55.0.windows.5“), fängt der Ausdruck zwei Gruppen ein "
             "und checkReplace setzt sie mit \\1.\\2 wieder zusammen."
             .format(art))

    def feld_waehlen(_event=None):
        if not felder.curselection():
            return
        pfad = felder.get(felder.curselection()[0]).split(" = ")[0]
        # Welches der beiden Felder gemeint ist, entscheidet die Form
        # des Pfades: XML-Pfade haben Schraegstriche oder ein @.
        if "/" in pfad or "@" in pfad:
            xml_var.set(pfad)
            json_var.set("")
        else:
            json_var.set(pfad)
            xml_var.set("")
        version, fehler = versioncheck.hole_version(aktuelle_angaben(),
                                                    ofwhttp.load_config())
        sage("Ergebnis mit diesen Angaben: " + (version or fehler))

    felder.bind("<<ListboxSelect>>", feld_waehlen)
    felder.pack(fill="both", expand=True, pady=(0, 6))

    def uebernehmen():
        for schluessel, variable in (("checkUrl", url_var),
                                     ("checkJson", json_var),
                                     ("checkXml", xml_var),
                                     ("checkRegex", regex_var),
                                     ("checkReplace", ersatz_var)):
            wert = variable.get().strip()
            review_mod.setze_wert(toml_pfad, "source", schluessel, wert)
            umgebung.emit("  product.toml: [source] {0} = \"{1}\"".format(schluessel, wert))
        fenster.destroy()
        # Gleich einmal ausfuehren: so steht das Ergebnis sofort in der
        # Spalte, und eine unpassende Angabe faellt jetzt auf und nicht
        # erst beim naechsten Sammellauf.
        try:
            ergebnis = versioncheck.pruefe(product_id, cfg=ofwhttp.load_config())
        except versioncheck.CheckError as exc:
            umgebung.emit("  " + str(exc))
            ergebnis = None
        if ergebnis and ergebnis["fehler"]:
            umgebung.emit("  Probelauf fehlgeschlagen: " + versioncheck.kurz(
                ergebnis["fehler"]))
        elif ergebnis:
            umgebung.emit("  Probelauf: Hersteller meldet " + ergebnis["version"])
        umgebung.refresh_tree()

    knoepfe = ttk.Frame(rahmen)
    knoepfe.pack(fill="x")
    ttk.Button(knoepfe, text="Adresse prüfen",
               command=adresse_pruefen).pack(side="left")
    ttk.Button(knoepfe, text="Übernehmen",
               command=uebernehmen).pack(side="right")
    ttk.Button(knoepfe, text="Abbrechen",
               command=fenster.destroy).pack(side="right", padx=6)

    # Erster Vorschlag ohne Zutun: Steht in [source] url eine
    # github.com-Adresse, ist das Repository damit schon bekannt.
    repo = versioncheck.github_aus_adresse(source.get("url", ""))
    if repo:
        zeige([("GitHub (aus [source] url): " + repo, "github", repo)])
        sage("In [source] url steht eine GitHub-Adresse - das Repository "
             + repo + " ist damit bekannt. Eintrag anklicken, dann "
             "„Adresse prüfen“.")
