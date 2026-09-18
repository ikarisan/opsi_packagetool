#!/usr/bin/env python3
"""
opsi_panel.py - Steuerung der gesamten Werkzeugkette.

  Von URL laden -> Analysieren -> Hochladen -> Paket bauen ->
  Auf Depot einspielen -> Paket abholen

Zwei Betriebsarten:

  Oberflaeche (Vorgabe):
      python bin\\win\\opsi_panel.py

  Kopflos, fuer geplante Aufgaben:
      python bin\\win\\opsi_panel.py --cli --products 7zip --all-steps
      python bin\\win\\opsi_panel.py --cli --all --steps sync,build --bump

Der kopflose Kern ist derselbe Code, den die Oberflaeche benutzt. Die
Oberflaeche ist nur eine Huelle darum - deshalb laesst sich alles auch
ohne Bildschirm automatisieren.

Diese Datei baut das Fenster und sonst nichts. Was dahintersteht, liegt
daneben:

  panel_stand.py        was vorliegt - Projekt, Produkte, Versionen
  panel_ablauf.py       was getan wird - Schritte, Runner, --cli
  panel_bausteine.py    Widgets ohne Produktwissen
  panel_tabelle.py      die Produktliste mit ihrem Zustand
  panel_review.py       das Fenster nach dem Analysieren
  panel_paket.py        neues Produkt anlegen
  panel_msu.py          Windows-Update-Produkte verwalten
  panel_pruefadresse.py Pruefadresse suchen und eintragen
  panel_loeschen.py     Produkt auf dem Server entfernen

Die Dialoge bekommen ueber bausteine.Umgebung die Handvoll Dinge, die sie
vom Fenster brauchen. Damit kennt das Fenster seine Dialoge, aber kein
Dialog das Fenster.
"""

import os
import sys
import threading
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp                         # noqa: E402
import panel_ablauf as ablauf          # noqa: E402
import panel_bausteine as bausteine    # noqa: E402
import panel_loeschen                  # noqa: E402
import panel_msu                       # noqa: E402
import panel_paket                     # noqa: E402
import panel_pruefadresse              # noqa: E402
import panel_review                    # noqa: E402
import panel_stand as stand            # noqa: E402
import panel_tabelle                   # noqa: E402
import transport                       # noqa: E402
import versioncheck                    # noqa: E402


# Die Oberflaeche benutzt Umlaute. Damit dieselben Texte im kopflosen
# Betrieb nicht an der Kodierung der Windows-Konsole scheitern, wird die
# Ausgabe auf UTF-8 gestellt; errors="replace" verhindert, dass ein
# einzelnes Zeichen einen ganzen Lauf abbricht.
for _strom in (sys.stdout, sys.stderr):
    try:
        _strom.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass




# =====================================================================
# Oberflaeche
# =====================================================================

