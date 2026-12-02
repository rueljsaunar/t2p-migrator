"""The six steps of the migration."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QSettings, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from . import engine as E
from .widgets import (Banner, ChoiceCard, ConfidenceBar, Ledger, PathField, add_row, button, clear_layout,
                      fit_tree, label, make_tree, panel, pill, rule)


class Page(QWidget):
    title = ""
    lead = ""
    primary = "Continue"

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.dirty = True
        self.setObjectName("page")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(44, 36, 44, 28)
        self.body.setSpacing(18)
        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(label(self.title, "title"))
        self.lead_label = label(self.lead, "lead", wrap=True)
        head.addWidget(self.lead_label)
        self.body.addLayout(head)
        self.build()

    @property
    def project(self) -> E.Project:
        return self.win.project

    def build(self): ...
    def enter(self): ...
    def primary_text(self) -> str: return self.primary
    def primary_enabled(self) -> bool: return True
    def on_primary(self): self.win.advance()


# ============================================================================== 1. Source
class SourcePage(Page):
    title = "Where are your Tosca tests?"
    lead = "Export them from a Tosca workspace on this computer, or open a file that was exported earlier."

    def build(self):
        row = QHBoxLayout()
        row.setSpacing(14)
        self.c_export = ChoiceCard("download", "Export from a Tosca workspace",
                                   "Reads the workspace through Tosca Commander. Needs Tosca installed on this computer.")
        self.c_open = ChoiceCard("file", "Open an exported file",
                                 "Use a tosca_ir.json file made by the exporter on another computer.")
        self.c_export.clicked.connect(lambda: self.set_mode("export"))
        self.c_open.clicked.connect(lambda: self.set_mode("open"))
        row.addWidget(self.c_export, 1)
        row.addWidget(self.c_open, 1)
        self.body.addLayout(row)

        self.f_export, self.f_open = self._export_form(), self._open_form()
        self.body.addWidget(self.f_export)
        self.body.addWidget(self.f_open)

        self.loaded_head = label("", "heading")
        self.loaded = Ledger()
        self.body.addWidget(self.loaded_head)
        self.body.addWidget(self.loaded)
        self.loaded_head.hide()
        self.loaded.hide()
        self.body.addStretch(1)
        self.set_mode("export" if E.IS_WINDOWS else "open")

    def _export_form(self) -> QWidget:
        box, lay = panel()
        if not E.IS_WINDOWS:
            lay.addWidget(Banner("info", "Exporting needs Windows with Tosca Commander installed. On this computer, "
                                         "open a file that was exported on the Tosca machine."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.ws = PathField("file", "Choose the Tosca workspace", "Tosca workspace (*.tws)", r"C:\Tosca_Projects\...\Project.tws")
        self.user = QLineEdit("Admin")
        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.Password)
        self.pwd.setPlaceholderText("Leave empty if the workspace has none")
        self.root = QLineEdit()
        self.root.setPlaceholderText("/Project/TestCases/Regression  (leave empty for everything)")
        self.root.setProperty("mono", "true")
        self.tosca = PathField("dir", "Choose the ToscaCommander folder", placeholder="Folder that contains TCAPI.dll")
        grid.addWidget(label("Workspace file", "field"), 0, 0, 1, 2)
        grid.addWidget(self.ws, 1, 0, 1, 2)
        grid.addWidget(label("User name", "field"), 2, 0)
        grid.addWidget(label("Password", "field"), 2, 1)
        grid.addWidget(self.user, 3, 0)
        grid.addWidget(self.pwd, 3, 1)
        grid.addWidget(label("Folder to export", "field"), 4, 0, 1, 2)
        grid.addWidget(self.root, 5, 0, 1, 2)
        grid.addWidget(label("Tosca Commander folder", "field"), 6, 0, 1, 2)
        grid.addWidget(self.tosca, 7, 0, 1, 2)
        lay.addLayout(grid)
        self.x86 = QCheckBox("Tosca Commander is the 32-bit version")
        self.all_modules = QCheckBox("Include modules that no test step uses")

        # Restore saved settings; fall back to auto-detected Tosca dir and bitness.
        found = E.find_tosca_dir()
        cfg = QSettings("T2P", "Migrator")
        self.ws.set_text(cfg.value("export/workspace", ""))
        self.user.setText(cfg.value("export/user", "Admin"))
        self.root.setText(cfg.value("export/root", ""))
        tosca_saved = cfg.value("export/tosca_dir", "")
        tosca_path = Path(tosca_saved) if tosca_saved and (Path(tosca_saved) / "TCAPI.dll").is_file() else found
        if tosca_path:
            self.tosca.set_text(str(tosca_path))
            auto_x86 = E.detect_tosca_platform(tosca_path) == "x86"
        else:
            auto_x86 = False
        self.x86.setChecked(cfg.value("export/x86", auto_x86, type=bool))
        self.all_modules.setChecked(cfg.value("export/all_modules", False, type=bool))

        for widget, key in ((self.ws, "workspace"), (self.tosca, "tosca_dir")):
            widget.changed.connect(lambda v, k=key: QSettings("T2P", "Migrator").setValue(f"export/{k}", v))
        for widget, key in ((self.user, "user"), (self.root, "root")):
            widget.textChanged.connect(lambda v, k=key: QSettings("T2P", "Migrator").setValue(f"export/{k}", v))
        self.x86.toggled.connect(lambda v: QSettings("T2P", "Migrator").setValue("export/x86", v))
        self.all_modules.toggled.connect(lambda v: QSettings("T2P", "Migrator").setValue("export/all_modules", v))

        lay.addWidget(self.x86)
        lay.addWidget(self.all_modules)
        lay.addWidget(rule())
        row = QHBoxLayout()
        self.exp_status = label("", "hint", wrap=True)
        self.b_build = button("Build exporter")
        self.b_export = button("Export workspace", "primary", "download")
        self.b_build.clicked.connect(self.build_exporter)
        self.b_export.clicked.connect(self.export)
        row.addWidget(self.exp_status, 1)
        row.addWidget(self.b_build)
        row.addWidget(self.b_export)
        lay.addLayout(row)
        self._refresh_exporter()
        return box

    def _open_form(self) -> QWidget:
        box, lay = panel()
        lay.addWidget(label("Exported file", "field"))
        self.ir = PathField("file", "Choose the exported file", "Tosca export (*.json)", "tosca_ir.json")
        lay.addWidget(self.ir)
        row = QHBoxLayout()
        sample = button("Try it with the built-in sample project", "link")
        sample.clicked.connect(lambda: self.load(E.SAMPLE_IR))
        self.b_load = button("Open file", "primary")
        self.b_load.clicked.connect(lambda: self.load(Path(self.ir.text())))
        row.addWidget(sample)
        row.addStretch(1)
        row.addWidget(self.b_load)
        lay.addLayout(row)
        return box

    def set_mode(self, mode: str):
        self.c_export.set_selected(mode == "export")
        self.c_open.set_selected(mode == "open")
        self.f_export.setVisible(mode == "export")
        self.f_open.setVisible(mode == "open")

    def _refresh_exporter(self):
        exe = E.find_exporter(self.win.base_dir)
        self.exporter = exe
        if exe:
            self.exp_status.setText("The exporter is ready.")
        elif E.IS_WINDOWS:
            self.exp_status.setText("The exporter has to be built once on this computer. "
                                    "It needs the .NET SDK 6 or later.")
        else:
            self.exp_status.setText("Not available on this computer.")
        self.b_build.setVisible(E.IS_WINDOWS and not exe)
        self.b_export.setEnabled(E.IS_WINDOWS and bool(exe))

    def build_exporter(self):
        tosca, plat = self.tosca.text(), ("x86" if self.x86.isChecked() else "x64")
        self.win.run(lambda log: E.build_exporter(self.win.base_dir, Path(tosca) if tosca else None, plat, log),
                     lambda _: self._refresh_exporter(), "Building the exporter")

    def export(self):
        out = self.win.base_dir / "_exports" / "tosca_ir.json"
        args = (self.exporter, self.ws.text(), self.user.text(), self.pwd.text(), self.root.text(), out,
                self.tosca.text(), self.all_modules.isChecked())
        self.win.run(lambda log: E.export_workspace(*args, on_line=log), self.load, "Exporting the workspace")

    def load(self, path):
        if not str(path).strip() or not Path(path).is_file():
            self.win.show_error("Choose the exported file first.")
            return
        self.win.run(lambda log: E.open_project(Path(path), self.win.base_dir), self._loaded, "Reading the export")

    def _loaded(self, project: E.Project):
        self.win.project = project
        s = project.summary
        self.loaded_head.setText(f"Loaded: {s.project}")
        self.loaded.set([(s.testcases, "test cases"), (s.modules, "modules"),
                         (s.attributes, "controls"), (len(s.folders), "folders")])
        self.loaded_head.show()
        self.loaded.show()
        self.win.invalidate_after(0)

    def primary_enabled(self) -> bool:
        return self.win.project is not None


# ============================================================================== 2. Scope
KIND = {"web": ("Web", "ok"), "mixed": ("Partly web", "warn"), "nonweb": ("Not web", "plain")}


class ScopePage(Page):
    title = "Choose what to migrate"
    lead = ("Tick the folders to convert. Folders with no web tests and Tosca's bundled examples start unticked, "
            "because Playwright automates web applications only.")
    primary = "Check and repair"

    def build(self):
        self.ledger = Ledger()
        self.body.addWidget(self.ledger)
        self.tree = make_tree(["Folder", "Test cases", "Technology", ""], stretch=0, widths={1: 100, 2: 210, 3: 120})
        self.tree.itemChanged.connect(self._changed)
        self.body.addWidget(self.tree)
        box, lay = panel(spacing=10)
        self.o_templates = QCheckBox("Skip templates that have no test data (their generated test cases are converted instead)")
        self.o_manual = QCheckBox("Keep manual test cases as skipped tests with their steps as comments")
        self.o_prune = QCheckBox("Leave out modules that none of the chosen tests use")
        for cb, attr in ((self.o_templates, "drop_templates"), (self.o_manual, "auto_manual"), (self.o_prune, "prune_modules")):
            cb.toggled.connect(lambda on, a=attr: self._option(a, on))
            lay.addWidget(cb)
        self.body.addWidget(box)
        self.body.addStretch(1)
        self._for = None

    def enter(self):
        p = self.project
        if self._for is p:
            return
        self._for = p
        self.tree.blockSignals(True)
        self.tree.clear()
        for f in p.summary.folders:
            add_row(self.tree, [f.label, f.count, ", ".join(sorted(f.techs)) or "-", ""], pill(*KIND[f.kind]),
                    data=f.path, checked=f.path not in p.excluded_paths)
        fit_tree(self.tree, 8)
        self.tree.blockSignals(False)
        for cb, attr in ((self.o_templates, "drop_templates"), (self.o_manual, "auto_manual"), (self.o_prune, "prune_modules")):
            cb.blockSignals(True)
            cb.setChecked(getattr(p, attr))
            cb.blockSignals(False)
        n = len(p.summary.manual_ids)
        self.o_manual.setText("Keep manual test cases as skipped tests with their steps as comments"
                              + (f"  ({n} found)" if n else ""))
        self._totals()

    def _changed(self, item, _col):
        path = item.data(0, Qt.UserRole)
        if item.checkState(0) == Qt.Checked:
            self.project.excluded_paths.discard(path)
        else:
            self.project.excluded_paths.add(path)
        self._totals()
        self.win.invalidate_after(1)

    def _option(self, attr, on):
        setattr(self.project, attr, on)
        self.win.invalidate_after(1)

    def _totals(self):
        p = self.project
        chosen = [f for f in p.summary.folders if f.path not in p.excluded_paths]
        self.selected = sum(f.count for f in chosen)
        self.ledger.set([
            (f"{self.selected} of {p.summary.testcases}", "test cases chosen"),
            (f"{len(chosen)} of {len(p.summary.folders)}", "folders chosen"),
            (sum(f.templates for f in chosen), "templates"),
            (sum(f.manual for f in chosen), "manual test cases"),
        ])
        self.win.refresh()

    def primary_enabled(self) -> bool:
        return getattr(self, "selected", 0) > 0


# ============================================================================== 3. Check
class CheckPage(Page):
    title = "Check and repair"
    lead = "Common export problems are fixed automatically. Anything left needs a decision from you."

    def build(self):
        self.ledger = Ledger()
        self.body.addWidget(self.ledger)
        self.banner = Banner("info", "")
        self.body.addWidget(self.banner)
        self.fixed_head = label("Fixed automatically", "heading")
        self.body.addWidget(self.fixed_head)
        self.fixed_box, self.fixed = panel(margins=(20, 6, 20, 6), spacing=0)
        self.body.addWidget(self.fixed_box)
        self.todo_head = label("Needs your decision", "heading")
        self.body.addWidget(self.todo_head)
        self.tree = make_tree(["Test case", "Problem", "Steps", ""], stretch=1, widths={0: 250, 2: 70, 3: 250})
        self.body.addWidget(self.tree)
        self.warn = label("", "hint", wrap=True)
        self.body.addWidget(self.warn)
        self.body.addStretch(1)
        self.result: E.Check | None = None

    def enter(self):
        if self.dirty:
            self.run()

    def run(self):
        self.win.run(lambda log: E.check(self.project, log), self._done, "Checking and repairing")

    def _done(self, c: E.Check):
        self.result, self.dirty = c, False
        self.win.pages[3].dirty = True
        fixed = sum(c.repairs.values())
        self.ledger.set([
            (c.counts.get("testcases", 0), "test cases to convert"),
            (c.counts.get("modules", 0), "modules"),
            (fixed, "problems fixed"),
            (len(c.errors), "need a decision", "err" if c.errors else "ok"),
        ])
        if c.errors:
            self.banner.set("warn", "Some test cases reference things that are not in the export. Decide for each one "
                                    "below, or continue: affected steps are then marked for review in the generated code.")
        else:
            self.banner.set("ok", "The export is consistent. Nothing needs your attention.")
        clear_layout(self.fixed)
        for i, (text, n) in enumerate(c.repairs.items()):
            if i:
                self.fixed.addWidget(rule())
            row = QHBoxLayout()
            row.setContentsMargins(0, 10, 0, 10)
            row.addWidget(label(text))
            row.addStretch(1)
            row.addWidget(label(f"{n:,}", "mono"))
            self.fixed.addLayout(row)
        self.fixed_head.setVisible(bool(c.repairs))
        self.fixed_box.setVisible(bool(c.repairs))
        self.tree.clear()
        for e in c.errors:
            cell = None
            if e["testcase"]:
                b1, b2 = button("Keep as manual", "small"), button("Leave out", "small")
                b1.setToolTip("Convert it as a skipped test with its steps kept as comments.")
                b2.setToolTip("Do not convert this test case.")
                b1.clicked.connect(lambda _=False, n=e["testcase"]: self._decide(n, "manual"))
                b2.clicked.connect(lambda _=False, n=e["testcase"]: self._decide(n, "exclude"))
                cell = [b1, b2]
            it = add_row(self.tree, [e["testcase"] or "(whole export)", e["detail"], e["count"], ""], cell)
            it.setToolTip(1, c.unresolved.get(e["testcase"]) or e["detail"])
        fit_tree(self.tree, 6)
        self.todo_head.setVisible(bool(c.errors))
        self.tree.setVisible(bool(c.errors))
        self.warn.setText(f"{c.warning_total} minor notes, such as controls without identification details. "
                          "They do not block the conversion and are listed in the activity log."
                          if c.warning_total else "")
        self.win.refresh()

    def _decide(self, name: str, what: str):
        ids = E.ids_for_testcase(self.project, name)
        (self.project.manual_ids if what == "manual" else self.project.excluded_ids).update(ids)
        self.win.invalidate_after(2)
        self.run()

    def primary_text(self) -> str:
        n = len(self.result.errors) if self.result else 0
        return f"Continue with {n} unresolved" if n else "Continue"

    def primary_enabled(self) -> bool:
        return self.result is not None and not self.dirty


# ============================================================================== 4. Protect
class ProtectPage(Page):
    title = "Protect personal data"
    lead = ("Tosca test data often holds real names, emails and passwords. They are replaced with made-up values "
            "before any code is generated. Original values stay on this computer and are never shown here.")

    def build(self):
        self.ledger = Ledger()
        self.body.addWidget(self.ledger)
        self.tree = make_tree(["Field", "Detected as", "Values", ""], stretch=0, widths={1: 260, 2: 80, 3: 150})
        self.body.addWidget(self.tree)
        self.kept = label("", "hint", wrap=True)
        self.body.addWidget(self.kept)

        box, lay = panel(spacing=8)
        lay.addWidget(label("Also replace these fields", "field"))
        row = QHBoxLayout()
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("Field names your organisation treats as personal, separated by commas")
        apply = button("Apply")
        apply.clicked.connect(self._apply_extra)
        row.addWidget(self.extra, 1)
        row.addWidget(apply)
        lay.addLayout(row)
        self.body.addWidget(box)

        self.sec_box, lay = panel(spacing=8)
        head = QHBoxLayout()
        head.addWidget(label("Passwords were moved out of the tests", "heading"))
        head.addStretch(1)
        self.b_copy = button("Copy names", "small", "copy")
        self.b_copy.clicked.connect(self._copy)
        head.addWidget(self.b_copy)
        lay.addLayout(head)
        lay.addWidget(label("Set these as environment variables (or in config/local.json) when you run the tests. "
                            "They are never written into the project.", "hint", wrap=True))
        self.secrets = label("", "mono", wrap=True)
        self.secrets.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.secrets)
        self.body.addWidget(self.sec_box)
        self.body.addStretch(1)
        self.result: E.Protection | None = None

    def enter(self):
        if self.dirty:
            self.run()

    def run(self):
        self.win.run(lambda log: E.protect(self.project, log), self._done, "Replacing personal data")

    def _done(self, r: E.Protection):
        self.result, self.dirty = r, False
        secrets = r.counts.get("secret", 0)
        self.ledger.set([(r.total - secrets, "personal values replaced"), (secrets, "passwords moved out"),
                         (len(r.fields), "fields affected")])
        self.tree.clear()
        for name, cat, n in r.fields:
            cell = None
            if cat != "secret":
                cell = button("Keep original", "small")
                cell.setToolTip("Use when this field holds ordinary test data, for example product names.")
                cell.clicked.connect(lambda _=False, f=name: self._keep(f))
            add_row(self.tree, [name, E.CATEGORY_TEXT.get(cat, cat), n, ""], cell)
        fit_tree(self.tree, 6)
        self.tree.setVisible(bool(r.fields))
        keep = self.project.keep_columns
        self.kept.setText("Kept as original: " + ", ".join(keep) if keep else
                          ("Nothing that looks like personal data was found." if not r.fields else ""))
        self.kept.setVisible(bool(self.kept.text()))
        self.sec_box.setVisible(bool(r.secrets))
        self.secrets.setText("\n".join(E.env_var_for(s) for s in r.secrets))
        self.win.refresh()

    def _keep(self, name: str):
        if name not in self.project.keep_columns:
            self.project.keep_columns.append(name)
        self.win.invalidate_after(3)
        self.run()

    def _apply_extra(self):
        self.project.extra_columns = [x.strip() for x in self.extra.text().split(",") if x.strip()]
        self.win.invalidate_after(3)
        self.run()

    def _copy(self):
        QGuiApplication.clipboard().setText(self.secrets.text())
        self.win.set_status("Names copied")

    def primary_enabled(self) -> bool:
        return self.result is not None and not self.dirty


# ============================================================================== 5. Generate
class GeneratePage(Page):
    title = "Generate the Playwright project"
    lead = "Choose where the new project goes. It is a complete pytest project you can open in any editor."
    primary = "Generate project"

    def build(self):
        box, lay = panel(spacing=8)
        lay.addWidget(label("Project folder", "field"))
        self.out = PathField("dir", "Choose the project folder")
        lay.addWidget(self.out)
        self.replace = QCheckBox("Replace the earlier project if this folder already holds one")
        lay.addWidget(self.replace)
        self.body.addWidget(box)

        box, lay = panel(margins=(20, 6, 20, 6), spacing=0)
        self.rows = lay
        self.body.addWidget(label("What you get", "heading"))
        self.body.addWidget(box)
        self.body.addStretch(1)
        self._for = None

    def enter(self):
        p = self.project
        if self._for is not p:
            self._for = p
            self.out.set_text(str(p.default_out))
        c = self.win.pages[2].result
        n_tests = c.counts.get("testcases", 0) if c else 0
        n_mod = c.counts.get("modules", 0) if c else 0
        items = [
            (f"{n_tests} pytest tests", "One file per Tosca test case, in the same folder structure"),
            (f"Page objects for {n_mod} modules", "Every control becomes a named locator, defined once"),
            ("Test data and settings", "Data sheets as JSON, Tosca configuration parameters as settings"),
            ("Migration report", "What was converted, what needs review, and a Tosca-to-file index"),
        ]
        clear_layout(self.rows)
        for i, (head, text) in enumerate(items):
            if i:
                self.rows.addWidget(rule())
            row = QVBoxLayout()
            row.setContentsMargins(0, 10, 0, 10)
            row.setSpacing(2)
            row.addWidget(label(head))
            row.addWidget(label(text, "hint"))
            self.rows.addLayout(row)

    def on_primary(self):
        out = self.out.text()
        if not out:
            self.win.show_error("Choose a project folder first.")
            return
        replace = self.replace.isChecked()
        self.win.run(lambda log: E.generate(self.project, Path(out), replace, log), self._done, "Generating the project")

    def _done(self, g: E.Generated):
        self.win.pages[5].show_result(g)
        self.win.advance()


# ============================================================================== 6. Results
PROMPT = ("Use the tosca-to-playwright skill. Read MIGRATION_REPORT.md, then work through every "
          "TODO(tosca-migration) marker in this project: harden weak locators against the live application, "
          "translate IF/loop and table steps, and replace hard waits. Fix locators in pages/ only. "
          "Do not invent behaviour; leave a TODO and ask when the intent is unclear.")


class ResultsPage(Page):
    title = "Your Playwright project is ready"
    lead = ""
    primary = "Open project folder"

    def build(self):
        self.ledger = Ledger()
        self.body.addWidget(self.ledger)

        box, lay = panel(spacing=10)
        lay.addWidget(label("How reliable the generated locators are", "heading"))
        self.bar = ConfidenceBar()
        lay.addWidget(self.bar)
        self.body.addWidget(box)

        head = QHBoxLayout()
        head.addWidget(label("Tests, most review work first", "heading"))
        head.addStretch(1)
        self.check_pill = pill("", "ok")
        self.check_pill.hide()
        head.addWidget(self.check_pill)
        self.b_check = button("Install and check", None, "play")
        self.b_check.setToolTip("Creates a Python environment in the project, installs its packages "
                                "and asks pytest to list the tests. Needs Python and internet access.")
        self.b_check.clicked.connect(self._check)
        self.b_report = button("Open report", None, "open")
        self.b_report.clicked.connect(lambda: self._open(self.g.out_dir / "MIGRATION_REPORT.md"))
        head.addWidget(self.b_report)
        head.addWidget(self.b_check)
        self.body.addLayout(head)
        self.tree = make_tree(["Test", "File", "To review", ""], stretch=1, widths={0: 260, 2: 90, 3: 140})
        self.body.addWidget(self.tree)

        box, lay = panel(spacing=8)
        row = QHBoxLayout()
        row.addWidget(label("Next: finish the review with Claude Code", "heading"))
        row.addStretch(1)
        b = button("Copy prompt", "small", "copy")
        b.clicked.connect(self._copy)
        row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(label("Generated tests still need a review against the live application. Open the project "
                            "folder in Claude Code and start with this prompt.", "hint", wrap=True))
        self.prompt = QPlainTextEdit(PROMPT)
        self.prompt.setObjectName("prompt")
        self.prompt.setReadOnly(True)
        self.prompt.setFixedHeight(84)
        lay.addWidget(self.prompt)
        self.body.addWidget(box)
        self.body.addStretch(1)
        self.g: E.Generated | None = None

    def show_result(self, g: E.Generated):
        self.g = g
        todos = sum(t["todos"] for t in g.tests)
        self.lead_label.setText(f"Saved in {g.out_dir}")
        self.ledger.set([(len(g.tests), "tests"), (g.stats.get("page_objects", 0), "page objects"),
                         (todos, "places to review", "warn" if todos else "ok"),
                         (g.skipped, "skipped (manual or not web)")])
        self.bar.set(g.locators)
        self.tree.clear()
        for t in g.tests:
            tag = ("Manual", "plain") if t["manual"] else ("Skipped", "plain") if t["skipped"] else \
                  ("Review", "warn") if t["todos"] else ("Ready to run", "ok")
            add_row(self.tree, [t["name"], t["file"], t["todos"] or "-", ""], pill(*tag))
        fit_tree(self.tree, 7)
        self.check_pill.hide()

    def _check(self):
        self.win.run(lambda log: E.setup_and_check(self.g.out_dir, log), self._checked, "Installing and checking")

    def _checked(self, text: str):
        self.check_pill.setText(text)
        self.check_pill.show()

    def _open(self, path: Path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _copy(self):
        QGuiApplication.clipboard().setText(PROMPT)
        self.win.set_status("Prompt copied")

    def on_primary(self):
        self._open(self.g.out_dir)

    def primary_enabled(self) -> bool:
        return self.g is not None
