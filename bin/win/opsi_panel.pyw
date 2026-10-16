#!/usr/bin/env pythonw
# -*- coding: utf-8 -*-
"""
opsi_panel.pyw - die Oberflaeche starten, ohne Konsolenfenster.

Windows fuehrt .pyw mit pythonw.exe aus. Ein Doppelklick hierauf oeffnet
damit nur das Panel; das leere schwarze Fenster daneben bleibt aus.

Alles andere liegt in opsi_panel.py, auch der kopflose Betrieb:

    python bin\\win\\opsi_panel.py --cli --products 7zip --all-steps

Mehr als ein Starter ist diese Datei nicht. Nur einen Abbruch VOR dem
Fenster faengt sie ab: ohne Konsole gaebe es sonst keinen Ort, an dem
ein Traceback sichtbar wuerde - das Anklicken bliebe einfach folgenlos.
Steht das Fenster erst, meldet sich jeder Fehler im Protokoll.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import opsi_panel

    sys.exit(opsi_panel.main(sys.argv))
except SystemExit:
    raise
except BaseException:  # noqa: BLE001 - hier endet sonst alles stumm
    import traceback

    report = traceback.format_exc()

    # Zuerst schreiben, dann melden: die Messagebox bleibt stehen, bis
    # jemand klickt. logfile kommt ohne die uebrigen Module aus - genau
    # deren Import kann ja gescheitert sein.
    try:
        import logfile

        session = logfile.session()
        if session is None and logfile.failure() is None:
            session = logfile.open_session()
        if session is not None:
            session.write(report, msgid="startup")
        logfile.close()
        for notice in logfile.take_notices():
            report += "\n\n" + notice.describe()
    except Exception:  # noqa: BLE001 - hier darf nichts mehr scheitern
        pass

    try:
        import tkinter
        from tkinter import messagebox

        window = tkinter.Tk()
        window.withdraw()
        messagebox.showerror("opsi-Panel konnte nicht starten", report)
    except Exception:  # noqa: BLE001 - ohne Tk bleibt nur die Datei
        pass
    # Letzte Ebene, falls weder logs/ beschreibbar ist noch Tk hochkommt:
    # eine Datei im Temp-Verzeichnis. Nicht neben das Skript - bin/win/
    # wird auf den Server abgeglichen, dort hat ein Absturzbericht nichts
    # zu suchen.
    try:
        import tempfile

        with open(os.path.join(tempfile.gettempdir(), "opsi_panel_startfehler.txt"),
                  "w", encoding="utf-8") as handle:
            handle.write(report)
    except OSError:
        pass
    sys.exit(1)