def run_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    messages = queue.Queue()
    root = tk.Tk()
    root.title(stand.projekt_name())
    root.geometry("1280x800")
    root.minsize(1280, 800)

    # Was das Fenster selbst im Auge behaelt. Alles, was zur Produktliste
    # gehoert - Serverstand, Sortierung, Pfeilbilder -, haelt die Tabelle.
    state = {
        "worker": None,
        "runner": None,
    }

    # --- Kopfbereich -------------------------------------------------
    top = ttk.Frame(root, padding=(10, 8))
    top.pack(fill="x")

    server_var = tk.StringVar(value="Server: -")
    mode_var = tk.StringVar(value="Transport: wird ermittelt ...")
    proxy_var = tk.StringVar(value="Proxy: wird ermittelt ...")

    ttk.Label(top, textvariable=server_var, font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, sticky="w")
    ttk.Label(top, textvariable=mode_var).grid(row=1, column=0, sticky="w")
    ttk.Label(top, textvariable=proxy_var).grid(row=2, column=0, sticky="w")
    top.columnconfigure(1, weight=1)

    buttons = ttk.Frame(top)
    buttons.grid(row=0, column=2, rowspan=3, sticky="e")

    # --- Oben die Produktliste, unten das Protokoll ------------------
    # Getrennt durch einen verschiebbaren Balken. Beim Vergroessern des
    # Fensters waechst die Produktliste (stretch="always"), das Protokoll
    # behaelt seine Hoehe - die Liste ist das, wovon man mehr sehen will.
    # tk.PanedWindow, weil ttk keines hat; die Hintergrundfarbe kommt aus
    # dem ttk-Thema, sonst stuende der Balken grau im Fenster.
    hintergrund = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
    teilung = tk.PanedWindow(root, orient="vertical", sashwidth=8, sashrelief="flat",
                             showhandle=False, background=hintergrund,
                             borderwidth=0)
    teilung.pack(fill="both", expand=True)
    oben = ttk.Frame(teilung)
    unten = ttk.Frame(teilung)
    teilung.add(oben, stretch="always", minsize=220)
    teilung.add(unten, stretch="never", minsize=120)

    # --- Produktliste ------------------------------------------------
    middle = ttk.Frame(oben, padding=(10, 0))
    middle.pack(fill="both", expand=True)

    # Die Liste haelt ihren Zustand selbst: Serverstand, Sortierung,
    # Pfeilbilder. Der Rueckruf steht weiter unten und kommt deshalb
    # als Lambda herein.
    tabelle = panel_tabelle.Produkttabelle(
        middle, bei_auswahl=lambda: aktualisiere_schaltflaechen())
    refresh_tree = tabelle.aktualisieren
    selected_products = tabelle.auswahl
    selection_nur_server = tabelle.nur_server_ausgewaehlt

    # --- Optionen ----------------------------------------------------
    options = ttk.LabelFrame(oben, text="Optionen", padding=(10, 6))
    options.pack(fill="x", padx=10, pady=(8, 4))

    bump_var = tk.BooleanVar(value=False)
    stop_var = tk.BooleanVar(value=False)
    prop_var = tk.StringVar(value="keep")

    bump_knopf = ttk.Checkbutton(options, text="Paketversion beim Hochladen erhöhen",
                                 variable=bump_var)
    bump_knopf.grid(row=0, column=0, sticky="w", padx=(0, 20))
    stop_knopf = ttk.Checkbutton(options, text="bei Fehler ganz abbrechen",
                                 variable=stop_var)
    stop_knopf.grid(row=0, column=1, sticky="w", padx=(0, 20))
    ttk.Label(options, text="Properties beim Einspielen:").grid(row=0, column=2, sticky="e")
    prop_auswahl = ttk.Combobox(options, textvariable=prop_var, width=10, state="readonly",
                                values=ablauf.PROPERTIES_MODI)
    prop_auswahl.grid(row=0, column=3, sticky="w")

    # --- Aktionen ----------------------------------------------------
    # Zwei Gruppen, geordnet nach dem Ort: was auf diesem Rechner
    # passiert und was auf dem Server. Dadurch bleiben die
    # Beschriftungen kurz, ohne mehrdeutig zu werden.
    schritte = ttk.LabelFrame(oben, text="Einzelschritte", padding=(10, 6))
    schritte.pack(fill="x", padx=10, pady=(4, 4))

    actions = ttk.Frame(oben, padding=(10, 4))
    actions.pack(fill="x")

    progress = ttk.Progressbar(oben, mode="indeterminate")
    progress.pack(fill="x", padx=10, pady=(0, 4))

    # --- Protokoll ---------------------------------------------------
    log_frame = ttk.LabelFrame(unten, text="Protokoll", padding=(6, 4))
    log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    log_box = ttk.Frame(log_frame)
    log_box.pack(fill="both", expand=True)

    log_y = ttk.Scrollbar(log_box, orient="vertical")
    log_x = ttk.Scrollbar(log_box, orient="horizontal")
    log_widget = tk.Text(log_box, wrap="none", height=16,
                         font=("Consolas", 9),
                         yscrollcommand=log_y.set,
                         xscrollcommand=log_x.set)
    log_y.configure(command=log_widget.yview)
    log_x.configure(command=log_widget.xview)

    log_y.pack(side="right", fill="y")
    log_x.pack(side="bottom", fill="x")
    log_widget.pack(side="left", fill="both", expand=True)

    umbruch_var = tk.BooleanVar(value=False)

    def setze_log_umbruch():
        if umbruch_var.get():
            log_widget.configure(wrap="word")
            if log_x.winfo_manager():
                log_x.pack_forget()
        else:
            log_widget.configure(wrap="none")
            if not log_x.winfo_manager():
                log_x.pack(side="bottom", fill="x")

    umbruch = ttk.Checkbutton(
        log_frame,
        text="Zeilen umbrechen",
        variable=umbruch_var,
        command=setze_log_umbruch,
    )
    umbruch.pack(anchor="e", pady=(4, 0))

    log_widget.tag_configure("warn", foreground="#b06000")
    log_widget.tag_configure("error", foreground="#a00000")
    log_widget.tag_configure("head", foreground="#00468c")

    status_var = tk.StringVar(value="Bereit.")
    ttk.Label(root, textvariable=status_var, relief="sunken",
              anchor="w", padding=(6, 2)).pack(fill="x", side="bottom")

    # Der Text, zu dem die Statuszeile zurueckkehrt, wenn die Maus eine
    # Schaltflaeche wieder verlaesst.
    state["ruhetext"] = "Bereit."

    # Hinweise stehen in der Statuszeile UND als kleines Fenster am
    # Mauszeiger - die Statuszeile ist einzeilig und schneidet lange
    # Erklaerungen ab.
    status_paar = (status_var.set, lambda: status_var.set(state["ruhetext"]))

    def mit_hinweis(widget, text):
        """
        Laengere Erklaerung, solange die Maus auf dem Bedienelement steht.
        Damit koennen die Beschriftungen kurz bleiben, ohne dass jemand
        raten muss, was ein Knopf tut.
        """
        bausteine.Blasenhilfe(widget, text, status_paar)
        return widget

    mit_hinweis(umbruch,
                "Bricht lange Zeilen im Protokoll am Fensterrand um. Ohne Haken "
                "bleibt jede Meldung in einer Zeile und lässt sich waagerecht rollen.")
    tabelle.hinweise(status_paar)

    def emit(line):
        messages.put(str(line))

    def loesch_anfrage(befunde):
        """Wie review_anfrage, nur fuer das Loeschfenster."""
        ereignis = threading.Event()
        kasten = {"wert": None}
        messages.put(("loeschen", befunde, ereignis, kasten))
        ereignis.wait()
        return kasten["wert"]

    def review_anfrage(pruefung):
        """
        Wird im Arbeitsthread aufgerufen und blockiert dort, bis der
        Benutzer das Fenster geschlossen hat. Das Fenster selbst baut
        drain() im Hauptthread - Tk ist nicht threadsicher.
        """
        ereignis = threading.Event()
        kasten = {"wert": None}
        messages.put(("review", pruefung, ereignis, kasten))
        ereignis.wait()
        return kasten["wert"]

    def drain():
        """
        Laeuft ausschliesslich im Tk-Hauptthread. Arbeitsthreads schieben
        nur Nachrichten in die Queue und fassen kein Widget an - Tk ist
        nicht threadsicher.
        """
        while True:
            try:
                line = messages.get_nowait()
            except queue.Empty:
                break
            if isinstance(line, tuple):
                if line[0] == "done":
                    busy(False, line[1])
                    refresh_tree()
                elif line[0] == "loeschen":
                    _kennung, befunde, ereignis, kasten = line
                    try:
                        kasten["wert"] = panel_loeschen.zeige_loeschen(root, befunde)
                    finally:
                        ereignis.set()
                elif line[0] == "review":
                    # Der Arbeitsthread wartet auf das Ereignis. Das
                    # Fenster darf nur hier entstehen, deshalb der Umweg
                    # ueber die Queue.
                    _kennung, pruefung, ereignis, kasten = line
                    try:
                        kasten["wert"] = panel_review.zeige_review(root, pruefung)
                    finally:
                        ereignis.set()
                continue
            lowered = line.lower()
            tag = ""
            if lowered.startswith("fehler") or "FEHLER" in line or "Traceback" in line:
                tag = "error"
            elif lowered.startswith("warnung") or "WARNUNG" in line:
                tag = "warn"
            elif line.startswith("---") or line.startswith("#") or line.startswith("="):
                tag = "head"
            log_widget.insert("end", line + "\n", tag)
            log_widget.see("end")
        root.after(120, drain)

    def alle_schaltflaechen(container):
        """Alle Buttons unterhalb eines Containers, beliebig tief."""
        gefunden = []
        for child in container.winfo_children():
            if isinstance(child, ttk.Button):
                gefunden.append(child)
            gefunden.extend(alle_schaltflaechen(child))
        return gefunden

    def busy(flag, text=None):
        # Die Schritt-Schaltflaechen liegen in verschachtelten Rahmen,
        # deshalb rekursiv suchen. Separatoren und Beschriftungen kennen
        # kein -state und werden ausgelassen.
        for knopf in (alle_schaltflaechen(schritte)
                      + alle_schaltflaechen(actions)
                      + alle_schaltflaechen(buttons)):
            if knopf is cancel_button:
                continue
            knopf.configure(state="disabled" if flag else "normal")
        for menue, eintrag in state.get("menue_eintraege", []):
            menue.entryconfigure(eintrag, state="disabled" if flag else "normal")
        cancel_button.configure(state="normal" if flag else "disabled")
        if flag:
            progress.start(12)
        else:
            progress.stop()
        if text:
            state["ruhetext"] = text
            status_var.set(text)

    def aktualisiere_schaltflaechen(*_event):
        """
        Graut die Schritte aus, die ein lokales Produktverzeichnis
        brauchen, sobald ausschliesslich Server-Zeilen ausgewaehlt sind.
        Bei gemischter Auswahl bleiben sie bedienbar - die Server-Zeilen
        werden dann uebersprungen, statt die anderen Produkte zu blockieren.
        """
        if state["worker"] and state["worker"].is_alive():
            return
        sperren = selection_nur_server()
        for step in ablauf.BRAUCHT_LOKAL:
            knopf = state["step_buttons"].get(step)
            if knopf is not None:
                knopf.configure(state="disabled" if sperren else "normal")
        for knopf in state.get("ablauf_buttons", []):
            knopf.configure(state="disabled" if sperren else "normal")

    # Der Draht zu den Dialogen in den panel_*-Modulen. Erst hier zu
    # haben, weil alle Teile beisammen sein muessen - emit, busy und
    # die Rueckrufe stehen oben.
    umgebung = bausteine.Umgebung(
        root=root, emit=emit, busy=busy, messages=messages,
        mit_hinweis=mit_hinweis, refresh_tree=refresh_tree,
        selected_products=selected_products,
        review_anfrage=review_anfrage)

    def start(steps, need_selection=True, produkte=None, nachher=None):
        """
        produkte: ausdrueckliche Liste statt der Auswahl im Baum - fuer
        Aktionen, die ohne Auswahl sinnvoll ueber alles laufen.
        nachher: laeuft im Arbeitsfaden nach dem Durchgang, fuer eine
        abschliessende Zeile im Protokoll.
        """
        if state["worker"] and state["worker"].is_alive():
            messagebox.showinfo("Läuft bereits",
                                "Es läuft noch eine Aktion. Bitte abwarten "
                                "oder abbrechen.")
            return
        products = list(produkte) if produkte is not None else selected_products()
        if need_selection and not products:
            if selection_nur_server():
                # Ausgewaehlt wurde etwas, nur eben ausschliesslich
                # Produkte ohne lokales Verzeichnis. "Keine Auswahl"
                # waere hier schlicht falsch.
                messagebox.showinfo(
                    "Nur auf dem Server vorhanden",
                    "Die Auswahl enthält ausschließlich Produkte, die es auf "
                    "dem Depot gibt, aber nicht in diesem Repository.\n\n"
                    "Für sie fehlen die Quellen - product.toml, Installerdatei "
                    "und probe.json. Dieser Schritt kann darauf nicht arbeiten.")
            else:
                messagebox.showinfo("Keine Auswahl",
                                    "Bitte oben mindestens ein Produkt auswählen.\n"
                                    "Mehrfachauswahl mit Strg oder Umschalt.")
            return

        runner = ablauf.Runner(log=emit, bump=bump_var.get(),
                        properties=prop_var.get(), stop_on_error=stop_var.get(),
                        review_hook=review_anfrage)
        state["runner"] = runner
        busy(True, "Läuft: " + ", ".join(ablauf.display_step_label(s) for s in steps))

        def work():
            try:
                ok, _failed = runner.run(products, list(steps))
                # Im selben Arbeitsfaden und vor "done": das anschliessende
                # Auffrischen der Liste zeigt dann schon den neuen Stand.
                if ablauf.serverabgleich_noetig(steps, ok) and not runner.stop_flag.is_set():
                    hole_serverstand("nach " + ", ".join(
                        ablauf.display_step_label(s) for s in steps
                        if s in ablauf.SCHRITTE_MIT_SERVERWIRKUNG))
                if nachher is not None and not runner.stop_flag.is_set():
                    nachher(products)
            except Exception:  # noqa: BLE001 - nie stumm scheitern
                emit("FEHLER: unerwarteter Abbruch")
                for line in traceback.format_exc().splitlines():
                    emit("  " + line)
            finally:
                messages.put(("done", "Bereit."))

        state["worker"] = threading.Thread(target=work, daemon=True)
        state["worker"].start()

    def do_cancel():
        runner = state.get("runner")
        if runner:
            runner.stop_flag.set()
        killed = transport.cancel_current()
        emit("")
        emit("WARNUNG: Abbruch angefordert" +
             (" - der laufende Unterprozess wurde beendet." if killed else
              " - er wird nach dem aktuellen Schritt wirksam."))
        status_var.set("Abbruch angefordert ...")

    def do_test():
        def work():
            emit("")
            emit("--- Verbindungstest")
            try:
                server = ablauf.Runner(log=emit).server()
                emit("[1/2] SSH nach " + server.target)
                server.test(log=emit)
                emit("      SSH: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      SSH FEHLER: " + str(exc))
            try:
                proxy = ofwhttp.resolve_proxy(ofwhttp.load_config())
                emit("[2/2] Internetzugang ueber: " + str(proxy))
                ofwhttp.resolve_final_url("https://www.7-zip.org/",
                                          ofwhttp.load_config())
                emit("      Internet: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      Internet FEHLER: " + str(exc))
            messages.put(("done", "Bereit."))

        busy(True, "Verbindungstest läuft ...")
        threading.Thread(target=work, daemon=True).start()

    def do_neues_paket():
        panel_paket.zeige_neues_paket(umgebung)

    def do_windows_update():
        panel_msu.zeige_msu(umgebung)

    def do_loeschen():
        """
        Entfernt die ausgewaehlten Produkte vom Server.

        Zwei Gaenge: erst nachsehen, was da ist und wie viele Clients
        betroffen sind, dann vorlegen, dann loeschen. Das Nachsehen
        braucht den Server, das Fenster den Hauptthread - deshalb der
        Umweg ueber loesch_anfrage().
        """
        auswahl = tabelle.auswahl_mit_server()
        if not auswahl:
            messagebox.showinfo(
                "Nichts ausgewählt",
                "Bitte in der Liste die Produkte auswählen, die auf dem "
                "Server verschwinden sollen.")
            return

        def work():
            emit("")
            emit("--- Auf dem Server löschen: " + ", ".join(auswahl))
            try:
                server = ablauf.Runner(log=emit).server()
                emit("Sehe nach, was auf dem Server liegt ...")
                befunde = server.product_inventory(
                    stand.depot_path(), stand.product_prefix(), auswahl, log=emit)
                for befund in befunde:
                    emit("  %s: %d Eintrag/Eintraege, %d Client(s)%s" % (
                        befund["produkt"], len(befund["eintraege"]),
                        befund.get("clients", 0),
                        ", im Depot" if befund.get("im_depot") else ""))

                antwort = loesch_anfrage(befunde)
                if antwort is None:
                    emit("Abgebrochen - es wurde nichts entfernt.")
                    messages.put(("done", "Bereit."))
                    return

                server.product_remove(
                    stand.depot_path(), stand.product_prefix(), auswahl,
                    antwort["teile"], force=antwort["force"], log=emit)
                emit("Fertig.")
            except Exception as exc:  # noqa: BLE001
                emit("FEHLER: " + str(exc))
            messages.put(("done", "Bereit."))

        busy(True, "Serverbestand wird ermittelt ...")
        threading.Thread(target=work, daemon=True).start()

    def hole_serverstand(anlass=""):
        """
        Fragt Depot und Repository auf dem Server ab und legt beides in
        state ab. Laeuft im Arbeitsfaden; die Liste frischt das
        anschliessende "done" auf.

        Fehler landen im Protokoll und nicht als Ausnahme beim Aufrufer:
        ein gescheiterter Abgleich nach dem Einspielen soll den gelungenen
        Lauf davor nicht nachtraeglich wie einen Fehlschlag aussehen lassen.
        """
        emit("")
        emit("--- Serverstand abrufen" + (" (" + anlass + ")" if anlass else ""))
        try:
            server = ablauf.Runner(log=emit).server()
            prefix = stand.product_prefix()
            pfad = stand.depot_path()
            emit("Depot {0} auf {1}, Filter '{2}'".format(
                pfad, server.target, prefix or "(keiner)"))
            produkte, hochgeladen = server.serverstand(pfad, prefix, log=emit)
            tabelle.setze_serverstand(produkte, hochgeladen)
            emit("{0} Produkt(e) auf dem Depot gefunden, {1} im Repository "
                 "auf dem Server.".format(len(produkte), len(hochgeladen)))
            for h in hochgeladen:
                if h.get("problem"):
                    emit("  Repository auf dem Server, " + h["id"] + ": "
                         + h["problem"])
            ohne_version = 0
            for p in produkte:
                version = p.get("version") or ""
                paket = p.get("package_version") or ""
                anzeige = stand.versionsanzeige(version, paket) or "?"
                emit("  {0:<32} {1:<16} {2}".format(
                    p["id"], anzeige, stand.format_zeit(p.get("mtime", 0))))
                if p.get("problem"):
                    ohne_version += 1
                    emit("      ^ " + p["problem"])
            if ohne_version:
                emit("")
                emit("WARNUNG: Bei {0} Produkt(en) konnte die Version auf dem "
                     "Depot nicht gelesen werden - in 'Version Depot' steht "
                     "deshalb '?'. Der Grund steht jeweils darunter."
                     .format(ohne_version))
                emit("Bei 'Zugriff verweigert': das Depot gehoert opsiconfd "
                     "bzw. pcpatch. Der SSH-Benutzer darf das Verzeichnis "
                     "meist auflisten, die control.toml darin aber nicht "
                     "lesen. Abhilfe ueber Gruppenmitgliedschaft oder eine "
                     "Leseberechtigung auf OPSI/.")
            if not prefix:
                emit("Hinweis: in framework.toml ist kein Praefix gesetzt - "
                     "die Liste enthaelt deshalb auch opsis eigene Produkte.")
        except Exception as exc:  # noqa: BLE001
            emit("FEHLER: " + str(exc))

    def do_serverstand():
        """
        Fragt ab, was auf dem Server liegt. Bewusst ein eigener Knopf und
        nicht Teil von "Liste neu lesen": der Abruf braucht eine
        Serververbindung, und das Panel soll auch ohne uneingeschraenkt
        benutzbar bleiben. Nach Hochladen, Bauen und Einspielen ruft
        start() dasselbe von selbst auf.
        """
        def work():
            hole_serverstand()
            messages.put(("done", "Bereit."))

        busy(True, "Serverstand wird abgerufen ...")
        threading.Thread(target=work, daemon=True).start()

    def do_versionen_pruefen():
        """
        Fragt bei den Herstellern nach. Ohne Auswahl laeuft es ueber alle
        Produkte, fuer die eine [source] checkUrl hinterlegt ist - genau
        das ist der uebliche Fall: einmal am Tag wissen wollen, was
        ansteht.
        """
        produkte = [p for p in selected_products()
                    if versioncheck.hat_pruefadresse(p)]
        ohne_adresse = [p for p in selected_products() if p not in produkte]
        if not selected_products():
            produkte = [p for p in stand.list_products() if versioncheck.hat_pruefadresse(p)]
            ohne_adresse = []
        if not produkte:
            messagebox.showinfo(
                "Keine Prüfadresse",
                "Für die Auswahl ist keine Prüfung eingerichtet.\n\n"
                "Dazu gehört in product.toml unter [source] eine checkUrl. "
                "Der Menüpunkt „Produkt → Prüfadresse suchen …“ hilft beim "
                "Eintragen.")
            return
        if ohne_adresse:
            emit("Ohne [source] checkUrl, deshalb übersprungen: "
                 + ", ".join(ohne_adresse))

        def zusammenfassung(geprueft):
            veraltet = []
            for product_id in geprueft:
                info = stand.product_status(product_id)
                zeichen, _tag = stand.vergleich_hersteller(
                    info.get("hersteller", ""), info.get("version", ""))
                if zeichen == stand.V_NEUER[0]:
                    veraltet.append("{0} ({1} -> {2})".format(
                        product_id, info.get("version", "?"),
                        info.get("hersteller", "?")))
            emit("")
            if veraltet:
                emit("{0} Produkt(e) veraltet:".format(len(veraltet)))
                for zeile in veraltet:
                    emit("  " + zeile)
            else:
                emit("Alle geprüften Produkte sind auf dem Stand des Herstellers.")

        start(["check"], produkte=produkte, nachher=zusammenfassung)

    def do_pruefadresse():
        panel_pruefadresse.zeige_pruefadresse(umgebung)

    def do_pubkey():
        try:
            text = ablauf.Runner(log=emit).server().public_key_text()
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
        window = tk.Toplevel(root)
        window.title("SSH Public Key")
        window.geometry("760x360")
        box = scrolledtext.ScrolledText(window, wrap="word", font=("Consolas", 9))
        box.pack(fill="both", expand=True, padx=8, pady=8)
        box.insert("1.0", text)

        def copy():
            root.clipboard_clear()
            root.clipboard_append(text.split("\n\n")[1] if "\n\n" in text else text)
            status_var.set("Public Key in die Zwischenablage kopiert.")

        mit_hinweis(ttk.Button(window, text="Schlüssel kopieren", command=copy),
                    "Kopiert den öffentlichen SSH-Schlüssel in die Zwischenablage, "
                    "damit er auf dem Server in authorized_keys eingetragen werden "
                    "kann.").pack(pady=(0, 8))

    def save_log():
        path = os.path.join(stand.ROOT, "dist", "panel-log.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(log_widget.get("1.0", "end"))
        status_var.set("Protokoll gespeichert: " + path)

    neues_paket = ttk.Button(buttons, text="Neues Paket anlegen",
                             command=do_neues_paket)
    neues_paket.pack(side="left", padx=3)
    bearbeiten = ttk.Button(buttons, text=ablauf.STEP_LABELS["edit"],
                            command=lambda: start(["edit"]))
    bearbeiten.pack(side="left", padx=3)
    mit_hinweis(bearbeiten, ablauf.display_step_hint("edit"))
    mit_hinweis(neues_paket,
                "Legt ein neues Produkt an. Die Installerdatei wird von einer "
                "Adresse geladen oder von diesem Rechner übernommen, analysiert, "
                "und daraus entsteht eine vorbefüllte product.toml.")
    windows_update = ttk.Button(buttons, text="MSU-Update verwalten",
                                command=do_windows_update)
    windows_update.pack(side="left", padx=3)
    mit_hinweis(windows_update,
                "Verwaltet die MSU-Dateien eines Windows-Update-Produkts. Du wählst "
                "ein vorhandenes Produkt oder legst ein neues an und bestätigst "
                "Dateien, Erscheinungsdatum und Ziel-Buildnummer. Mehrere Dateien "
                "sind der Normalfall, weil DISM sich die nötigen "
                "Checkpoint-Updates selbst heraussucht.")
    versionen = ttk.Button(buttons, text=ablauf.STEP_LABELS["check"],
                           command=do_versionen_pruefen)
    versionen.pack(side="left", padx=3)
    mit_hinweis(versionen,
                "Fragt bei den Herstellern nach der aktuellen Version und füllt "
                "die Spalte „Version Hersteller“. Ohne Auswahl laufen alle "
                "Produkte mit hinterlegter [source] checkUrl. Braucht Internet; "
                "das Ergebnis bleibt in check.json und ist danach auch ohne "
                "Verbindung sichtbar.")
    serverstand = ttk.Button(buttons, text="Serverstand abrufen",
                             command=do_serverstand)
    serverstand.pack(side="left", padx=3)
    mit_hinweis(serverstand,
                "Fragt über SSH ab, welche Produkte im Repository auf dem Server "
                "und welche auf dem Depot liegen, jeweils mit Version. Danach "
                "füllen sich die Spalten „Version Server“ und „Version Depot“. "
                "Am Server wird dabei nichts verändert.")
    liste_neu = ttk.Button(buttons, text="Liste neu lesen",
                           command=lambda: refresh_tree())
    liste_neu.pack(side="left", padx=3)
    mit_hinweis(liste_neu, "Liest die lokalen Produktverzeichnisse unter products/ "
                           "neu ein. Dafür wird keine Verbindung zum Server aufgebaut.")

    # Einzelschritte im festen Workflow-Raster:
    # sechs Spalten von links nach rechts (fetch -> ... -> retrieve),
    # zwei Zeilen nach Ort (Rechner/Server). Dadurch bleibt die
    # Reihenfolge lesbar, ohne dass zwei Schritte untereinander liegen.
    state["step_buttons"] = {"edit": bearbeiten}
    gruppen_zeile = {gruppe: index for index, (gruppe, _s) in enumerate(ablauf.STEP_GROUPS)}
    schritt_zeile = {}
    for gruppe, steps in ablauf.STEP_GROUPS:
        for step in steps:
            schritt_zeile[step] = gruppen_zeile[gruppe]

    for zeile, (gruppe, _steps) in enumerate(ablauf.STEP_GROUPS):
        ttk.Label(schritte, text=gruppe).grid(
            row=zeile, column=0, sticky="w", padx=(0, 10), pady=2)

    # Die Gruppenbeschriftung bekommt eine feste Breite, damit die
    # sechs Workflow-Spalten in beiden Zeilen sauber deckungsgleich
    # beginnen.
    schritte.columnconfigure(0, minsize=160)

    for spalte in range(1, len(ablauf.ALL_STEPS) + 1):
        # Gleiche Breite ueber alle Schrittspalten, auch wenn einzelne
        # Zellen absichtlich leer bleiben.
        schritte.columnconfigure(spalte, weight=1, uniform="ablauf", minsize=145)

    for spalte, step in enumerate(ablauf.ALL_STEPS, start=1):
        zeile = schritt_zeile.get(step)
        if zeile is None:
            continue
        knopf = ttk.Button(
            schritte,
            text=ablauf.STEP_LABELS[step],
            command=lambda s=step: start([s]),
            width=18,
        )
        knopf.grid(row=zeile, column=spalte, sticky="ew", padx=4, pady=3)
        mit_hinweis(knopf, ablauf.display_step_hint(step))
        state["step_buttons"][step] = knopf

    # Ganzer Ablauf
    alles = ttk.Button(actions, text="Alles ausführen",
                       command=lambda: start(list(ablauf.DEFAULT_STEPS)))
    alles.pack(side="left", padx=3)
    mit_hinweis(alles, "Führt für alle ausgewählten Produkte nacheinander aus: "
                + ", ".join(ablauf.STEP_LABELS[s] for s in ablauf.DEFAULT_STEPS)
                + ". Auf dem Depot eingespielt wird dabei nichts.")

    alles_publish = ttk.Button(
        actions, text="Alles ausführen und einspielen",
        command=lambda: start(list(ablauf.DEFAULT_STEPS) + ["publish"]))
    alles_publish.pack(side="left", padx=3)
    mit_hinweis(alles_publish,
                "Wie „Alles ausführen“, zusätzlich wird das fertige Paket auf dem "
                "Depot eingespielt. Danach steht es den Clients zur Verfügung.")
    state["ablauf_buttons"] = [alles, alles_publish]
    mit_hinweis(prop_auswahl,
                "Legt fest, welche Vorgabewerte der Properties beim Einspielen auf "
                "dem Depot gelten. Mit keep bleiben die bisherigen Vorgaben des "
                "Depots, nur neue Properties bekommen die aus dem Paket. Mit package "
                "gelten die Vorgaben aus dem Paket, also auch geänderte Vorgaben aus "
                "product.toml. Werte, die einzelnen Clients oder Gruppen gegeben "
                "wurden, bleiben in beiden Fällen erhalten.")
    mit_hinweis(bump_knopf,
                "Erhöht [package] version in der lokalen product.toml jedes "
                "ausgewählten Produkts um 1, unmittelbar bevor hochgeladen wird. "
                "„Paket bauen“ allein erhöht nichts. Hat sich die Produktversion "
                "geändert, beginnt die Paketversion stattdessen wieder bei 1.")
    mit_hinweis(stop_knopf,
                "Bricht den ganzen Lauf nach dem ersten Produkt ab, bei dem ein "
                "Schritt fehlschlägt. Ohne Haken werden die übrigen ausgewählten "
                "Produkte trotzdem bearbeitet.")

    cancel_button = ttk.Button(actions, text="Abbrechen", command=do_cancel,
                               state="disabled")
    cancel_button.pack(side="right", padx=3)
    mit_hinweis(cancel_button, "Beendet den laufenden Schritt und bricht den restlichen "
                               "Ablauf ab. Bereits erledigte Schritte werden nicht "
                               "rückgängig gemacht.")

    # --- Menuezeile ---------------------------------------------------
    # Was hier steht, steht NICHT zusaetzlich als Schaltflaeche: zwei Orte
    # fuer dieselbe Sache waeren schlechter als einer. In der Leiste
    # bleiben die Aktionen des Alltags, ins Menue wandert, was man nach
    # dem Einrichten kaum noch braucht.
    menubar = tk.Menu(root)

    menue_datei = tk.Menu(menubar, tearoff=0)
    menue_datei.add_command(label="Protokoll speichern", command=save_log)
    menue_datei.add_separator()
    menue_datei.add_command(label="Beenden", command=root.destroy)
    menubar.add_cascade(label="Datei", menu=menue_datei)

    menue_produkt = tk.Menu(menubar, tearoff=0)
    menue_produkt.add_command(label="Neues Paket anlegen ...",
                              command=do_neues_paket)
    menue_produkt.add_command(label="MSU-Update verwalten ...",
                              command=do_windows_update)
    menue_produkt.add_separator()
    menue_produkt.add_command(label=ablauf.STEP_LABELS["check"],
                              command=do_versionen_pruefen)
    menue_produkt.add_command(label="Prüfadresse suchen ...",
                              command=do_pruefadresse)
    menue_produkt.add_separator()
    menue_produkt.add_command(label="Liste neu lesen",
                              command=lambda: refresh_tree())
    menubar.add_cascade(label="Produkt", menu=menue_produkt)

    menue_server = tk.Menu(menubar, tearoff=0)
    menue_server.add_command(label="Verbindung testen", command=do_test)
    menue_server.add_command(label="Public Key anzeigen", command=do_pubkey)
    menue_server.add_command(label="Serverstand abrufen", command=do_serverstand)
    menue_server.add_separator()
    menue_server.add_command(label="Server-Ordner bereinigen",
                             command=lambda: start(["cleanup"]))
    # Bewusst ins Menue und nicht in die Knopfleiste: das Einzige im
    # Panel, das etwas unwiederbringlich entfernt. Ein Knopf neben
    # "Liste neu lesen" waere zu leicht zu treffen.
    menue_server.add_command(label="Produkt auf dem Server löschen ...",
                             command=do_loeschen)
    menubar.add_cascade(label="Server", menu=menue_server)

    menue_info = tk.Menu(menubar, tearoff=0)
    menue_info.add_command(
        label="Version anzeigen",
        command=lambda: messagebox.showinfo("Info", stand.projekt_versionsinfo(),
                                            parent=root))
    menubar.add_cascade(label="Info", menu=menue_info)

    root.config(menu=menubar)

    # busy() sperrt Schaltflaechen ueber die Widget-Hierarchie; Menues
    # haengen nicht darin und muessen einzeln genannt werden. Ohne das
    # liesse sich waehrend eines laufenden Vorgangs ein zweiter starten.
    # "Beenden" und "Protokoll speichern" bleiben bedienbar.
    state["menue_eintraege"] = [
        (menue_produkt, "Neues Paket anlegen ..."),
        (menue_produkt, "MSU-Update verwalten ..."),
        (menue_produkt, "Liste neu lesen"),
        (menue_server, "Verbindung testen"),
        (menue_server, "Public Key anzeigen"),
        (menue_server, "Serverstand abrufen"),
        (menue_server, "Server-Ordner bereinigen"),
        (menue_server, "Produkt auf dem Server löschen ..."),
    ]

    # --- Startzustand ------------------------------------------------
    def probe_environment():
        try:
            cfg = ofwhttp.load_config()
        except Exception:  # noqa: BLE001
            cfg = {}
        if not os.path.isfile(ofwhttp.CONFIG_PATH):
            server_var.set("Server: keine config.toml - "
                           "bin/win/config.example.toml kopieren")
        else:
            section = cfg.get("server", {})
            server_var.set("Server: {0}@{1}:{2}".format(
                section.get("user", "?"), section.get("host", "?"),
                section.get("remote_path", "?")))
        mode = transport.detect_mode()
        mode_var.set("Transport: " + transport.mode_description(mode))
        try:
            proxy_var.set("Proxy: " + str(ofwhttp.resolve_proxy(cfg)))
        except Exception as exc:  # noqa: BLE001
            proxy_var.set("Proxy: nicht ermittelbar (" + str(exc) + ")")

    def gleiche_werkzeuge_ab():
        """
        Bringt die Skripte auf dem Server beim Start auf den aktuellen
        Stand - bin/, common/, framework.toml, aber keine Produkte.

        Warum ueberhaupt: "Paket bauen" und "Serverstand abrufen" fuehren
        Skripte aus diesem Repository auf dem Server aus. Liegt dort eine
        aeltere Fassung, laeuft sie stillschweigend - kein Fehler, nur
        ein falsches Ergebnis. Die Werkzeuge sind rund 1 MB gegenueber
        1,2 GB unter products/, der Abgleich kostet also nichts.

        Gemeldet wird nur, wenn tatsaechlich etwas uebertragen wurde.
        Ohne Serververbindung bleibt es still: das Panel soll auch ohne
        Server uneingeschraenkt benutzbar sein, und der Verbindungstest
        ist ein eigener Knopf.
        """
        def work():
            try:
                runner = ablauf.Runner(log=lambda _zeile: None)
                server = runner.server()
                lokal = transport.tool_manifest()
                entfernt = server.read_tool_manifest()
                neu, geaendert, entfallen = transport.manifest_unterschied(
                    lokal, entfernt)
                if not (neu or geaendert or entfallen):
                    return

                # Erst uebertragen, dann melden. Andernfalls stuende bei
                # einem Abbruch eine Meldung im Protokoll ueber etwas,
                # das gar nicht stattgefunden hat.
                server.sync_tools(log=lambda _zeile: None, manifest=lokal)

                emit("")
                if not entfernt:
                    emit("--- Server-Werkzeuge erstmalig uebertragen "
                         "({0} Dateien)".format(len(lokal)))
                else:
                    emit("--- Server-Werkzeuge aktualisiert")
                    for pfad in geaendert:
                        emit("    geaendert: " + pfad)
                    for pfad in neu:
                        emit("    neu      : " + pfad)
                    for pfad in entfallen:
                        emit("    entfaellt: " + pfad)
                emit("")
            except Exception:  # noqa: BLE001 - ohne Server bleibt es still
                return

        threading.Thread(target=work, daemon=True).start()

    def stelle_startgeometrie_sicher():
        """
        Stellt sicher, dass beim ersten Anzeigen genug Hoehe fuer die
        Statuszeile vorhanden ist. Auf manchen Systemen liegt die
        tatsaechliche Mindesthoehe nach DPI-/Font-Skalierung minimal
        ueber der festen Startgeometrie.
        """
        root.update_idletasks()
        req_breite = root.winfo_reqwidth()
        req_hoehe = root.winfo_reqheight()
        breite = max(root.winfo_width(), req_breite, 900)
        hoehe = max(root.winfo_height(), req_hoehe, 600)
        root.geometry("{0}x{1}".format(breite, hoehe))
        root.minsize(max(1024, req_breite), max(800, req_hoehe))

    stelle_startgeometrie_sicher()
    refresh_tree()
    probe_environment()
    gleiche_werkzeuge_ab()
    emit(stand.projekt_name() + " bereit.")
    emit("Produkte oben auswählen (Mehrfachauswahl mit Strg), dann einen "
         "Schritt oder 'Alles ausführen'.")
    emit("")
    drain()
    root.mainloop()
    return 0


def main(argv):
    if "--cli" in argv or "--help" in argv or "-h" in argv:
        if "--help" in argv or "-h" in argv:
            print(__doc__)
            print("Schritte: " + ", ".join(ablauf.ALL_STEPS))
            return 0
        return ablauf.run_cli(argv[1:])
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
