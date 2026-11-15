import gc
import json
import re
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

from test_downloadurl import _load

panel_checkurl = _load("panel_checkurl", "panel_checkurl.py")
panel_downloadurl = _load("panel_downloadurl", "panel_downloadurl.py")
panel_widgets = _load("panel_widgets", "panel_widgets.py")


class DialogTestBase(unittest.TestCase):
    open_dialog = staticmethod(panel_checkurl.show_check_url)
    SOURCE = {"checkUrl": "https://example.invalid/"}

    def setUp(self):
        # Zyklische Tk-Dialogobjekte duerfen nicht im naechsten Worker finalisiert werden.
        gc.collect()
        self.addCleanup(gc.collect)
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.owner = None
        self.started = []
        self.finished = []
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.env = types.SimpleNamespace(
            root=self.root, selected_products=lambda: ["synthetic"],
            begin=self.begin, finish=self.finish, emit=Mock(), refresh_tree=Mock(),
            with_note=lambda widget, text: widget)
        self.enterContext(patch.object(panel_checkurl.versioncheck, "read_source",
                                      return_value=self.SOURCE))
        self.enterContext(patch.object(panel_checkurl.review_mod, "load_toml",
                                      return_value={"product": {"name": "Synthetic"}}))
        self.enterContext(patch.object(panel_checkurl.ofwhttp, "load_config", return_value={}))
        self.write = self.enterContext(patch.object(panel_checkurl.review_mod, "set_value"))
        self.probe = self.enterContext(patch.object(
            panel_checkurl.versioncheck, "check", return_value={"version": "1.0", "error": ""}))
        self.open_dialog(self.env)
        self.window = next(w for w in self.root.winfo_children()
                           if isinstance(w, tk.Toplevel))

    def begin(self, text):
        if self.owner is not None:
            return None
        self.owner = object()
        self.started.append(self.owner)
        return self.owner

    def finish(self, owner):
        self.assertIs(owner, self.owner)
        self.finished.append(owner)
        self.owner = None

    def widgets(self, parent=None):
        for widget in (self.window if parent is None else parent).winfo_children():
            yield widget
            yield from self.widgets(widget)

    def button(self, text):
        return next(w for w in self.widgets()
                    if isinstance(w, self.ttk.Button) and w.cget("text") == text)

    def listboxes(self):
        return [w for w in self.widgets() if isinstance(w, self.tk.Listbox)]

    def select(self, widget, index=0):
        widget.selection_clear(0, "end")
        widget.selection_set(index)
        # Windows liefert virtuelle Ereignisse nicht an zurueckgezogene Fenster.
        callback = re.search(r"\[([^\s\]]+)", widget.bind("<<ListboxSelect>>"))
        self.assertIsNotNone(callback)
        widget.tk.call(callback.group(1))

    def pump(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.002)
        self.assertTrue(condition(), "Tk-Auftrag wurde nicht rechtzeitig verarbeitet")
        self.assertEqual(self.errors, [])

    def responsive(self, module, name, result, label=None, invoke=None, during=None):
        started, release, heartbeat = threading.Event(), threading.Event(), threading.Event()
        seen = []

        def fetch(*args, **kwargs):
            seen.append((threading.get_ident(), self.owner))
            started.set()
            if not release.wait(3):
                raise TimeoutError("Test hat den Abruf nicht freigegeben")
            return result

        def unblock():
            release.set()
            if self.owner is not None:
                self.pump(lambda: self.owner is None)

        self.addCleanup(unblock)
        self.enterContext(patch.object(module, name, side_effect=fetch))
        self.root.after(0, heartbeat.set)
        (invoke or self.button(label).invoke)()
        self.pump(started.is_set)
        self.assertIsNotNone(self.owner)
        self.pump(heartbeat.is_set)
        self.assertFalse(release.is_set())
        self.assertNotEqual(seen[0][0], threading.get_ident())
        self.assertIs(seen[0][1], self.owner)
        if during is not None:
            during()
            self.assertIs(seen[0][1], self.owner)
        release.set()
        self.pump(lambda: self.owner is None)


