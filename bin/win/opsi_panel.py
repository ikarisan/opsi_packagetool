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

  panel_status.py        was vorliegt - Projekt, Produkte, Versionen
  panel_runner.py       was getan wird - Schritte, Runner, --cli
  panel_widgets.py    Widgets ohne Produktwissen
  panel_table.py      die Produktliste mit ihrem Zustand
  panel_review.py       das Fenster nach dem Analysieren
  panel_package.py        neues Produkt anlegen
  panel_msu.py          Windows-Update-Produkte verwalten
  panel_checkurl.py Pruefadresse suchen und eintragen
  panel_downloadurl.py  Download-Adresse ermitteln statt fest eintragen
  panel_remove.py     Produkt auf dem Server entfernen

Die Dialoge bekommen ueber bausteine.Umgebung die Handvoll Dinge, die sie
vom Fenster brauchen. Damit kennt das Fenster seine Dialoge, aber kein
Dialog das Fenster.
"""

import os
import sys
import threading
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import logfile                         # noqa: E402
import ofwhttp                         # noqa: E402
import panel_runner as runner_mod      # noqa: E402
import panel_widgets as widgets_mod    # noqa: E402
import panel_remove                    # noqa: E402
import panel_msu                       # noqa: E402
import panel_package                   # noqa: E402
import panel_checkurl                  # noqa: E402
import panel_downloadurl               # noqa: E402
import panel_pending                   # noqa: E402
import panel_review                    # noqa: E402
import panel_status as status          # noqa: E402
import panel_table                     # noqa: E402
import transport                       # noqa: E402
import versioncheck                    # noqa: E402


# Ohne Konsole - gestartet ueber opsi_panel.pyw oder mit pythonw.exe -
# sind sys.stdout und sys.stderr None. Eine der vielen Vorgaben log=print
# wuerde dann mit AttributeError abbrechen, ausgerechnet im Fehlerfall.
# Die Oberflaeche schreibt ohnehin ins Protokollfenster, nicht auf die
# Konsole; hier fehlt also nur ein Ziel, das die Reste aufnimmt.
if sys.stdout is None or sys.stderr is None:
    _nirgendwo = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or _nirgendwo
    sys.stderr = sys.stderr or _nirgendwo

# Die Oberflaeche benutzt Umlaute. Damit dieselben Texte im kopflosen
# Betrieb nicht an der Kodierung der Windows-Konsole scheitern, wird die
# Ausgabe auf UTF-8 gestellt; errors="replace" verhindert, dass ein
# einzelnes Zeichen einen ganzen Lauf abbricht.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass




# =====================================================================
# Oberflaeche
# =====================================================================

def run_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    # Als Erstes, noch vor dem Fenster: alles, was danach ins Protokoll
    # geht, soll auch in der Datei stehen. main() hat die Sitzung in aller
    # Regel schon geoeffnet, das Oeffnen ist mehrfach aufrufbar und
    # liefert dann dieselbe Datei - wer run_gui() unmittelbar aufruft,
    # steht damit trotzdem nicht ohne Protokoll da.
    logfile.open_session()

    messages = queue.Queue()
    root = tk.Tk()
    root.title(status.project_name())
    root.geometry("1280x800")
    root.minsize(1280, 800)

    # Was das Fenster selbst im Auge behaelt. Alles, was zur Produktliste
    # gehoert - Serverstand, Sortierung, Pfeilbilder -, haelt die Tabelle.
    state = {
        "worker": None,
        "runner": None,
        "busy": False,
        "owner": None,
        "cancelled": False,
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
    background = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
    split = tk.PanedWindow(root, orient="vertical", sashwidth=8, sashrelief="flat",
                             showhandle=False, background=background,
                             borderwidth=0)
    split.pack(fill="both", expand=True)
    upper_pane = ttk.Frame(split)
    bottom = ttk.Frame(split)
    split.add(upper_pane, stretch="always", minsize=220)
    split.add(bottom, stretch="never", minsize=120)

    # --- Produktliste ------------------------------------------------
    middle = ttk.Frame(upper_pane, padding=(10, 0))
    middle.pack(fill="both", expand=True)

    # Die Liste haelt ihren Zustand selbst: Serverstand, Sortierung,
    # Pfeilbilder. Der Rueckruf steht weiter unten und kommt deshalb
    # als Lambda herein.
    table = panel_table.ProductTable(
        middle, on_selection=lambda: refresh_buttons())
    refresh_tree = table.refresh
    selected_products = table.selection
    selection_only_server = table.only_server_from_selected

    # --- Optionen ----------------------------------------------------
    options = ttk.LabelFrame(upper_pane, text="Optionen", padding=(10, 6))
    options.pack(fill="x", padx=10, pady=(8, 4))

    bump_var = tk.BooleanVar(value=False)
    stop_var = tk.BooleanVar(value=False)
    prop_var = tk.StringVar(value="keep")

    bump_button = ttk.Checkbutton(options, text="Paketversion beim Hochladen erhöhen",
                                 variable=bump_var)
    bump_button.grid(row=0, column=0, sticky="w", padx=(0, 20))
    stop_button = ttk.Checkbutton(options, text="bei Fehler ganz abbrechen",
                                 variable=stop_var)
    stop_button.grid(row=0, column=1, sticky="w", padx=(0, 20))
    ttk.Label(options, text="Properties beim Einspielen:").grid(row=0, column=2, sticky="e")
    prop_selection = ttk.Combobox(options, textvariable=prop_var, width=10, state="readonly",
                                values=runner_mod.PROPERTIES_MODES)
    prop_selection.grid(row=0, column=3, sticky="w")

    # --- Aktionen ----------------------------------------------------
    # Zwei Gruppen, geordnet nach dem Ort: was auf diesem Rechner
    # passiert und was auf dem Server. Dadurch bleiben die
    # Beschriftungen kurz, ohne mehrdeutig zu werden.
    steps_frame = ttk.LabelFrame(upper_pane, text="Einzelschritte", padding=(10, 6))
    steps_frame.pack(fill="x", padx=10, pady=(4, 4))

    actions = ttk.Frame(upper_pane, padding=(10, 4))
    actions.pack(fill="x")

    progress = ttk.Progressbar(upper_pane, mode="indeterminate")
    progress.pack(fill="x", padx=10, pady=(0, 4))

    # --- Protokoll ---------------------------------------------------
    log_frame = ttk.LabelFrame(bottom, text="Protokoll", padding=(6, 4))
    log_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    log_indicator = ttk.Label(root, text="Dateiprotokoll wird geprueft ...",
                              wraplength=1100, justify="left")
    log_indicator.pack(fill="x", side="bottom", padx=10, pady=(0, 4))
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
    log_view = widgets_mod.LogView(log_widget, log_indicator)
    log_controls = ttk.Frame(log_frame)
    log_controls.pack(fill="x", pady=(4, 0))

    wrap_var = tk.BooleanVar(value=False)

    def set_log_wrap():
        if wrap_var.get():
            log_widget.configure(wrap="word")
            if log_x.winfo_manager():
                log_x.pack_forget()
        else:
            log_widget.configure(wrap="none")
            if not log_x.winfo_manager():
                log_x.pack(side="bottom", fill="x")

    wrap = ttk.Checkbutton(
        log_controls,
        text="Zeilen umbrechen",
        variable=wrap_var,
        command=set_log_wrap,
    )
    wrap.pack(side="left")
    ttk.Button(log_controls, text="Anzeige leeren",
               command=log_view.clear).pack(side="right")

    status_var = tk.StringVar(value="Bereit.")
    ttk.Label(root, textvariable=status_var, relief="sunken",
              anchor="w", padding=(6, 2)).pack(fill="x", side="bottom")

    # Der Text, zu dem die Statuszeile zurueckkehrt, wenn die Maus eine
    # Schaltflaeche wieder verlaesst.
    state["idle_text"] = "Bereit."

    # Hinweise stehen in der Statuszeile UND als kleines Fenster am
    # Mauszeiger - die Statuszeile ist einzeilig und schneidet lange
    # Erklaerungen ab.
    status_pair = (status_var.set, lambda: status_var.set(state["idle_text"]))

    def with_note(widget, text):
        """
        Laengere Erklaerung, solange die Maus auf dem Bedienelement steht.
        Damit koennen die Beschriftungen kurz bleiben, ohne dass jemand
        raten muss, was ein Knopf tut.
        """
        widgets_mod.Tooltip(widget, text, status_pair)
        return widget

    with_note(wrap,
                "Bricht lange Zeilen im Protokoll am Fensterrand um. Ohne Haken "
                "bleibt jede Meldung in einer Zeile und lässt sich waagerecht rollen.")
    table.notes(status_pair)

    def emit(line):
        # Datei und Fenster unter demselben Schloss: sonst koennten beide
        # Protokolle derselben Sitzung verschiedene Reihenfolgen zeigen,
        # sobald zwei Arbeitsfaeden gleichzeitig melden. Geschrieben wird
        # hier und nicht in drain(), weil der Zeitstempel dann der
        # Entstehungszeit entspricht und die Zeile einen Absturz ueberlebt
        # - drain() laeuft erst 120 ms spaeter, und waehrend eines
        # Bestaetigungsfensters minutenlang gar nicht.
        line = logfile.entry(line)
        with logfile.LOCK:
            logfile.write(line)
            messages.put(line)

    def delete_request(findings):
        """Wie review_request, nur fuer das Loeschfenster."""
        event = threading.Event()
        box = {"value": None}
        messages.put(("loeschen", findings, event, box))
        event.wait()
        return box["value"]

    def review_request(check_result):
        """
        Wird im Arbeitsthread aufgerufen und blockiert dort, bis der
        Benutzer das Fenster geschlossen hat. Das Fenster selbst baut
        drain() im Hauptthread - Tk ist nicht threadsicher.
        """
        event = threading.Event()
        box = {"value": None}
        messages.put(("review", check_result, event, box))
        event.wait()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def report_callback_exception(exc_type, exc, tb):
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        emit("FEHLER im Fenster:\n" + details)
        messagebox.showerror("Fehler im Fenster", str(exc), parent=root)

    root.report_callback_exception = report_callback_exception

    def drain():
        try:
            drain_messages()
        except Exception:
            root.report_callback_exception(*sys.exc_info())
        finally:
            try:
                log_view.refresh_status()
            finally:
                root.after(120, drain)

    def drain_messages():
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
                    if len(line) == 3:
                        finish_task(line[1], line[2])
                    else:
                        emit("WARNUNG: Abschlussmeldung ohne Auftragskennung verworfen.")
                elif line[0] == "transport":
                    # Nachgereicht von probe_environment(), sobald WSL
                    # geantwortet hat. Bis dahin steht "wird ermittelt ...".
                    mode_var.set("Transport: " + line[1])
                elif line[0] == "loeschen":
                    _tag, findings, event, box = line
                    try:
                        box["value"] = panel_remove.show_delete(root, findings)
                    finally:
                        event.set()
                elif line[0] == "review":
                    # Der Arbeitsthread wartet auf das Ereignis. Das
                    # Fenster darf nur hier entstehen, deshalb der Umweg
                    # ueber die Queue.
                    _tag, check_result, event, box = line
                    try:
                        box["value"] = panel_review.show_review(root, check_result)
                    except Exception as error:
                        box["error"] = error
                        raise
                    finally:
                        event.set()
                continue
            log_view.append(line)

    def all_buttons(container):
        """Alle Buttons unterhalb eines Containers, beliebig tief - auch
        Menueknoepfe wie "Ausstehendes", die keine ttk.Button sind."""
        found = []
        for child in container.winfo_children():
            if isinstance(child, (ttk.Button, ttk.Menubutton)):
                found.append(child)
            found.extend(all_buttons(child))
        return found

    def busy(flag, text=None):
        state["busy"] = flag
        # Die Schritt-Schaltflaechen liegen in verschachtelten Rahmen,
        # deshalb rekursiv suchen. Separatoren und Beschriftungen kennen
        # kein -state und werden ausgelassen.
        for button in (all_buttons(steps_frame)
                      + all_buttons(actions)
                      + all_buttons(buttons)):
            if button is cancel_button:
                continue
            button.configure(state="disabled" if flag else "normal")
        for menu, entry in state.get("menu_entries", []):
            menu.entryconfigure(entry, state="disabled" if flag else "normal")
        cancel_button.configure(state="normal" if flag else "disabled")
        if flag:
            progress.start(12)
        else:
            progress.stop()
        if text:
            state["idle_text"] = text
            status_var.set(text)

    def begin_task(text):
        if state["busy"] or state["owner"] is not None:
            emit("Es läuft bereits eine Aufgabe.")
            return None
        owner = object()
        state["owner"] = owner
        state["cancelled"] = False
        busy(True, text)
        return owner

    def finish_task(owner, text="Bereit."):
        if owner is not state["owner"] or owner is None:
            emit("WARNUNG: Fremde oder veraltete Abschlussmeldung verworfen.")
            return False
        state["owner"] = None
        state["worker"] = None
        state["runner"] = None
        busy(False, text)
        refresh_tree()
        refresh_buttons()
        return True

    def refresh_buttons(*_event):
        """
        Graut die Schritte aus, die ein lokales Produktverzeichnis
        brauchen, sobald ausschliesslich Server-Zeilen ausgewaehlt sind.
        Bei gemischter Auswahl bleiben sie bedienbar - die Server-Zeilen
        werden dann uebersprungen, statt die anderen Produkte zu blockieren.
        """
        if state["busy"] or (state["worker"] and state["worker"].is_alive()):
            return
        lock = selection_only_server()
        for step in runner_mod.NEEDS_LOCAL:
            button = state["step_buttons"].get(step)
            if button is not None:
                button.configure(state="disabled" if lock else "normal")
        # "Von URL laden" braucht eine Adresse. Hat keines der gewaehlten
        # Produkte eine (Spalte URL: –), gaebe der Klick nur eine Meldung.
        # Ohne Auswahl bleibt der Knopf bedienbar - dann erklaert start(),
        # dass etwas auszuwaehlen ist.
        fetch_button = state["step_buttons"].get("fetch")
        if fetch_button is not None and not lock and table.selection():
            fetch_button.configure(
                state="normal" if table.can_fetch() else "disabled")
        for button in state.get("runner_buttons", []):
            button.configure(state="disabled" if lock else "normal")

    # Der Draht zu den Dialogen in den panel_*-Modulen. Erst hier zu
    # haben, weil alle Teile beisammen sein muessen - emit, busy und
    # die Rueckrufe stehen oben.
    env = widgets_mod.Env(
        root=root, emit=emit, begin=begin_task, finish=finish_task, messages=messages,
        with_note=with_note, refresh_tree=refresh_tree,
        selected_products=selected_products,
        review_request=review_request)

    def start(steps, need_selection=True, products=None, after=None, bump=None,
              require_new_version=False):
        """
        products: ausdrueckliche Liste statt der Auswahl im Baum - fuer
        Aktionen, die ohne Auswahl sinnvoll ueber alles laufen.
        after: laeuft im Arbeitsfaden nach dem Durchgang, fuer eine
        abschliessende Zeile im Protokoll.
        bump: None = der Haken "Paketversion erhoehen"; False schaltet ihn
        fuer diesen Lauf ab (Ausstehendes - sonst bekaeme jedes Produkt
        der Liste eine zusaetzliche Paketversion).
        require_new_version: ein Produkt ueberspringen, dessen geladene
        Datei keine neue Version hat (Runner.skip_unchanged_version()).
        """
        if state["busy"] or (state["worker"] and state["worker"].is_alive()):
            messagebox.showinfo("Läuft bereits",
                                "Es läuft noch eine Aktion. Bitte abwarten "
                                "oder abbrechen.")
            return
        products_to_run = (list(products) if products is not None
                           else selected_products())
        if need_selection and not products_to_run:
            if selection_only_server():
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

        runner = runner_mod.Runner(log=emit, bump=bump_var.get() if bump is None else bump,
                        properties=prop_var.get(), stop_on_error=stop_var.get(),
                        review_hook=review_request,
                        require_new_version=require_new_version)
        owner = begin_task("Läuft: " + ", ".join(
            runner_mod.display_step_label(s) for s in steps))
        if owner is None:
            return
        state["runner"] = runner

        def work():
            # Die grobe Kennung fuers Protokoll; die einzelnen Schritte
            # setzen darunter ihre eigene (panel_runner._execute).
            logfile.set_action(steps[0] if len(steps) == 1 else "run")
            try:
                runner.run(products_to_run, list(steps))
                # Im selben Arbeitsfaden und vor "done": das anschliessende
                # Auffrischen der Liste zeigt dann schon den neuen Stand.
                if after is not None and not runner.stop_flag.is_set():
                    after(products_to_run)
            except Exception:  # noqa: BLE001 - nie stumm scheitern
                emit("FEHLER: unerwarteter Abbruch")
                for line in traceback.format_exc().splitlines():
                    emit("  " + line)
            finally:
                if runner_mod.server_sync_needed(
                        steps, [], server_may_have_changed=runner.server_may_have_changed):
                    if runner.stop_flag.is_set():
                        mark_server_unknown("Abbruch nach moeglicher Serveraenderung")
                    else:
                        fetch_server_status("nach abgeschlossenem Lauf oder Teilfehler")

        state["worker"] = env.start(owner, work)

    def do_cancel():
        state["cancelled"] = True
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
        owner = begin_task("Verbindungstest läuft ...")
        if owner is None:
            return
        def work():
            logfile.set_action("conntest")
            emit("")
            emit("--- Verbindungstest")
            # Der Internettest ist abgeschaltet, solange [proxy]
            # internet_test nicht ausdruecklich true ist: Er sagt nur, ob
            # eine einzelne Seite erreichbar ist, und kostet am Rechner
            # ohne Internet jedes Mal eine Zeitueberschreitung.
            internet = False
            try:
                http_cfg = ofwhttp.load_config()
                wanted = (http_cfg.get("proxy") or {}).get("internet_test", False)
                if isinstance(wanted, bool):
                    internet = wanted
                else:
                    emit("WARNUNG: [proxy] internet_test muss true oder false sein "
                         "- der Internettest entfaellt.")
            except Exception as exc:  # noqa: BLE001
                emit("WARNUNG: config.toml nicht lesbar, der Internettest entfaellt: "
                     + str(exc))
            extra = 1 if internet else 0
            server = None
            test_count = 1 + extra
            try:
                server = runner_mod.Runner(log=emit).server()
                test_count = (2 if server.mode == "rsync" else 1) + extra
                emit("[1/{0}] Windows-SSH nach ".format(test_count) + server.target)
                server.test(log=emit)
                emit("      Windows-SSH: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      Windows-SSH FEHLER: " + str(exc))
            if state["cancelled"]:
                return
            if server is not None and server.mode == "rsync":
                try:
                    emit("[2/{0}] WSL-SSH fuer rsync nach ".format(test_count)
                         + server.target)
                    server.test_wsl(log=emit)
                    emit("      WSL-SSH/rsync: in Ordnung")
                except Exception as exc:  # noqa: BLE001
                    emit("      WSL-SSH/rsync FEHLER: " + str(exc))
            if state["cancelled"] or not internet:
                return
            try:
                proxy = ofwhttp.resolve_proxy(http_cfg)
                emit("[{0}/{0}] Internetzugang ueber: ".format(test_count) + str(proxy))
                ofwhttp.resolve_final_url("https://www.google.com/", http_cfg)
                emit("      Internet: in Ordnung")
            except Exception as exc:  # noqa: BLE001
                emit("      Internet FEHLER: " + str(exc))

        env.start(owner, work)

    def do_new_package():
        if state["busy"]:
            emit("Es läuft bereits eine Aufgabe.")
            return
        panel_package.show_new_package(env)

    def do_windows_update():
        if state["busy"]:
            emit("Es läuft bereits eine Aufgabe.")
            return
        panel_msu.show_msu(env)

    def do_delete():
        """
        Entfernt die ausgewaehlten Produkte vom Server.

        Zwei Gaenge: erst nachsehen, was da ist und wie viele Clients
        betroffen sind, dann vorlegen, dann loeschen. Das Nachsehen
        braucht den Server, das Fenster den Hauptthread - deshalb der
        Umweg ueber delete_request().
        """
        selection = table.selection_with_server()
        if not selection:
            messagebox.showinfo(
                "Nichts ausgewählt",
                "Bitte in der Liste die Produkte auswählen, die auf dem "
                "Server verschwinden sollen.")
            return

        owner = begin_task("Serverbestand wird ermittelt ...")
        if owner is None:
            return
        def work():
            logfile.set_action("remove")
            emit("")
            emit("--- Auf dem Server löschen: " + ", ".join(selection))
            changed = False
            try:
                server = runner_mod.Runner(log=emit).server()
                emit("Sehe nach, was auf dem Server liegt ...")
                findings = server.product_inventory(
                    status.depot_path(), status.product_prefix(), selection, log=emit)
                for finding in findings:
                    emit("  %s: %d Eintrag/Eintraege, %d Client(s)%s" % (
                        finding["product"], len(finding["entries"]),
                        finding.get("clients", 0),
                        ", im Depot" if finding.get("in_depot") else ""))

                response = delete_request(findings)
                if response is None:
                    emit("Abgebrochen - es wurde nichts entfernt.")
                    return

                changed = True
                server.product_remove(
                    status.depot_path(), status.product_prefix(), selection,
                    response["parts"], force=response["force"], log=emit)
                emit("Fertig.")
            except Exception as exc:  # noqa: BLE001
                emit("FEHLER: " + str(exc))
            finally:
                if changed:
                    if state["cancelled"]:
                        mark_server_unknown("Abbruch beim Entfernen")
                    else:
                        fetch_server_status("nach Entfernen oder Teilfehler")

        env.start(owner, work)

    def mark_server_unknown(reason):
        table.invalidate_server_status()
        emit("WARNUNG: Serverstand unbekannt (" + reason + "); bitte erneut abrufen.")

    def fetch_server_status(trigger=""):
        """
        Fragt Depot und Repository auf dem Server ab und legt beides in
        state ab. Laeuft im Arbeitsfaden; die Liste frischt das
        anschliessende "done" auf.

        Fehler landen im Protokoll und nicht als Ausnahme beim Aufrufer:
        ein gescheiterter Abgleich nach dem Einspielen soll den gelungenen
        Lauf davor nicht nachtraeglich wie einen Fehlschlag aussehen lassen.
        """
        emit("")
        emit("--- Serverstand abrufen" + (" (" + trigger + ")" if trigger else ""))
        try:
            server = runner_mod.Runner(log=emit).server()
            prefix = status.product_prefix()
            path = status.depot_path()
            emit("Depot {0} auf {1}, Filter '{2}'".format(
                path, server.target, prefix or "(keiner)"))
            products, uploaded = server.server_status(path, prefix, log=emit)
            table.set_server_status(products, uploaded)
            # Die Liste gehoert zusammen und entsteht in einem Zug: im
            # Protokoll wird daraus ein einziger Satz mit Folgezeilen,
            # statt 27 Wiederholungen desselben Kopfes. Im Fenster
            # aendert sich nichts.
            without_version = 0
            with logfile.block():
                emit("{0} Produkt(e) auf dem Depot gefunden, {1} im Repository "
                     "auf dem Server.".format(len(products), len(uploaded)))
                for h in uploaded:
                    if h.get("problem"):
                        emit("  Repository auf dem Server, " + h["id"] + ": "
                             + h["problem"])
                for p in products:
                    version = p.get("version") or ""
                    package = p.get("package_version") or ""
                    display = status.version_display(version, package) or "?"
                    emit("  {0:<32} {1:<16} {2}".format(
                        p["id"], display, status.format_time(p.get("mtime", 0))))
                    if p.get("problem"):
                        without_version += 1
                        emit("      ^ " + p["problem"])
            if without_version:
                emit("")
                emit("WARNUNG: Bei {0} Produkt(en) konnte die Version auf dem "
                     "Depot nicht gelesen werden - in 'Version Depot' steht "
                     "deshalb '?'. Der Grund steht jeweils darunter."
                     .format(without_version))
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
            mark_server_unknown("Abruf fehlgeschlagen")

    def do_server_status():
        """
        Fragt ab, was auf dem Server liegt. Bewusst ein eigener Knopf und
        nicht Teil von "Liste neu lesen": der Abruf braucht eine
        Serververbindung, und das Panel soll auch ohne uneingeschraenkt
        benutzbar bleiben. Nach Hochladen, Bauen und Einspielen ruft
        start() dasselbe von selbst auf.
        """
        owner = begin_task("Serverstand wird abgerufen ...")
        if owner is None:
            return
        def work():
            logfile.set_action("serverstatus")
            fetch_server_status()

        env.start(owner, work)

    def do_versions_check():
        """
        Fragt bei den Herstellern nach. Ohne Auswahl laeuft es ueber alle
        Produkte, fuer die eine [source] checkUrl hinterlegt ist - genau
        das ist der uebliche Fall: einmal am Tag wissen wollen, was
        ansteht. Dazu kommen Produkte, die nur eine Regel fuer die
        Download-Adresse haben (urlRegex): die wird hier mit geprueft.
        """
        products = [p for p in selected_products()
                    if versioncheck.is_checkable(p)]
        without_url = [p for p in selected_products() if p not in products]
        if not selected_products():
            products = [p for p in status.list_products() if versioncheck.is_checkable(p)]
            without_url = []
        if not products:
            messagebox.showinfo(
                "Keine Prüfadresse",
                "Für die Auswahl ist keine Prüfung eingerichtet.\n\n"
                "Dazu gehört in product.toml unter [source] eine checkUrl. "
                "Der Menüpunkt „Produkt → Prüfadresse suchen …“ hilft beim "
                "Eintragen.")
            return
        if without_url:
            emit("Ohne [source] checkUrl, deshalb übersprungen: "
                 + ", ".join(without_url))

        def summary(checked):
            stale, current, unknown = status.vendor_summary(checked)
            emit("")
            with logfile.block():
                if stale:
                    emit("{0} Produkt(e) veraltet:".format(len(stale)))
                    for line in stale:
                        emit("  " + line)
                emit("{0} Produkt(e) ohne neueren Herstellerstand.".format(len(current)))
                if unknown:
                    emit("WARNUNG: Herstellerstand unbekannt: " + ", ".join(unknown))

        start(["check"], products=products, after=summary)

    def do_check_url():
        if state.get("busy", False):
            emit("Es läuft bereits eine Aufgabe.")
            return
        panel_checkurl.show_check_url(env)

    def do_download_url():
        if state.get("busy", False):
            emit("Es läuft bereits eine Aufgabe.")
            return
        panel_downloadurl.show_download_url(env)

    def do_pubkey():
        try:
            text = runner_mod.Runner(log=emit).server().public_key_text()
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

        with_note(ttk.Button(window, text="Schlüssel kopieren", command=copy),
                    "Kopiert den öffentlichen SSH-Schlüssel in die Zwischenablage, "
                    "damit er auf dem Server in authorized_keys eingetragen werden "
                    "kann.").pack(pady=(0, 8))

    def save_log():
        path = filedialog.asksaveasfilename(
            parent=root, title="Protokoll exportieren",
            initialdir=logfile.logs_dir(), initialfile=logfile.export_name(),
            defaultextension=".txt", filetypes=[("Klartext", "*.txt")],
            confirmoverwrite=False)
        if not path:
            return
        try:
            log_view.export(path)
        except OSError as exc:
            messagebox.showerror("Protokollexport",
                                 "Export nicht abgeschlossen:\n" + path + "\n\n" + str(exc),
                                 parent=root)
            return
        status_var.set("Protokoll gespeichert: " + path)

    def open_logs_dir():
        """
        Zeigt den Protokollordner im Explorer. Ohne das sucht die
        Sitzungsdatei niemand - sie entsteht unsichtbar im Hintergrund.
        """
        path = logfile.logs_dir()
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # noqa: S606 - Windows-Oberflaeche
        except (OSError, AttributeError) as exc:
            messagebox.showerror("Protokollordner",
                                 "Der Ordner lässt sich nicht öffnen:\n"
                                 + path + "\n\n" + str(exc), parent=root)

    def close_panel():
        logfile.close()
        notices = logfile.take_notices()
        if notices:
            messagebox.showwarning("Dateiprotokoll",
                                   "\n\n".join(notice.describe() for notice in notices),
                                   parent=root)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_panel)

    new_package = ttk.Button(buttons, text="Neues Paket anlegen",
                             command=do_new_package)
    new_package.pack(side="left", padx=3)
    edit = ttk.Button(buttons, text=runner_mod.STEP_LABELS["edit"],
                            command=lambda: start(["edit"]))
    edit.pack(side="left", padx=3)
    with_note(edit, runner_mod.display_step_hint("edit"))
    with_note(new_package,
                "Legt ein neues Produkt an. Die Installerdatei wird von einer "
                "Adresse geladen oder von diesem Rechner übernommen, analysiert, "
                "und daraus entsteht eine vorbefüllte product.toml.")
    windows_update = ttk.Button(buttons, text="MSU-Update verwalten",
                                command=do_windows_update)
    windows_update.pack(side="left", padx=3)
    with_note(windows_update,
                "Verwaltet die MSU-Dateien eines Windows-Update-Produkts. Du wählst "
                "ein vorhandenes Produkt oder legst ein neues an und bestätigst "
                "Dateien, Erscheinungsdatum und Ziel-Buildnummer. Mehrere Dateien "
                "sind der Normalfall, weil DISM sich die nötigen "
                "Checkpoint-Updates selbst heraussucht.")
    versions = ttk.Button(buttons, text=runner_mod.STEP_LABELS["check"],
                           command=do_versions_check)
    versions.pack(side="left", padx=3)
    with_note(versions,
                "Fragt bei den Herstellern nach der aktuellen Version und füllt "
                "die Spalte „Version Hersteller“. Ohne Auswahl laufen alle "
                "Produkte mit hinterlegter [source] checkUrl. Braucht Internet; "
                "das Ergebnis bleibt in check.json und ist danach auch ohne "
                "Verbindung sichtbar.")
    server_status = ttk.Button(buttons, text="Serverstand abrufen",
                             command=do_server_status)
    server_status.pack(side="left", padx=3)
    with_note(server_status,
                "Fragt über SSH ab, welche Produkte im Repository auf dem Server "
                "und welche auf dem Depot liegen, jeweils mit Version. Danach "
                "füllen sich die Spalten „Version Server“ und „Version Depot“. "
                "Am Server wird dabei nichts verändert.")
    items_new = ttk.Button(buttons, text="Liste neu lesen",
                           command=lambda: refresh_tree())
    items_new.pack(side="left", padx=3)
    with_note(items_new, "Liest die lokalen Produktverzeichnisse unter products/ "
                           "neu ein. Dafür wird keine Verbindung zum Server aufgebaut.")

    # Einzelschritte im festen Workflow-Raster:
    # sechs Spalten von links nach rechts (fetch -> ... -> retrieve),
    # zwei Zeilen nach Ort (Rechner/Server). Dadurch bleibt die
    # Reihenfolge lesbar, ohne dass zwei Schritte untereinander liegen.
    state["step_buttons"] = {"edit": edit}
    groups_line = {group: index for index, (group, _s) in enumerate(runner_mod.STEP_GROUPS)}
    step_line = {}
    for group, steps in runner_mod.STEP_GROUPS:
        for step in steps:
            step_line[step] = groups_line[group]

    for line, (group, _steps) in enumerate(runner_mod.STEP_GROUPS):
        ttk.Label(steps_frame, text=group).grid(
            row=line, column=0, sticky="w", padx=(0, 10), pady=2)

    # Die Gruppenbeschriftung bekommt eine feste Breite, damit die
    # sechs Workflow-Spalten in beiden Zeilen sauber deckungsgleich
    # beginnen.
    steps_frame.columnconfigure(0, minsize=160)

    for column in range(1, len(runner_mod.ALL_STEPS) + 1):
        # Gleiche Breite ueber alle Schrittspalten, auch wenn einzelne
        # Zellen absichtlich leer bleiben.
        steps_frame.columnconfigure(column, weight=1, uniform="ablauf", minsize=145)

    for column, step in enumerate(runner_mod.ALL_STEPS, start=1):
        line = step_line.get(step)
        if line is None:
            continue
        button = ttk.Button(
            steps_frame,
            text=runner_mod.STEP_LABELS[step],
            command=lambda s=step: start([s]),
            width=18,
        )
        button.grid(row=line, column=column, sticky="ew", padx=4, pady=3)
        with_note(button, runner_mod.display_step_hint(step))
        state["step_buttons"][step] = button

    # Ganzer Ablauf
    everything = ttk.Button(actions, text="Alles ausführen",
                       command=lambda: start(list(runner_mod.DEFAULT_STEPS)))
    everything.pack(side="left", padx=3)
    with_note(everything, "Führt für alle ausgewählten Produkte nacheinander aus: "
                + ", ".join(runner_mod.STEP_LABELS[s] for s in runner_mod.DEFAULT_STEPS)
                + ". Auf dem Depot eingespielt wird dabei nichts.")

    everything_publish = ttk.Button(
        actions, text="Alles ausführen und einspielen",
        command=lambda: start(list(runner_mod.DEFAULT_STEPS) + ["publish"]))
    everything_publish.pack(side="left", padx=3)
    with_note(everything_publish,
                "Wie „Alles ausführen“, zusätzlich wird das fertige Paket auf dem "
                "Depot eingespielt. Danach steht es den Clients zur Verfügung.")
    state["runner_buttons"] = [everything, everything_publish]

    # Ausstehendes: alle Unterschiede einer Art auf einmal, ohne die
    # Zeilen einzeln zu waehlen - siehe panel_pending. Bewusst nicht in
    # runner_buttons: es haengt nicht von der Auswahl ab, sondern waehlt
    # selbst aus.
    pending_button = ttk.Menubutton(actions, text="Ausstehendes ▾")
    pending_menu = tk.Menu(pending_button, tearoff=False)
    pending_button["menu"] = pending_menu
    pending_button.pack(side="left", padx=(12, 3))
    with_note(pending_button, panel_pending.MENU_TIP)

    def do_pending(key):
        if state["busy"] or (state["worker"] and state["worker"].is_alive()):
            return
        entry = panel_pending.plan(table.pending_rows, table.queried)[key]
        checked = ""
        if key == panel_pending.VENDOR:
            checked = panel_pending.oldest_check(
                versioncheck.read(product).get("checked_at", "")
                for product in entry["products"])
        choice = panel_pending.confirm(env, key, entry, checked)
        if choice is None or not entry["products"]:
            return
        # Erst auswaehlen: so steht in der Liste, was gemeint ist - auch
        # waehrend des Laufs und bei "Nur auswaehlen".
        table.tree.selection_set(entry["products"])
        table.tree.see(entry["products"][0])
        if choice == panel_pending.START:
            start(list(panel_pending.STEPS[key]), products=entry["products"], bump=False,
                  require_new_version=key == panel_pending.VENDOR)

    def fill_pending_menu():
        """Beim Aufklappen neu: die Zahlen sollen zum aktuellen Stand passen."""
        pending_menu.delete(0, "end")
        entries = panel_pending.plan(table.pending_rows, table.queried)
        for key, _label, _steps, _server in panel_pending.ACTIONS:
            pending_menu.add_command(
                label=panel_pending.menu_label(key, entries[key]),
                command=lambda k=key: do_pending(k),
                state="normal" if entries[key]["available"] else "disabled")

    pending_menu.configure(postcommand=fill_pending_menu)
    with_note(prop_selection,
                "Legt fest, welche Vorgabewerte der Properties beim Einspielen auf "
                "dem Depot gelten. Mit keep bleiben die bisherigen Vorgaben des "
                "Depots, nur neue Properties bekommen die aus dem Paket. Mit package "
                "gelten die Vorgaben aus dem Paket, also auch geänderte Vorgaben aus "
                "product.toml. Werte, die einzelnen Clients oder Gruppen gegeben "
                "wurden, bleiben in beiden Fällen erhalten.")
    with_note(bump_button,
                "Erhöht [package] version in der lokalen product.toml jedes "
                "ausgewählten Produkts um 1, unmittelbar bevor hochgeladen wird. "
                "„Paket bauen“ allein erhöht nichts. Hat sich die Produktversion "
                "geändert, beginnt die Paketversion stattdessen wieder bei 1.")
    with_note(stop_button,
                "Bricht den ganzen Lauf nach dem ersten Produkt ab, bei dem ein "
                "Schritt fehlschlägt. Ohne Haken werden die übrigen ausgewählten "
                "Produkte trotzdem bearbeitet.")

    cancel_button = ttk.Button(actions, text="Abbrechen", command=do_cancel,
                               state="disabled")
    cancel_button.pack(side="right", padx=3)
    with_note(cancel_button, "Beendet den laufenden Schritt und bricht den restlichen "
                               "Ablauf ab. Bereits erledigte Schritte werden nicht "
                               "rückgängig gemacht.")

    # --- Menuezeile ---------------------------------------------------
    # Was hier steht, steht NICHT zusaetzlich als Schaltflaeche: zwei Orte
    # fuer dieselbe Sache waeren schlechter als einer. In der Leiste
    # bleiben die Aktionen des Alltags, ins Menue wandert, was man nach
    # dem Einrichten kaum noch braucht.
    menubar = tk.Menu(root)

    menu_file = tk.Menu(menubar, tearoff=0)
    menu_file.add_command(label="Protokoll speichern", command=save_log)
    menu_file.add_command(label="Protokollordner öffnen", command=open_logs_dir)
    menu_file.add_separator()
    menu_file.add_command(label="Beenden", command=close_panel)
    menubar.add_cascade(label="Datei", menu=menu_file)

    menu_product = tk.Menu(menubar, tearoff=0)
    menu_product.add_command(label="Neues Paket anlegen ...",
                              command=do_new_package)
    menu_product.add_command(label="MSU-Update verwalten ...",
                              command=do_windows_update)
    menu_product.add_separator()
    menu_product.add_command(label=runner_mod.STEP_LABELS["check"],
                              command=do_versions_check)
    menu_product.add_command(label="Prüfadresse suchen ...",
                              command=do_check_url)
    menu_product.add_command(label="Download-Adresse einrichten ...",
                              command=do_download_url)
    menu_product.add_separator()
    menu_product.add_command(label="Liste neu lesen",
                              command=lambda: refresh_tree())
    menubar.add_cascade(label="Produkt", menu=menu_product)

    menu_server = tk.Menu(menubar, tearoff=0)
    menu_server.add_command(label="Verbindung testen", command=do_test)
    menu_server.add_command(label="Public Key anzeigen", command=do_pubkey)
    menu_server.add_command(label="Serverstand abrufen", command=do_server_status)
    menu_server.add_separator()
    menu_server.add_command(label="Server-Ordner bereinigen",
                             command=lambda: start(["cleanup"]))
    # Bewusst ins Menue und nicht in die Knopfleiste: das Einzige im
    # Panel, das etwas unwiederbringlich entfernt. Ein Knopf neben
    # "Liste neu lesen" waere zu leicht zu treffen.
    menu_server.add_command(label="Produkt auf dem Server löschen ...",
                             command=do_delete)
    menubar.add_cascade(label="Server", menu=menu_server)

    menu_info = tk.Menu(menubar, tearoff=0)
    menu_info.add_command(
        label="Version anzeigen",
        command=lambda: messagebox.showinfo("Info", status.project_version_info(),
                                            parent=root))
    menubar.add_cascade(label="Info", menu=menu_info)

    root.config(menu=menubar)

    # busy() sperrt Schaltflaechen ueber die Widget-Hierarchie; Menues
    # haengen nicht darin und muessen einzeln genannt werden. Ohne das
    # liesse sich waehrend eines laufenden Vorgangs ein zweiter starten.
    # "Beenden" und "Protokoll speichern" bleiben bedienbar.
    state["menu_entries"] = [
        (menu_product, "Neues Paket anlegen ..."),
        (menu_product, "MSU-Update verwalten ..."),
        (menu_product, "Prüfadresse suchen ..."),
        (menu_product, "Download-Adresse einrichten ..."),
        (menu_product, "Liste neu lesen"),
        (menu_server, "Verbindung testen"),
        (menu_server, "Public Key anzeigen"),
        (menu_server, "Serverstand abrufen"),
        (menu_server, "Server-Ordner bereinigen"),
        (menu_server, "Produkt auf dem Server löschen ..."),
    ]

    # --- Startzustand ------------------------------------------------
    def probe_environment():
        """
        Fuellt die drei Zeilen im Kopfbereich.

        Server und Proxy stehen sofort da - beides liest nur config.toml.
        Der Transportweg dagegen kostet Zeit: transport.detect_mode()
        ruft `wsl -e rsync --version`, und der erste wsl-Aufruf eines
        Prozesses weckt die WSL-VM. Gemessen 3 s bei laufender, mehr bei
        kalter VM. Im Hauptthread hiesse das: das Fenster steht zwar da,
        wird aber erst nach dieser Wartezeit gezeichnet - der Benutzer
        sieht sekundenlang einen leeren Rahmen.

        Deshalb laeuft nur dieser eine Aufruf im Arbeitsfaden. Das
        Ergebnis geht ueber die Queue zurueck, nicht direkt ins Widget:
        Tk ist nicht threadsicher.

        Bedienbar bleibt in dieser Sekunde alles. Was den Transportweg
        wirklich braucht, ermittelt ihn in Server.__init__ ohnehin selbst
        - dann warm.
        """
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
        try:
            proxy_var.set("Proxy: " + str(ofwhttp.resolve_proxy(cfg)))
        except Exception as exc:  # noqa: BLE001
            proxy_var.set("Proxy: nicht ermittelbar (" + str(exc) + ")")

        def work():
            try:
                text = transport.mode_description(transport.detect_mode())
            except Exception as exc:  # noqa: BLE001
                text = "nicht ermittelbar (" + str(exc) + ")"
            messages.put(("transport", text))

        threading.Thread(target=work, daemon=True).start()

    def sync_tools():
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
        owner = begin_task("Server-Werkzeuge werden abgeglichen ...")
        if owner is None:
            return
        def work():
            logfile.set_action("toolsync")
            transferring = False
            try:
                runner = runner_mod.Runner(log=lambda _line: None)
                server = runner.server()
                local = transport.tool_manifest()
                removed = server.read_tool_manifest()
                new, changed, dropped = transport.manifest_difference(
                    local, removed)
                if not (new or changed or dropped):
                    return

                # Erst uebertragen, dann melden. Andernfalls stuende bei
                # einem Abbruch eine Meldung im Protokoll ueber etwas,
                # das gar nicht stattgefunden hat.
                transferring = True
                server.sync_tools(log=lambda _line: None, manifest=local)

                emit("")
                with logfile.block():
                    if not removed:
                        emit("--- Server-Werkzeuge erstmalig uebertragen "
                             "({0} Dateien)".format(len(local)))
                    else:
                        emit("--- Server-Werkzeuge aktualisiert")
                        for path in changed:
                            emit("    geaendert: " + path)
                        for path in new:
                            emit("    neu      : " + path)
                        for path in dropped:
                            emit("    entfaellt: " + path)
                emit("")
            except transport.KeyProblem as exc:
                # Ein nicht erreichbarer Server ist beim Start kein Grund zu
                # melden - ein fehlender oder unbrauchbarer Schluessel schon:
                # der behebt sich nicht von selbst.
                emit("FEHLER: Server-Werkzeugabgleich nicht moeglich:\n" + str(exc))
            except Exception as exc:  # noqa: BLE001
                if transferring:
                    emit("FEHLER: Server-Werkzeugabgleich unvollstaendig: " + str(exc))
                    emit("WARNUNG: Vor dem Bauen den Werkzeugabgleich erneut ausfuehren.")

        env.start(owner, work)

    def ensure_start_geometry():
        """
        Stellt sicher, dass beim ersten Anzeigen genug Hoehe fuer die
        Statuszeile vorhanden ist. Auf manchen Systemen liegt die
        tatsaechliche Mindesthoehe nach DPI-/Font-Skalierung minimal
        ueber der festen Startgeometrie.
        """
        root.update_idletasks()
        req_width = root.winfo_reqwidth()
        req_height = root.winfo_reqheight()
        width = max(root.winfo_width(), req_width, 900)
        height = max(root.winfo_height(), req_height, 600)
        root.geometry("{0}x{1}".format(width, height))
        root.minsize(max(1024, req_width), max(800, req_height))

    ensure_start_geometry()
    refresh_tree()
    probe_environment()
    sync_tools()
    emit(status.project_name() + " bereit.")
    # Das Praefix entscheidet, welche Produkte auf dem Server gemeint sind.
    # Wer es lokal ueberschreibt, soll das sehen - und ein Fehler darin
    # gleich beim Start auffallen, nicht erst beim Bauen auf dem Server.
    framework_problem = status.framework_problem()
    if framework_problem:
        emit("FEHLER: " + framework_problem)
        emit("  Bauen und alle Serveraktionen scheitern, bis das behoben ist.")
    elif os.path.isfile(os.path.join(status.ROOT, "framework.local.toml")):
        emit("Lokale Einstellungen aus framework.local.toml aktiv - Präfix der "
             "Produkte: " + (status.product_prefix() or "(keins)"))
    emit("Produkte oben auswählen (Mehrfachauswahl mit Strg), dann einen "
         "Schritt oder 'Alles ausführen'.")
    session = logfile.session()
    if session is not None and session.state == "active":
        emit("Protokoll dieser Sitzung: " + session.path)
    emit("")
    drain()
    root.mainloop()
    return 0


def main(argv):
    if "--help" in argv or "-h" in argv:
        # Die Hilfe legt bewusst keine Logdatei an.
        print(__doc__)
        print("Schritte: " + ", ".join(runner_mod.ALL_STEPS))
        return 0

    # Die eine Stelle, an der beide Betriebsarten zusammenlaufen. Der
    # Name der Datei unterscheidet sie: panel-* kam aus dem Fenster,
    # cli-* aus einer geplanten Aufgabe.
    headless = "--cli" in argv
    logfile.open_session(prefix="cli" if headless else "panel")
    try:
        if headless:
            logfile.report_notices(sys.stderr)
            return runner_mod.run_cli(argv[1:])
        return run_gui()
    finally:
        logfile.close()
        if headless:
            logfile.report_notices(sys.stderr)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
