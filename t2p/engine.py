"""Conversion engine: runs the bundled migration scripts and turns their results into
structured data for the interface. Nothing here imports Qt, so it can be tested headless.

The scripts in engine/scripts are the same ones used by the tosca-to-playwright skill.
They are run in-process (runpy), so the packaged app needs no separate Python install.
Only the Tosca exporter and pytest run as external programs.
"""
from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import struct
import subprocess
import sys
import threading
import traceback
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

LineSink = Callable[[str], None]


class EngineError(Exception):
    """A problem the user can act on; the message is shown as-is."""


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


ENGINE = resource_root() / "engine"
SCRIPTS = ENGINE / "scripts"
TEMPLATE = ENGINE / "assets" / "project_template"
SAMPLE_IR = ENGINE / "assets" / "sample" / "sample_ir.json"
EXPORTER_SRC = ENGINE / "assets" / "ToscaIRExporter"
IS_WINDOWS = sys.platform == "win32"


# --------------------------------------------------------------------------- #
# Running things
# --------------------------------------------------------------------------- #
class _LineWriter:
    def __init__(self, sink: LineSink, store: list[str]):
        self.sink, self.store, self.buf = sink, store, ""

    def write(self, text: str) -> int:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self._emit(line)
        return len(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if self.buf:
            self._emit(self.buf)
            self.buf = ""

    def _emit(self, line: str) -> None:
        line = line.rstrip("\r")
        self.store.append(line)
        if self.sink:
            self.sink(line)


_script_lock = threading.Lock()


def run_script(name: str, args: list[str], on_line: LineSink | None = None) -> tuple[int, list[str]]:
    """Run one bundled script in-process. Returns (exit code, output lines)."""
    script = SCRIPTS / name
    if not script.is_file():
        raise EngineError(f"The app is missing a component: {script}. Reinstall the app.")
    lines: list[str] = []
    writer = _LineWriter(on_line, lines)
    with _script_lock:
        old = sys.argv, sys.stdout, sys.stderr
        sys.argv, sys.stdout, sys.stderr = [str(script), *map(str, args)], writer, writer
        code = 0
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as e:
            if isinstance(e.code, int):
                code = e.code
            elif e.code:
                writer.write(str(e.code) + "\n")
                code = 1
        except Exception:
            writer.write(traceback.format_exc())
            code = 1
        finally:
            writer.close()
            sys.argv, sys.stdout, sys.stderr = old
    return code, lines


def run_process(cmd: list[str], cwd: Path | None = None, on_line: LineSink | None = None,
                env: dict | None = None, shown: str | None = None) -> tuple[int, list[str]]:
    """Run an external program and stream its output. `shown` replaces the logged command."""
    lines: list[str] = []
    if on_line:
        on_line("> " + (shown or " ".join(map(str, cmd))))
    flags = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
    try:
        proc = subprocess.Popen(list(map(str, cmd)), cwd=str(cwd) if cwd else None,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace",
                                env={**os.environ, **(env or {})}, creationflags=flags)
    except OSError as e:
        raise EngineError(f"Could not start {cmd[0]}: {e}") from e
    for raw in proc.stdout:
        line = raw.rstrip("\r\n")
        lines.append(line)
        if on_line:
            on_line(line)
    return proc.wait(), lines


def sections(lines: list[str]) -> dict[str, list[str]]:
    """Split script output on '== Title (n) ==' headers. Text before the first header is ''."""
    out: dict[str, list[str]] = {"": []}
    current = ""
    for line in lines:
        m = re.match(r"^== (.+?)(?: \((\d+)\))? ==$", line.strip())
        if m:
            current = m.group(1)
            out[current] = []
            if m.group(2) is not None:
                out[current + "#total"] = [m.group(2)]
        else:
            out[current].append(line)
    return out


def _pairs(lines: list[str]) -> dict[str, int]:
    res = {}
    for line in lines:
        m = re.match(r"^\s+(.+?):\s+(-?\d+)\s*$", line)
        if m:
            res[m.group(1)] = int(m.group(2))
    return res


# --------------------------------------------------------------------------- #
# Reading the exported file
# --------------------------------------------------------------------------- #
def is_web(tech) -> bool:
    t = str(tech or "").lower()
    return t in ("", "standard", "api") or "html" in t or "browser" in t or t.startswith("web")


def walk_steps(steps):
    for s in steps or []:
        yield s
        for sub in ("steps", "then", "else"):
            yield from walk_steps(s.get(sub))


def tc_steps(tc):
    for key in ("setup", "steps", "teardown"):
        yield from walk_steps(tc.get(key))


def looks_manual(tc: dict, module_ids: set) -> bool:
    """Manual test cases have steps with no module and no attribute links (ManualXTestStep)."""
    leaf = [s for s in tc_steps(tc) if s.get("type", "module") in ("module", "manual")]
    if not leaf:
        return False
    if all(s.get("type") == "manual" for s in leaf):
        return True
    if tc.get("isTemplate"):
        return False
    return all(s.get("type", "module") == "module" and s.get("moduleId") not in module_ids
               and not any(v.get("attributeId") for v in s.get("values") or []) for s in leaf)


@dataclass
class Folder:
    path: str
    count: int = 0
    techs: set = field(default_factory=set)
    manual: int = 0
    templates: int = 0

    @property
    def kind(self) -> str:
        web = [t for t in self.techs if is_web(t)]
        other = [t for t in self.techs if not is_web(t)]
        if other and not web:
            return "nonweb"
        if other:
            return "mixed"
        return "web"

    @property
    def label(self) -> str:
        return self.path or "(top level)"


@dataclass
class Summary:
    project: str
    testcases: int
    modules: int
    attributes: int
    blocks: int
    templates: int
    technologies: Counter
    folders: list[Folder]
    manual_ids: set

    @property
    def nonweb_modules(self) -> int:
        return sum(n for t, n in self.technologies.items() if not is_web(t))


def load_ir(path: Path) -> dict:
    try:
        ir = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise EngineError(f"This file could not be read as an export: {e}") from e
    if not isinstance(ir, dict) or "testcases" not in ir or "modules" not in ir:
        raise EngineError("This file is not a Tosca export made by the exporter "
                          "(it has no 'testcases' and 'modules').")
    return ir


def summarize(ir: dict) -> Summary:
    def count_attrs(attrs):
        return sum(1 + count_attrs(a.get("children")) for a in attrs or [])

    mod_tech = {m.get("id"): str(m.get("technology") or "Html") for m in ir.get("modules", [])}
    module_ids = set(mod_tech)
    folders: dict[str, Folder] = {}
    manual_ids = set()
    for tc in ir.get("testcases", []):
        f = folders.setdefault(str(tc.get("path") or ""), Folder(str(tc.get("path") or "")))
        f.count += 1
        f.templates += 1 if tc.get("isTemplate") else 0
        for s in tc_steps(tc):
            tech = mod_tech.get(s.get("moduleId"))
            if tech and tech.lower() != "standard":
                f.techs.add(tech)
        if looks_manual(tc, module_ids):
            f.manual += 1
            manual_ids.add(tc.get("id"))
    return Summary(
        project=str(ir.get("project") or "Tosca project"),
        testcases=len(ir.get("testcases", [])),
        modules=len(ir.get("modules", [])),
        attributes=sum(count_attrs(m.get("attributes")) for m in ir.get("modules", [])),
        blocks=len(ir.get("blocks", [])),
        templates=sum(1 for t in ir.get("testcases", []) if t.get("isTemplate")),
        technologies=Counter(mod_tech.values()),
        folders=sorted(folders.values(), key=lambda f: f.path.lower()),
        manual_ids=manual_ids,
    )


def default_excluded(summary: Summary) -> set[str]:
    """Folders left out by default: Tosca's bundled examples and folders with no web tests."""
    return {f.path for f in summary.folders
            if "standard module examples" in f.path.lower() or f.kind == "nonweb"}


# --------------------------------------------------------------------------- #
# Project state
# --------------------------------------------------------------------------- #
@dataclass
class Project:
    workdir: Path
    ir_source: Path
    summary: Summary
    excluded_paths: set = field(default_factory=set)
    excluded_ids: set = field(default_factory=set)
    manual_ids: set = field(default_factory=set)
    auto_manual: bool = True
    drop_templates: bool = True
    prune_modules: bool = True
    keep_columns: list = field(default_factory=list)
    extra_columns: list = field(default_factory=list)
    out_dir: Path | None = None

    @property
    def prepared(self) -> Path:
        return self.workdir / "prepared"

    @property
    def ir_scoped(self) -> Path:
        return self.prepared / "tosca_ir.scoped.json"

    @property
    def ir_repaired(self) -> Path:
        return self.prepared / "tosca_ir.repaired.json"

    @property
    def ir_scrubbed(self) -> Path:
        return self.prepared / "tosca_ir.scrubbed.json"

    @property
    def pii_report(self) -> Path:
        return self.prepared / "pii_report.json"

    @property
    def default_out(self) -> Path:
        return self.workdir / "playwright_suite"


def safe_name(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z._ -]+", "_", text).strip(" ._") or "project"


def open_project(ir_path: Path, base_dir: Path) -> Project:
    ir = load_ir(ir_path)
    summary = summarize(ir)
    workdir = Path(base_dir) / safe_name(summary.project)
    (workdir / "export").mkdir(parents=True, exist_ok=True)
    kept = workdir / "export" / "tosca_ir.json"
    if Path(ir_path).resolve() != kept.resolve():
        shutil.copyfile(ir_path, kept)
    return Project(workdir=workdir, ir_source=kept, summary=summary,
                   excluded_paths=default_excluded(summary))


# --------------------------------------------------------------------------- #
# Step: scope + repair + validate
# --------------------------------------------------------------------------- #
@dataclass
class Check:
    counts: dict
    technologies: dict
    repairs: dict            # friendly text -> count
    notes: list              # e.g. dropped templates
    errors: list             # [{"testcase": name, "count": n, "detail": str}]
    error_total: int
    warnings: list
    warning_total: int
    unresolved: dict         # testcase name -> first reason


REPAIR_TEXT = {
    "moduleId_inferred": "Module links recovered from attributes",
    "moduleId_inferred_by_attribute_names": "Module links recovered by matching attribute names",
    "attributeId_inferred_by_name": "Attribute links recovered by name",
    "templates_dropped": "Templates without test data skipped",
    "templates_demoted_to_plain": "Templates without test data kept as plain tests",
    "templates_linked": "Templates linked to data sheets",
    "steps_marked_manual": "Steps marked as manual",
    "modules_pruned": "Unused modules removed",
    "blocks_pruned": "Unused reusable blocks removed",
    "tie_broken_by_sibling_steps": "Duplicate modules resolved from similar steps",
    "tie_broken_identical_modules": "Identical duplicate modules resolved",
    "actionMode_case_fixed": "Action mode spelling normalised",
    "testcases_excluded": "Test cases left out",
}


def _friendly_repair(key: str) -> str:
    m = re.match(r"actionMode_(.+)->(.+)", key)
    if m:
        return f"Abbreviated action modes expanded ({m.group(1)} to {m.group(2)})"
    return REPAIR_TEXT.get(key, key.replace("_", " ").capitalize())


def apply_scope(p: Project) -> dict:
    """Write the scoped export: drop excluded folders/tests, mark manual test cases."""
    ir = load_ir(p.ir_source)
    module_ids = {m.get("id") for m in ir.get("modules", [])}
    manual = set(p.manual_ids) | (p.summary.manual_ids if p.auto_manual else set())
    kept, stats = [], Counter()
    for tc in ir.get("testcases", []):
        if str(tc.get("path") or "") in p.excluded_paths or tc.get("id") in p.excluded_ids:
            stats["excluded"] += 1
            continue
        if tc.get("id") in manual and not tc.get("isTemplate"):
            changed = False
            whole = tc.get("id") in p.manual_ids      # the user decided: the whole test is manual
            for s in tc_steps(tc):
                if s.get("type", "module") == "module" and (whole or s.get("moduleId") not in module_ids):
                    s["type"] = "manual"
                    s.pop("moduleId", None)
                    changed = True
            stats["manual"] += 1 if changed else 0
        kept.append(tc)
    if not kept:
        raise EngineError("No test cases are selected. Tick at least one folder.")
    ir["testcases"] = kept
    ids = {t.get("id") for t in kept}
    for el in ir.get("executionLists", []):
        el["testcaseIds"] = [t for t in el.get("testcaseIds", []) if t in ids]
    p.prepared.mkdir(parents=True, exist_ok=True)
    p.ir_scoped.write_text(json.dumps(ir, ensure_ascii=False), encoding="utf-8")
    return dict(stats)


def check(p: Project, on_line: LineSink | None = None) -> Check:
    scope = apply_scope(p)
    args = [p.ir_scoped, "--out", p.ir_repaired]
    if p.drop_templates:
        args.append("--drop-templates")
    if p.prune_modules:
        args.append("--prune-modules")
    code, rep_lines = run_script("repair_ir.py", args, on_line)
    if code != 0 or not p.ir_repaired.exists():
        raise EngineError("Repair did not finish. Open the activity log for details.")
    _, val_lines = run_script("validate_ir.py", [p.ir_repaired], on_line)
    rep, val = sections(rep_lines), sections(val_lines)

    repairs: dict[str, int] = {}
    if scope.get("excluded"):
        repairs["Test cases left out of this migration"] = scope["excluded"]
    if scope.get("manual"):
        repairs["Manual test cases recognised"] = scope["manual"]
    for k, v in _pairs(rep.get("Repairs", [])).items():
        if v:
            repairs[_friendly_repair(k)] = repairs.get(_friendly_repair(k), 0) + v

    unresolved: dict[str, str] = {}
    for line in rep.get("Unresolved module references", []):
        m = re.match(r"^\s+- testcase '(.*?)' / step '.*?'.*?(?:-> (.*))?$", line)
        if m and m.group(1) not in unresolved:
            unresolved[m.group(1)] = (m.group(2) or "").strip()

    grouped: dict[str, dict] = {}
    for line in val.get("Errors", []):
        m = re.match(r"^\s+- testcase '(.*?)': (.*)$", line)
        name, detail = (m.group(1), m.group(2)) if m else ("", line.strip(" -"))
        if not detail:
            continue
        g = grouped.setdefault(name, {"testcase": name, "count": 0, "detail": _friendly_error(detail)})
        g["count"] += 1
    return Check(
        counts=_pairs(val.get("Counts", [])),
        technologies=_pairs(val.get("Module technologies", [])),
        repairs=repairs,
        notes=[ln.strip() for ln in rep.get("", []) if ln.strip()],
        errors=list(grouped.values()),
        error_total=int((val.get("Errors#total") or ["0"])[0]),
        warnings=[ln.strip(" -") for ln in val.get("Warnings", []) if ln.strip().startswith("-")],
        warning_total=int((val.get("Warnings#total") or ["0"])[0]),
        unresolved=unresolved,
    )


def _friendly_error(detail: str) -> str:
    d = re.sub(r"\s*\((try|if) .*\)$", "", detail)
    if "unknown moduleId" in d:
        return "Steps are not linked to a module"
    if "unknown attributeId" in d:
        return "Steps use controls that were not exported"
    if "missing dataSheet" in d:
        return "Template has no test data"
    if "unknown block" in d:
        return "Uses a reusable block that was not exported"
    return d


def ids_for_testcase(p: Project, name: str) -> set:
    ir = load_ir(p.ir_source)
    return {tc.get("id") for tc in ir.get("testcases", []) if tc.get("name") == name}


# --------------------------------------------------------------------------- #
# Step: data protection
# --------------------------------------------------------------------------- #
CATEGORY_TEXT = {
    "named_field": "Personal details (by field name)", "email": "Email addresses",
    "phone": "Phone numbers", "card": "Payment card numbers", "iban": "Bank account numbers (IBAN)",
    "ssn": "Social security numbers", "ipv4": "IP addresses", "secret": "Passwords and secrets",
}


@dataclass
class Protection:
    counts: dict             # category -> n
    fields: list             # [(field, category, n)]
    secrets: list

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def protect(p: Project, on_line: LineSink | None = None) -> Protection:
    args = [p.ir_repaired, "--out", p.ir_scrubbed, "--report", p.pii_report]
    if p.keep_columns:
        args += ["--keep-columns", ",".join(p.keep_columns)]
    if p.extra_columns:
        args += ["--extra-columns", ",".join(p.extra_columns)]
    code, _ = run_script("scrub_pii.py", args, on_line)
    if code != 0 or not p.ir_scrubbed.exists():
        raise EngineError("Data protection did not finish. Open the activity log for details.")
    rep = json.loads(p.pii_report.read_text(encoding="utf-8"))
    by_field = Counter((loc.get("field") or "(no name)", loc.get("category")) for loc in rep.get("locations", []))
    return Protection(
        counts=dict(rep.get("counts", {})),
        fields=sorted(((f, c, n) for (f, c), n in by_field.items()), key=lambda x: (-x[2], x[0].lower())),
        secrets=list(rep.get("secrets_to_supply", [])),
    )


def env_var_for(secret: str) -> str:
    return "TOSCA_CP_" + re.sub(r"[^0-9A-Za-z]+", "_", secret).upper()


# --------------------------------------------------------------------------- #
# Step: generate
# --------------------------------------------------------------------------- #
@dataclass
class Generated:
    out_dir: Path
    stats: dict
    tests: list              # [{"name", "file", "todos", "skipped"}]

    @property
    def skipped(self) -> int:
        return sum(1 for t in self.tests if t["skipped"])

    @property
    def locators(self) -> dict:
        return {k: self.stats.get("locator_" + k, 0) for k in ("high", "medium", "low", "none")}


def generate(p: Project, out_dir: Path, replace: bool, on_line: LineSink | None = None) -> Generated:
    out_dir = Path(out_dir)
    args = ["--ir", p.ir_scrubbed, "--out", out_dir, "--template", TEMPLATE]
    if out_dir.exists() and any(out_dir.iterdir()):
        # Replacing deletes the folder, so only ever replace a project this app generated.
        if not (out_dir / "migration_manifest.json").is_file():
            raise EngineError("That folder already has other files in it. Choose an empty folder, "
                              "or a folder holding an earlier generated project.")
        if not replace:
            raise EngineError("That folder holds an earlier generated project. Tick "
                              "\"Replace the earlier project\" to overwrite it, or choose another folder.")
        args.append("--force")
    code, lines = run_script("generate_framework.py", args, on_line)
    if code != 0:
        raise EngineError("The project could not be generated. " + (lines[-1] if lines else ""))
    p.out_dir = out_dir
    return read_generated(out_dir, lines)


def read_generated(out_dir: Path, lines: list[str] | None = None) -> Generated:
    stats: dict = {}
    if lines and "{" in lines:
        try:
            start = lines.index("{")
            stats = json.loads("\n".join(lines[start:lines.index("}", start) + 1]))
        except ValueError:
            stats = {}
    manifest = json.loads((out_dir / "migration_manifest.json").read_text(encoding="utf-8"))
    tests = []
    for t in manifest.get("testcases", {}).values():
        try:
            text = (out_dir / t["file"]).read_text(encoding="utf-8")
        except OSError:
            text = ""
        tests.append({"name": t.get("name"), "file": t.get("file"), "todos": t.get("todos", 0),
                      "skipped": "@pytest.mark.skip" in text, "manual": "@pytest.mark.manual" in text})
    stats.setdefault("tests", len(tests))
    stats.setdefault("page_objects", len(manifest.get("modules", {})))
    tests.sort(key=lambda t: (-t["todos"], str(t["name"]).lower()))
    return Generated(out_dir=out_dir, stats=stats, tests=tests)


# --------------------------------------------------------------------------- #
# Checking the generated project (needs a Python install)
# --------------------------------------------------------------------------- #
def find_python() -> list[str] | None:
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    for name, extra in (("py", ["-3"]), ("python", []), ("python3", [])):
        exe = shutil.which(name)
        if exe:
            return [exe, *extra]
    return None


def venv_python(out_dir: Path) -> Path:
    return out_dir / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def setup_and_check(out_dir: Path, on_line: LineSink | None = None) -> str:
    """Create .venv, install requirements, and list the tests pytest finds. Returns a summary."""
    py = find_python()
    if not py:
        raise EngineError("Python was not found on this computer. Install Python 3.10 or later "
                          "from python.org, then try again.")
    vpy = venv_python(out_dir)
    if not vpy.exists():
        code, _ = run_process([*py, "-m", "venv", ".venv"], out_dir, on_line)
        if code != 0:
            raise EngineError("The Python environment could not be created. See the activity log.")
    code, _ = run_process([vpy, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                           "-r", "requirements.txt"], out_dir, on_line)
    if code != 0:
        raise EngineError("The project's packages could not be installed. Check the internet "
                          "connection or proxy, then try again.")
    code, lines = run_process([vpy, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                              out_dir, on_line)
    tail = next((ln for ln in reversed(lines) if ln.strip()), "")
    m = re.search(r"(\d+) tests? collected", tail)
    if code != 0 or not m or "error" in tail.lower():
        raise EngineError("pytest could not load every test: " + (tail or "no output"))
    return f"{m.group(1)} tests found by pytest"


# --------------------------------------------------------------------------- #
# Tosca export (Windows only)
# --------------------------------------------------------------------------- #
def find_tosca_dir() -> Path | None:
    cands = [os.environ.get("COMMANDER_HOME"),
             r"C:\Program Files (x86)\TRICENTIS\Tosca Testsuite\ToscaCommander",
             r"C:\Program Files\TRICENTIS\Tosca Testsuite\ToscaCommander"]
    for c in cands:
        if c and (Path(c) / "TCAPI.dll").is_file():
            return Path(c)
    return None


def detect_tosca_platform(tosca_dir: Path | str) -> str:
    """Return 'x86' or 'x64' for the bitness the Tosca exporter must target.

    TCAPI.dll is an AnyCPU managed assembly; its Machine field (0x14c) does not
    mean 32-bit.  ToscaCommander.exe is the actual host process.  If it is a
    managed assembly too we default to x64 (Tosca 15+ loads 64-bit native
    components even when installed under Program Files (x86)).
    """
    exe = Path(tosca_dir) / "ToscaCommander.exe"
    try:
        with exe.open("rb") as f:
            f.seek(0x3C)
            pe_offset = struct.unpack("<I", f.read(4))[0]
            f.seek(pe_offset)
            if f.read(4) != b"PE\x00\x00":
                return "x64"
            machine = struct.unpack("<H", f.read(2))[0]
            f.seek(pe_offset + 0x18)
            magic = struct.unpack("<H", f.read(2))[0]
            # CLR data-directory entry (index 14) starts at offset 0xe8 (PE32)
            # or 0xf8 (PE32+) from the start of the PE signature.
            clr_off = (pe_offset + 0xe8 if magic == 0x10b else
                       pe_offset + 0xf8 if magic == 0x20b else None)
            if clr_off is None:
                return "x64"
            f.seek(clr_off)
            clr_rva = struct.unpack("<I", f.read(4))[0]
            if clr_rva:
                return "x64"  # managed exe — can't infer bitness from Machine
            return "x86" if machine == 0x14C else "x64"
    except (OSError, struct.error):
        return "x64"


def exporter_locations(base_dir: Path) -> list[Path]:
    app_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else resource_root()
    return [app_dir / "exporter" / "ToscaIRExporter.exe",
            Path(base_dir) / "_exporter" / "bin" / "Release" / "net10.0-windows" / "ToscaIRExporter.exe"]


def find_exporter(base_dir: Path) -> Path | None:
    return next((c for c in exporter_locations(base_dir) if c.is_file()), None)


def build_exporter(base_dir: Path, tosca_dir: Path | None, platform: str,
                   on_line: LineSink | None = None) -> Path:
    if not shutil.which("dotnet"):
        raise EngineError("The .NET SDK was not found. Install the .NET SDK (6 or later) and the "
                          ".NET Framework 4.8 Developer Pack, then try again.")
    if not tosca_dir or not (Path(tosca_dir) / "TCAPI.dll").is_file():
        raise EngineError("Tosca Commander was not found. Set the Tosca folder to the one that "
                          "contains TCAPI.dll.")
    build = Path(base_dir) / "_exporter"
    build.mkdir(parents=True, exist_ok=True)
    for f in EXPORTER_SRC.iterdir():
        if f.is_file():
            shutil.copyfile(f, build / f.name)
    code, _ = run_process(["dotnet", "build", "-c", "Release", f"-p:PlatformTarget={platform}",
                           f"-p:ToscaDir={tosca_dir}"], build, on_line)
    exe = build / "bin" / "Release" / "net10.0-windows" / "ToscaIRExporter.exe"
    if code != 0 or not exe.is_file():
        raise EngineError("The exporter could not be built. See the activity log for the compiler output.")
    return exe


def export_workspace(exe: Path, workspace: str, user: str, password: str, root: str, out: Path,
                     tosca_dir: str, all_modules: bool, on_line: LineSink | None = None) -> Path:
    if not Path(workspace).is_file():
        raise EngineError("The workspace file was not found. Choose the .tws file of your Tosca workspace.")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe), "--workspace", workspace, "--user", user or "Admin", "--password", password or "",
           "--out", str(out)]
    if root.strip():
        cmd += ["--root", root.strip()]
    if tosca_dir.strip():
        cmd += ["--tosca-dir", tosca_dir.strip()]
    if all_modules:
        cmd.append("--all-modules")
    shown = " ".join(c if cmd[i - 1] != "--password" else "****" for i, c in enumerate(cmd))
    code, lines = run_process(cmd, None, on_line, shown=shown)
    if code == 3:
        raise EngineError("Tosca Commander was not found. Set the Tosca folder to the one that contains TCAPI.dll.")
    if code == 4:
        raise EngineError("The exporter and Tosca Commander differ in 32/64-bit. Rebuild the exporter "
                          "with the other setting.")
    if code != 0 or not out.is_file():
        tail = next((ln for ln in reversed(lines) if ln.strip()), "")
        raise EngineError("The export did not finish. " + tail)
    return out