class CheckUrlDialogTest(DialogTestBase):
    def test_evergreen_search_keeps_tk_responsive(self):
        self.responsive(panel_checkurl.versioncheck, "evergreen_items",
                        ["Synthetic"], "Evergreen")

    def test_address_check_keeps_tk_responsive(self):
        self.responsive(panel_checkurl.ofwhttp, "get_text",
                        '{"version": "1.0"}', "Adresse pr\u00fcfen")

    def test_apply_probe_keeps_tk_responsive_and_reports(self):
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "1.0", "error": ""}, "\u00dcbernehmen")
        self.assertEqual(self.write.call_count, 5)
        self.env.refresh_tree.assert_called_once()
        self.assertFalse(self.window.winfo_exists())

    def test_plaintext_fallback_keeps_same_owner_off_tk_thread(self):
        owners = []

        def fallback(*args, **kwargs):
            owners.append((self.owner, threading.get_ident()))
            return "1.0", ""

        self.enterContext(patch.object(panel_checkurl.ofwhttp, "get_text",
                                      return_value="version: 1.0"))
        self.enterContext(patch.object(panel_checkurl.versioncheck, "fetch_version",
                                      side_effect=fallback))
        self.button("Adresse pr\u00fcfen").invoke()
        owner = self.owner
        self.pump(lambda: self.owner is None)
        self.assertIsNotNone(owner)
        self.assertEqual(len(owners), 1)
        self.assertIs(owners[0][0], owner)
        self.assertNotEqual(owners[0][1], threading.get_ident())

    def test_github_search_keeps_tk_responsive(self):
        self.responsive(panel_checkurl.versioncheck, "github_search",
                        [("vendor/synthetic", 10, "Synthetic")], "GitHub")

    def test_chocolatey_probe_keeps_tk_responsive(self):
        self.enterContext(patch.object(panel_checkurl.versioncheck, "chocolatey_au_url",
                                      return_value=("", "Keine AU-Adresse")))
        self.responsive(panel_checkurl.versioncheck, "chocolatey_probe",
                        ("1.0", ""), "Chocolatey")

    def test_chocolatey_au_keeps_tk_responsive(self):
        self.enterContext(patch.object(panel_checkurl.versioncheck, "chocolatey_probe",
                                      return_value=("1.0", "")))
        self.responsive(panel_checkurl.versioncheck, "chocolatey_au_url",
                        ("https://example.invalid/version", "AU"), "Chocolatey")

    def test_manifest_fetch_keeps_tk_responsive(self):
        self.enterContext(patch.object(panel_checkurl.versioncheck, "evergreen_items",
                                      return_value=["Synthetic"]))
        self.button("Evergreen").invoke()
        self.pump(lambda: self.owner is None)
        selection = self.listboxes()[0]
        self.enterContext(patch.object(panel_checkurl.versioncheck, "manifest_suggestion",
                                      return_value=("https://example.invalid/new", "", "Manifest")))
        self.responsive(panel_checkurl.versioncheck, "evergreen_manifest", {},
                        invoke=lambda: self.select(selection))

    def test_field_probe_keeps_tk_responsive(self):
        self.enterContext(patch.object(panel_checkurl.ofwhttp, "get_text",
                                      return_value='{"version": "1.0"}'))
        self.button("Adresse pr\u00fcfen").invoke()
        self.pump(lambda: self.owner is None)
        fields = self.listboxes()[1]
        self.assertEqual(fields.size(), 1)
        self.responsive(panel_checkurl.versioncheck, "fetch_version", ("1.0", ""),
                        invoke=lambda: self.select(fields))

    def test_changed_fields_discard_late_response_even_when_restored(self):
        fields = self.listboxes()[1]
        url_label = next(w for w in self.widgets()
                         if isinstance(w, self.ttk.Label) and w.cget("text") == "checkUrl")
        entry = next(w for w in url_label.master.winfo_children()
                     if isinstance(w, self.ttk.Entry))

        def edit():
            original = entry.get()
            entry.delete(0, "end")
            entry.insert(0, original)

        self.responsive(panel_checkurl.ofwhttp, "get_text", '{"old": "1.0"}',
                        "Adresse pr\u00fcfen", during=edit)
        self.assertEqual(fields.size(), 0)
        self.assertTrue(any("Veraltetes" in call.args[0]
                            for call in self.env.emit.call_args_list))

    def test_close_during_fetch_keeps_owner_until_completion(self):
        self.responsive(panel_checkurl.ofwhttp, "get_text", '{"version": "1.0"}',
                        "Adresse pr\u00fcfen",
                        during=lambda: self.button("Abbrechen").invoke())
        self.assertFalse(self.window.winfo_exists())
        self.assertEqual(self.started, self.finished)

    def test_destroy_during_fetch_keeps_owner_until_completion(self):
        self.responsive(panel_checkurl.versioncheck, "evergreen_items", ["Synthetic"],
                        "Evergreen", during=self.window.destroy)
        self.assertEqual(self.started, self.finished)

    def test_duplicate_actions_stay_disabled_until_result_consumed(self):
        def duplicate():
            for label in ("Evergreen", "GitHub", "Chocolatey",
                          "Adresse pr\u00fcfen", "\u00dcbernehmen"):
                button = self.button(label)
                self.assertTrue(button.instate(["disabled"]))
                button.invoke()
            self.assertEqual(len(self.started), 1)

        self.responsive(panel_checkurl.ofwhttp, "get_text", '{"version": "1.0"}',
                        "Adresse pr\u00fcfen", during=duplicate)
        self.assertFalse(self.button("Adresse pr\u00fcfen").instate(["disabled"]))
        self.write.assert_not_called()

    def test_worker_failure_is_visible_and_allows_retry(self):
        fetch = self.enterContext(patch.object(
            panel_checkurl.ofwhttp, "get_text",
            side_effect=panel_checkurl.ofwhttp.DownloadError("synthetic offline")))
        self.button("Adresse pr\u00fcfen").invoke()
        self.pump(lambda: self.owner is None)
        note = next(w for w in self.widgets() if isinstance(w, self.tk.Text))
        self.assertIn("synthetic offline", note.get("1.0", "end"))
        fetch.side_effect = None
        fetch.return_value = '{"version": "1.0"}'
        self.button("Adresse pr\u00fcfen").invoke()
        self.pump(lambda: self.owner is None)
        self.assertEqual(self.listboxes()[1].size(), 1)
        self.assertEqual(self.started, self.finished)

    def test_failed_probe_is_reported_after_apply_closed_dialog(self):
        self.probe.side_effect = RuntimeError("synthetic probe failure")
        self.button("\u00dcbernehmen").invoke()
        self.assertFalse(self.window.winfo_exists())
        self.pump(lambda: self.owner is None)
        self.env.refresh_tree.assert_called_once()
        self.assertTrue(any("synthetic probe failure" in call.args[0]
                            for call in self.env.emit.call_args_list))

    def test_save_failure_keeps_dialog_open_and_does_not_start_probe(self):
        self.write.side_effect = panel_checkurl.review_mod.ReviewError("synthetic write failure")
        self.button("\u00dcbernehmen").invoke()
        self.assertIsNone(self.owner)
        self.assertTrue(self.window.winfo_exists())
        self.probe.assert_not_called()
        self.assertTrue(any("synthetic write failure" in call.args[0]
                            for call in self.env.emit.call_args_list))


