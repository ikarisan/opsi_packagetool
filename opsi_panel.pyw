#!/usr/bin/env pythonw
"""Das Windows-Panel aus dem Projektverzeichnis starten."""

import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "bin", "win", "opsi_panel.pyw"), run_name="__main__")