NOTES = []


def _open_recording(env):
    """Oeffnet den Dialog und merkt sich jede Blasenhilfe, die er vergibt."""
    env.with_note = lambda widget, text: (NOTES.append((widget, text)), widget)[1]
    panel_checkurl.show_check_url(env)


def candidate(**changes):
    """Ein Vorschlag, wie versionsearch.search() ihn liefert."""
    data = {"url": "https://example.invalid/data.json", "json": "version", "xml": "",
            "regex": "", "replace": "", "pick": "", "result": "3.72.0", "match": "same",
            "role": "Daten", "via": "", "where": "path", "context": "3.72.0", "warning": ""}
    data.update(changes)
    return data


RULE_XML = candidate(url="https://example.invalid/feed.xml", json="", xml="channel/item/title",
                     regex=r"(\d+)_(\d+)_(\d+)", replace=r"\1.\2.\3", pick="highest",
                     match="newer", result="3.73.0", via="https://example.invalid/app.js")
SEARCH_RESULT = {"candidates": [candidate(), RULE_XML], "notes": ["Ein Hinweis"],
                 "documents": [{"url": "https://example.invalid/", "role": "Seite",
                                "bytes": 10, "note": "", "via": ""}]}


class PageSearchBase(DialogTestBase):
    """Der Dialog mit Blasenhilfen zum Mitlesen; die Hilfen der Tests dazu."""
    open_dialog = staticmethod(_open_recording)
    PROBE = {"version": "3.72.0"}

    def setUp(self):
        NOTES.clear()
        self.enterContext(patch.object(panel_checkurl.probe, "read_probe",
                                      return_value=self.PROBE))
        self.enterContext(patch.object(panel_checkurl.versioncheck, "read",
                                      return_value={"version": "9.9.9"}))
        super().setUp()

    def field(self, label):
        name = next(w for w in self.widgets()
                    if isinstance(w, self.ttk.Label) and w.cget("text") == label)
        return next(w for w in name.master.winfo_children() if isinstance(w, self.ttk.Entry))

    def note_text(self):
        return next(w for w in self.widgets() if isinstance(w, self.tk.Text)).get("1.0", "end")

    def set_field(self, label, value):
        entry = self.field(label)
        entry.delete(0, "end")
        entry.insert(0, value)

    def search_with(self, result=None):
        """Ersetzt versionsearch.search() durch einen Mock und fuehrt die Suche aus."""
        mock = self.enterContext(patch.object(
            panel_checkurl.versionsearch, "search", return_value=result or SEARCH_RESULT))
        self.button("Seite durchsuchen").invoke()
        self.pump(lambda: self.owner is None)
        return mock


class PageSearchDialogTest(PageSearchBase):
    """Das Feld "Beispiel" und der Knopf "Seite durchsuchen" im Dialog."""

    def test_example_is_prefilled_from_the_probe(self):
        self.assertEqual(self.field("Beispiel").get(), "3.72.0")

    def test_page_search_keeps_tk_responsive(self):
        self.responsive(panel_checkurl.versionsearch, "search", SEARCH_RESULT,
                        "Seite durchsuchen")
        self.assertEqual(self.listboxes()[0].size(), 2)
        self.assertIn("Ein Hinweis", self.note_text())

    def test_page_search_gets_address_example_and_a_cancel_function(self):
        mock = self.search_with()
        mock.assert_called_once()
        self.assertEqual(mock.call_args.args, ("https://example.invalid/", "3.72.0"))
        self.assertFalse(mock.call_args.kwargs["cancel"]())

    def test_list_shows_one_line_per_proposal(self):
        self.search_with()
        lines = self.listboxes()[0].get(0, "end")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Seite: = 3.72.0"))
        self.assertIn("checkJson version", lines[0])
        self.assertIn("checkXml channel/item/title", lines[1])
        self.assertIn("checkPick highest", lines[1])

    def test_without_an_address_nothing_starts(self):
        self.set_field("checkUrl", "")
        mock = self.enterContext(patch.object(panel_checkurl.versionsearch, "search"))
        self.button("Seite durchsuchen").invoke()
        self.assertIsNone(self.owner)
        self.assertEqual(self.started, [])
        mock.assert_not_called()
        self.assertIn("checkUrl", self.note_text())

    def test_an_unsearchable_example_is_explained_without_a_request(self):
        self.set_field("Beispiel", "131")
        fetch = self.enterContext(patch.object(panel_checkurl.versionsearch.ofwhttp, "get_text"))
        self.button("Seite durchsuchen").invoke()
        self.pump(lambda: self.owner is None)
        self.assertIn("FEHLER", self.note_text())
        self.assertIn("131", self.note_text())
        fetch.assert_not_called()
        self.assertEqual(self.started, self.finished)

    def test_choosing_a_rule_sets_every_field_and_clears_stale_ones(self):
        self.search_with()
        selection = self.listboxes()[0]
        self.select(selection, 1)
        self.assertEqual(
            [self.field(name).get() for name in
             ("checkUrl", "checkJson", "checkXml", "checkRegex", "checkReplace", "checkPick")],
            ["https://example.invalid/feed.xml", "", "channel/item/title",
             r"(\d+)_(\d+)_(\d+)", r"\1.\2.\3", "highest"])
        self.assertIn("NEUER", self.note_text())
        self.assertIn("https://example.invalid/app.js", self.note_text())
        # Die erste Regel hat leere Felder: sie muessen die alten ersetzen.
        self.select(selection, 0)
        self.assertEqual(
            [self.field(name).get() for name in
             ("checkUrl", "checkJson", "checkXml", "checkRegex", "checkReplace", "checkPick")],
            ["https://example.invalid/data.json", "version", "", "", "", ""])
        self.assertIn("dieselbe Version", self.note_text())

    def test_chosen_rule_is_written_by_apply(self):
        self.search_with()
        self.select(self.listboxes()[0], 1)
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "3.73.0", "error": ""}, "Übernehmen")
        written = {call.args[2]: call.args[3] for call in self.write.call_args_list}
        self.assertEqual(written["checkUrl"], "https://example.invalid/feed.xml")
        self.assertEqual(written["checkXml"], "channel/item/title")
        self.assertEqual(written["checkJson"], "")
        self.assertEqual(written["checkPick"], "highest")

    def test_changing_the_example_discards_a_late_result(self):
        self.responsive(panel_checkurl.versionsearch, "search", SEARCH_RESULT,
                        "Seite durchsuchen", during=lambda: self.set_field("Beispiel", "3.99.0"))
        self.assertEqual(self.listboxes()[0].size(), 0)
        self.assertTrue(any("Veraltetes" in call.args[0]
                            for call in self.env.emit.call_args_list))

    def test_duplicate_page_search_stays_disabled_until_the_result_is_consumed(self):
        def duplicate():
            button = self.button("Seite durchsuchen")
            self.assertTrue(button.instate(["disabled"]))
            button.invoke()
            self.assertEqual(len(self.started), 1)

        self.responsive(panel_checkurl.versionsearch, "search", SEARCH_RESULT,
                        "Seite durchsuchen", during=duplicate)
        self.assertFalse(self.button("Seite durchsuchen").instate(["disabled"]))

    def test_closing_the_dialog_cancels_the_collecting(self):
        started, release = threading.Event(), threading.Event()
        seen = []

        def search(*args, **kwargs):
            started.set()
            release.wait(3)
            seen.append(kwargs["cancel"]())
            return SEARCH_RESULT

        self.addCleanup(release.set)
        self.enterContext(patch.object(panel_checkurl.versionsearch, "search",
                                      side_effect=search))
        self.button("Seite durchsuchen").invoke()
        self.pump(started.is_set)
        self.window.destroy()
        release.set()
        self.pump(lambda: self.owner is None)
        self.assertEqual(seen, [True])
        self.assertEqual(self.started, self.finished)

    def test_example_and_search_button_have_mouse_over_texts(self):
        tips = {id(widget): text for widget, text in NOTES}
        self.assertEqual(tips[id(self.field("Beispiel"))], panel_checkurl.EXAMPLE_TIP)
        self.assertEqual(tips[id(self.button("Seite durchsuchen"))], panel_checkurl.PAGE_TIP)
        for text in (panel_checkurl.EXAMPLE_TIP, panel_checkurl.PAGE_TIP):
            self.assertGreater(len(text), 80)
        self.assertIn(str(panel_checkurl.versionsearch.MAX_REQUESTS), panel_checkurl.PAGE_TIP)


class DownloadRuleKeepsItsPageTest(PageSearchBase):
    """Wechselt checkUrl, muss die Download-Regel ihre bisherige Seite behalten."""
    SOURCE = {"checkUrl": "https://example.invalid/downloads/",
              "urlRegex": 'href="([^"]*\\.exe)"'}

    def apply_and_written(self):
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "1.0", "error": ""}, "\u00dcbernehmen")
        return {call.args[2]: call.args[3] for call in self.write.call_args_list}

    def test_a_new_check_address_pins_the_old_page_as_urlpage(self):
        self.set_field("checkUrl", "https://example.invalid/api/")
        written = self.apply_and_written()
        self.assertEqual(written["urlPage"], "https://example.invalid/downloads/")
        self.assertEqual(written["checkUrl"], "https://example.invalid/api/")
        self.assertTrue(any("urlPage" in call.args[0] for call in self.env.emit.call_args_list
                            if call.args) or any("urlPage" in str(call)
                                                 for call in self.env.emit.mock_calls))

    def test_an_unchanged_check_address_changes_nothing(self):
        self.assertNotIn("urlPage", self.apply_and_written())


class UrlPageAlreadySetTest(PageSearchBase):
    SOURCE = {"checkUrl": "https://example.invalid/downloads/", "urlRegex": "x",
              "urlPage": "https://example.invalid/own/"}

    def test_an_existing_urlpage_is_left_alone(self):
        self.set_field("checkUrl", "https://example.invalid/api/")
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "1.0", "error": ""}, "\u00dcbernehmen")
        self.assertNotIn("urlPage", {call.args[2] for call in self.write.call_args_list})


class ApplyReportTest(PageSearchBase):
    """Der Probelauf nach "Uebernehmen" sagt, wenn die Regel danebenliegt."""

    def logged(self):
        return " | ".join(str(call.args[0]) for call in self.env.emit.call_args_list if call.args)

    def test_a_rule_that_reports_less_than_the_local_version_is_flagged(self):
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "3.71.0", "error": ""}, "\u00dcbernehmen")
        self.assertIn("ACHTUNG: Lokal liegt 3.72.0", self.logged())
        self.assertIn("meldet nur 3.71.0", self.logged())

    def test_a_download_error_is_shown_in_the_log(self):
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "3.72.0", "error": "",
                         "download_error": "urlRegex passt auf nichts"}, "\u00dcbernehmen")
        self.assertIn("ACHTUNG Download-Adresse: urlRegex passt auf nichts", self.logged())

    def test_a_good_result_is_not_flagged(self):
        self.responsive(panel_checkurl.versioncheck, "check",
                        {"version": "3.73.0", "error": ""}, "\u00dcbernehmen")
        self.assertNotIn("ACHTUNG", self.logged())


class LongListHintTest(PageSearchBase):
    def test_a_long_json_list_gets_a_hint_about_the_page_search(self):
        entries = [{"name": "Python 3.{0}.0".format(n)} for n in range(30)]
        self.enterContext(patch.object(panel_checkurl.ofwhttp, "get_text",
                                      return_value=json.dumps(entries)))
        self.button("Adresse pr\u00fcfen").invoke()
        self.pump(lambda: self.owner is None)
        self.assertIn("lange Liste", self.note_text())
        self.assertIn("Seite durchsuchen", self.note_text())
        self.assertEqual(self.listboxes()[1].get(0, "end")[-1].split(" = ")[0], "29.name")

    def test_a_short_list_gets_no_hint(self):
        self.enterContext(patch.object(panel_checkurl.ofwhttp, "get_text",
                                      return_value='[{"name": "1.0.0"}, {"name": "1.1.0"}]'))
        self.button("Adresse pr\u00fcfen").invoke()
        self.pump(lambda: self.owner is None)
        self.assertNotIn("lange Liste", self.note_text())


class PageSearchWithoutProbeTest(PageSearchBase):
    """Ohne probe.json gilt die zuletzt gemeldete Herstellerversion als Beispiel."""
    PROBE = {}

    def test_example_is_prefilled_from_the_probe(self):
        self.assertEqual(self.field("Beispiel").get(), "9.9.9")


class PageSearchTextTest(unittest.TestCase):
    """Die Texte unter der Liste - ohne Tk."""

    def test_summary_names_the_count_the_signs_the_notes_and_what_was_read(self):
        text = panel_checkurl.page_summary(
            {"candidates": [candidate()], "notes": ["Ein Hinweis"],
             "documents": [{"role": "Seite"}, {"role": "Skript"}, {"role": "Skript"}]},
            "3.72.0")
        self.assertIn("3.72.0", text)
        self.assertIn(panel_checkurl.SIGNS, text)
        self.assertIn("Ein Hinweis", text)
        self.assertIn("Gelesen: 1 Seite, 2 Skript", text)

    def test_summary_without_proposals_has_no_legend(self):
        text = panel_checkurl.page_summary(
            {"candidates": [], "notes": ["Nichts"], "documents": [{"role": "Seite"}]}, "3.72.0")
        self.assertNotIn(panel_checkurl.SIGNS, text)
        self.assertIn("Nichts", text)

    def test_rule_note_says_what_the_rule_yields_now(self):
        self.assertIn("3.72.0", panel_checkurl.rule_note(candidate()))
        self.assertIn("dieselbe Version", panel_checkurl.rule_note(candidate()))
        self.assertIn("eine Stelle k", panel_checkurl.rule_note(candidate(match="short")))
        self.assertIn("NEUER", panel_checkurl.rule_note(candidate(match="newer")))

    def test_branch_note_only_for_branch_variants(self):
        self.assertNotIn("Zweig", panel_checkurl.rule_note(candidate()))
        note = panel_checkurl.rule_note(candidate(branch="3.13"))
        self.assertIn("nur der Zweig 3.13", note)
        self.assertIn("keinen Installer", note)

    def test_page_to_keep(self):
        keep = panel_checkurl.page_to_keep
        rule = {"checkUrl": "https://a.example/dl", "urlRegex": "x"}
        self.assertEqual(keep(rule, "https://a.example/api"), "https://a.example/dl")
        self.assertEqual(keep(rule, "https://a.example/dl"), "")                # unveraendert
        self.assertEqual(keep(dict(rule, urlPage="https://a.example/p"), "https://x/"), "")
        self.assertEqual(keep({"checkUrl": "https://a.example/dl"}, "https://x/"), "")  # keine Regel
        self.assertEqual(keep({"urlRegex": "x"}, "https://x/"), "")             # kein altes checkUrl

    def test_probe_warnings(self):
        warn = panel_checkurl.probe_warnings
        self.assertEqual(warn({"version": "3.13.17150"}, {"version": "3.13.17150.0"}), [])
        self.assertEqual(warn({"version": "3.13.18150"}, {"version": "3.13.17150.0"}), [])
        self.assertEqual(warn({"version": "3.13.9"}, {}), [])
        lines = warn({"version": "3.13.9", "download_error": "kaputt"},
                     {"version": "3.13.17150.0"})
        self.assertEqual(len(lines), 2)
        self.assertIn("kaputt", lines[0])
        self.assertIn("3.13.17150.0", lines[1])

    def test_rule_note_mentions_pick_source_and_warning_only_when_there_are_any(self):
        plain = panel_checkurl.rule_note(candidate())
        for word in ("highest", "Die Adresse stand in", "ACHTUNG"):
            self.assertNotIn(word, plain)
        full = panel_checkurl.rule_note(candidate(
            pick="highest", via="https://example.invalid/app.js", warning="wechselt"))
        for word in ("highest", "https://example.invalid/app.js", "ACHTUNG: wechselt"):
            self.assertIn(word, full)


class DownloadUrlDialogTest(DialogTestBase):
    open_dialog = staticmethod(panel_downloadurl.show_download_url)

    def test_fetch_then_probe_starts_next_task_only_after_owner_release(self):
        self.enterContext(patch.object(panel_downloadurl.downloadurl, "fetch_page",
                                      return_value={
                                          "text": "synthetic page", "version": "1.0", "error": "",
                                          "page": "https://example.invalid/", "origin": "checkUrl"}))
        self.enterContext(patch.object(panel_downloadurl.downloadurl, "evaluate",
                                      return_value={"error": "", "url": "https://example.invalid/setup"}))
        self.enterContext(patch.object(panel_downloadurl.downloadurl, "describe_probe",
                                      return_value=["Synthetic probe successful"]))
        owners = []

        def probe(*args, **kwargs):
            owners.append((self.owner, threading.get_ident()))
            return {}

        self.enterContext(patch.object(panel_downloadurl.ofwhttp, "probe_details", side_effect=probe))
        self.button("Adresse ermitteln").invoke()
        self.pump(lambda: bool(owners) and self.owner is None)
        self.assertEqual(len(self.started), 2)
        self.assertEqual(self.started, self.finished)
        self.assertIs(owners[0][0], self.started[1])
        self.assertNotEqual(owners[0][1], threading.get_ident())


class DialogTaskTest(unittest.TestCase):
    def setUp(self):
        self.owner = object()
        self.env = types.SimpleNamespace(
            root=Mock(), begin=Mock(return_value=self.owner), finish=Mock(), emit=Mock())
        self.say, self.finished, self.button = Mock(), Mock(), Mock()
        self.task = panel_widgets.DialogTask(self.env, self.say, [self.button])
        self.enterContext(patch.object(
            panel_widgets.threading, "Thread",
            side_effect=lambda target, **kwargs: types.SimpleNamespace(start=target)))

    def poll(self):
        self.env.root.after.call_args.args[1]()

    def test_owner_is_held_through_result_callback(self):
        def finished(value):
            self.assertEqual(value, "result")
            self.env.finish.assert_not_called()
            self.assertTrue(self.task.running)
        self.task.run(lambda: "result", finished, "Test")
        self.env.finish.assert_not_called()
        self.poll()
        self.env.finish.assert_called_once_with(self.owner)
        self.assertFalse(self.task.running)

    def test_busy_closed_and_duplicate_tasks_do_not_start_work(self):
        work = Mock()
        self.env.begin.return_value = None
        self.assertFalse(self.task.run(work, self.finished, "Busy"))
        work.assert_not_called()
        self.env.begin.return_value = self.owner
        self.assertTrue(self.task.run(work, self.finished, "First"))
        self.assertFalse(self.task.run(work, self.finished, "Duplicate"))
        work.assert_called_once()
        self.poll()
        self.task.closed = True
        self.assertFalse(self.task.run(work, self.finished, "Closed"))
        work.assert_called_once()

    def test_stale_error_is_logged_without_touching_result_widgets(self):
        self.task.run(Mock(side_effect=ValueError("stale failure")), self.finished,
                      "Test", valid=lambda: False)
        self.poll()
        self.say.assert_not_called()
        self.finished.assert_not_called()
        self.assertIn("stale failure", self.env.emit.call_args.args[0])
        self.env.finish.assert_called_once_with(self.owner)

    def test_callback_failure_still_releases_owner_and_restores_buttons(self):
        self.task.run(lambda: "result", Mock(side_effect=ValueError("callback")), "Test")
        with self.assertRaisesRegex(ValueError, "callback"):
            self.poll()
        self.env.finish.assert_called_once_with(self.owner)
        self.button.state.assert_called_with(["!disabled"])
        self.assertFalse(self.task.running)

    def test_closed_error_is_logged_without_touching_destroyed_widgets(self):
        self.task.run(Mock(side_effect=ValueError("closed failure")), self.finished, "Test")
        self.task.closed = True
        self.button.reset_mock()
        self.poll()
        self.button.state.assert_not_called()
        self.finished.assert_not_called()
        self.say.assert_not_called()
        self.assertIn("closed failure", self.env.emit.call_args.args[0])
        self.env.finish.assert_called_once_with(self.owner)

    def test_closed_apply_report_uses_supplied_owner_before_release(self):
        def report(value, error):
            self.assertIsNone(value)
            self.assertIsInstance(error, ValueError)
            self.env.finish.assert_not_called()
        self.task.run(Mock(side_effect=ValueError("probe")), self.finished,
                      "Test", owner=self.owner, after_close=report)
        self.task.closed = True
        self.poll()
        self.env.begin.assert_not_called()
        self.env.finish.assert_called_once_with(self.owner)

    def test_start_failure_is_logged_and_releases_owner(self):
        self.env.root.after.reset_mock()
        with patch.object(panel_widgets.threading, "Thread", return_value=types.SimpleNamespace(
                start=Mock(side_effect=RuntimeError("start")))):
            with self.assertRaisesRegex(RuntimeError, "start"):
                self.task.run(Mock(), self.finished, "Test")
        self.env.finish.assert_called_once_with(self.owner)
        self.env.emit.assert_called_once()
        self.env.root.after.assert_not_called()
        self.button.state.assert_called_with(["!disabled"])
        self.assertFalse(self.task.running)
