#!/usr/bin/env python3
"""
generate_framework.py - Convert a Tosca Intermediate Representation (IR) JSON
into a Playwright + Python (pytest) test automation project.

Usage:
    python generate_framework.py --ir tosca_ir.json --out ./playwright_project [--force]

The IR format is documented in references/ir_schema.md. This script is the
deterministic first pass: it produces runnable scaffolding, page objects,
reusable flows, data-driven tests and a migration report. Anything it cannot
translate safely is emitted as a `# TODO(tosca-migration): ...` comment so a
human (or Claude Code) can refine it in the second pass.
"""
from __future__ import annotations

import argparse
import json
import keyword
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

TODO = "# TODO(tosca-migration):"
WEB_TECHNOLOGIES = {"html", "web", "browser", "api", "standard", "", None}

ROLE_MAP = {
    "button": "button", "link": "link", "textbox": "textbox", "textarea": "textbox",
    "checkbox": "checkbox", "radiobutton": "radio", "radio": "radio",
    "combobox": "combobox", "listbox": "listbox", "table": "table",
    "image": "img", "tab": "tab", "heading": "heading", "menuitem": "menuitem",
    "row": "row", "cell": "cell", "dialog": "dialog",
}
FILLABLE = {"textbox", "textarea", "password", "input", "editbox"}
CHECKABLE = {"checkbox", "radiobutton", "radio"}
SELECTABLE = {"combobox", "listbox", "select", "dropdown"}
KEY_MAP = {
    "ENTER": "Enter", "RETURN": "Enter", "TAB": "Tab", "ESC": "Escape", "ESCAPE": "Escape",
    "BACKSPACE": "Backspace", "DELETE": "Delete", "DEL": "Delete", "UP": "ArrowUp",
    "DOWN": "ArrowDown", "LEFT": "ArrowLeft", "RIGHT": "ArrowRight", "HOME": "Home",
    "END": "End", "PAGEUP": "PageUp", "PAGEDOWN": "PageDown", "SPACE": " ",
    "F5": "F5", "F1": "F1",
}
ACTION_MODE_ABBREV = {"i": "input", "v": "verify", "b": "buffer", "w": "waiton",
                      "s": "select", "d": "do", "c": "constraint", "x": "exclude"}
RADIO_GROUPS = {"radiogroup", "radiobuttongroup", "optiongroup", "radiobuttons"}
TOKEN_RE = re.compile(r"\{([A-Z]+)(?:\[(.*?)\])?((?:\[.*?\])*)\}")


# --------------------------------------------------------------------------- #
# Naming helpers
# --------------------------------------------------------------------------- #
def snake(name: str, fallback: str = "item") -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name or ""))
    s = re.sub(r"[^0-9a-zA-Z]+", "_", s).strip("_").lower()
    if not s:
        s = fallback
    if s[0].isdigit():
        s = f"{fallback}_{s}"
    if keyword.iskeyword(s):
        s += "_"
    return s


def pascal(name: str, fallback: str = "Item") -> str:
    parts = re.split(r"[^0-9a-zA-Z]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name or "")))
    s = "".join(p[:1].upper() + p[1:].lower() for p in parts if p)
    if not s:
        s = fallback
    if s[0].isdigit():
        s = fallback + s
    return s


class NameRegistry:
    """Guarantees unique identifiers inside one namespace."""

    def __init__(self):
        self.used: Counter = Counter()

    def unique(self, base: str) -> str:
        self.used[base] += 1
        return base if self.used[base] == 1 else f"{base}_{self.used[base]}"


def ensure_body(lines: list[str], indent: str) -> list[str]:
    """Python needs a statement in every block; Tosca steps may translate to comments only."""
    if not any(ln.strip() and not ln.strip().startswith("#") for ln in lines):
        return lines + [f"{indent}pass"]
    return lines


def lit(v) -> str:
    return repr("" if v is None else str(v))


def props_lower(d: dict | None) -> dict:
    return {str(k).lower(): v for k, v in (d or {}).items() if v not in (None, "")}


# --------------------------------------------------------------------------- #
# Value / dynamic expression translation
# --------------------------------------------------------------------------- #
class ExprContext:
    def __init__(self, in_template: bool = False, in_block: bool = False):
        self.in_template = in_template
        self.in_block = in_block
        self.todos: list[str] = []


def translate_value(raw, ctx: ExprContext) -> str:
    """Translate a Tosca value with dynamic expressions into a Python expression string."""
    if raw is None:
        return "''"
    text = str(raw)
    parts: list[str] = []
    pos = 0
    for m in TOKEN_RE.finditer(text):
        if m.start() > pos:
            parts.append(lit(text[pos:m.start()]))
        parts.append(_token_expr(m, ctx))
        pos = m.end()
    if pos < len(text):
        parts.append(lit(text[pos:]))
    if not parts:
        return "''"
    if len(parts) == 1:
        return parts[0]
    return " + ".join(p if p.startswith("'") or p.startswith('"') else f"str({p})" for p in parts)


def _token_expr(m: re.Match, ctx: ExprContext) -> str:
    kind, arg, rest = m.group(1), m.group(2), m.group(3) or ""
    extra = re.findall(r"\[(.*?)\]", rest)
    if kind == "B":
        return f"buffers[{lit(arg)}]"
    if kind == "CP":
        return f"settings.cp({lit(arg)})"
    if kind == "XL":
        if ctx.in_template:
            return f"row[{lit(arg)}]"
        ctx.todos.append(f"XL reference {m.group(0)} outside a template test case")
        return f"row[{lit(arg)}]"
    if kind == "PL":
        if ctx.in_block:
            return f"params[{lit(arg)}]"
        ctx.todos.append(f"PL reference {m.group(0)} outside a reusable block")
        return f"params[{lit(arg)}]"
    if kind == "RND":
        return f"rt.rnd({lit(arg)})"
    if kind == "DATE":
        args = [arg or ""] + extra
        return "rt.tosca_date(" + ", ".join(lit(a) for a in args) + ")"
    if kind == "MATH":
        return f"rt.math_expr({lit(arg)}, buffers)"
    if kind == "NUMBEROFDAYS":
        return f"rt.number_of_days({lit(arg)})"
    if kind == "STRINGTOLOWER":
        return f"str({lit(arg)}).lower()"
    if kind == "STRINGTOUPPER":
        return f"str({lit(arg)}).upper()"
    if kind == "TRIM":
        return f"str({lit(arg)}).strip()"
    ctx.todos.append(f"Unsupported dynamic expression {m.group(0)} kept as literal")
    return lit(m.group(0))


# --------------------------------------------------------------------------- #
# Locator strategy
# --------------------------------------------------------------------------- #
def css_id_ok(v: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_][\w-]*", v))


def infer_control_type(attr: dict) -> str:
    """Tosca exports do not always carry a ControlType. Fall back to the HTML tag/type
    (Tag=A -> link, BUTTON -> button, INPUT type=checkbox -> checkbox, ...)."""
    p = props_lower(attr.get("properties"))
    ct = str(attr.get("controlType") or p.get("controltype") or "").strip().lower()
    if ct:
        return ct
    tag = str(p.get("tag") or p.get("tagname") or "").strip().lower()
    typ = str(p.get("type") or "").strip().lower()
    if tag == "a":
        return "link"
    if tag == "button":
        return "button"
    if tag == "select":
        return "combobox"
    if tag == "textarea":
        return "textarea"
    if tag == "input":
        return {"checkbox": "checkbox", "radio": "radiobutton", "submit": "button", "button": "button",
                "reset": "button", "image": "button", "password": "textbox", "file": "fileinput",
                }.get(typ, "textbox")
    if tag in ("img",):
        return "image"
    if re.fullmatch(r"h[1-6]", tag):
        return "heading"
    return ""


CLICKABLE = {"link", "button", "menuitem", "tab", "image"}


def build_locator(attr: dict, base: str) -> tuple[str, str, str]:
    """Wraps _build_locator_raw: links and buttons found by id/name/css/xpath get a visibility
    filter, because apps often render hidden duplicates (responsive menus) with the same id,
    which Playwright rejects as a strict-mode violation. Role and test-id locators need none."""
    expr, conf, why = _build_locator_raw(attr, base)
    ctype = infer_control_type(attr)
    if ctype in CLICKABLE and conf != "none" and ".get_by_role(" not in expr and ".get_by_test_id(" not in expr:
        expr += ".locator('visible=true')"
        why += " + visible filter"
    return expr, conf, why


def _build_locator_raw(attr: dict, base: str) -> tuple[str, str, str]:
    """
    Returns (python_expression, confidence, rationale) for a Tosca module attribute.
    `base` is the Python expression of the parent (self.page or a parent locator).
    Priority follows Playwright best practice: test-id > role+name > id > label >
    name > placeholder > text > css > xpath.
    """
    p = props_lower(attr.get("properties"))
    ctype = infer_control_type(attr)
    name_text = p.get("arialabel") or p.get("aria-label") or p.get("innertext") or p.get("value") \
        if ctype in ("button", "link", "tab", "menuitem", "heading") else (p.get("arialabel") or p.get("aria-label"))

    for key in ("data-testid", "data-test", "data-qa", "testid"):
        if key in p:
            return f"{base}.get_by_test_id({lit(p[key])})", "high", f"{key}"
    if ctype in ROLE_MAP and name_text:
        return (f"{base}.get_by_role({lit(ROLE_MAP[ctype])}, name={lit(name_text)}, exact=True)",
                "high", "role+accessible name")
    if "id" in p and not re.search(r"\d{4,}|ember\d|ext-gen|__\w{6,}", str(p["id"])):
        v = str(p["id"])
        expr = f"{base}.locator({lit('#' + v)})" if css_id_ok(v) else f"{base}.locator({lit(f'[id={json.dumps(v)}]')})"
        return expr, "high", "id"
    if "label" in p:
        return f"{base}.get_by_label({lit(p['label'])}, exact=True)", "medium", "label"
    if "name" in p:
        tag = str(p.get("tag", "")).lower()
        sel = f'{tag}[name={json.dumps(str(p["name"]))}]' if re.fullmatch(r"[a-z]+", tag) else f'[name={json.dumps(str(p["name"]))}]'
        return f"{base}.locator({lit(sel)})", "medium", "name attribute"
    if "placeholder" in p:
        return f"{base}.get_by_placeholder({lit(p['placeholder'])}, exact=True)", "medium", "placeholder"
    if "title" in p and ctype not in ("", "window", "page"):
        return f"{base}.get_by_title({lit(p['title'])}, exact=True)", "medium", "title"
    if "innertext" in p:
        expr = f"{base}.get_by_text({lit(p['innertext'])}, exact=True)"
        if ctype in ROLE_MAP:
            expr = f"{base}.get_by_role({lit(ROLE_MAP[ctype])}).filter(has_text={lit(p['innertext'])})"
        return expr, "low", "inner text"
    if "classname" in p:
        tag = str(p.get("tag", "")).lower() if re.fullmatch(r"[a-zA-Z]+", str(p.get("tag", ""))) else ""
        classes = ".".join(c for c in str(p["classname"]).split() if re.fullmatch(r"[\w-]+", c))
        if classes:
            return f"{base}.locator({lit(tag + '.' + classes)}).first", "low", "class name (brittle)"
    if "xpath" in p:
        return f"{base}.locator({lit('xpath=' + str(p['xpath']))})", "low", "xpath (brittle)"
    if "id" in p:  # dynamic-looking id as last resort
        v = str(p["id"])
        return f"{base}.locator({lit(f'[id={json.dumps(v)}]')})", "low", "id looks dynamic"
    return (f"{base}.locator('TODO_LOCATOR')", "none",
            f"no usable technical property (had: {', '.join(sorted(p)) or 'none'})")


# --------------------------------------------------------------------------- #
# Generator
# --------------------------------------------------------------------------- #
class Generator:
    def __init__(self, ir: dict, out: Path, template_dir: Path):
        self.ir = ir
        self.out = out
        self.template_dir = template_dir
        self.modules = {m["id"]: m for m in ir.get("modules", [])}
        self.blocks = {b["id"]: b for b in ir.get("blocks", [])}
        self.sheets = {s["name"]: s for s in ir.get("dataSheets", [])}
        self.attr_index: dict[str, dict] = {}       # attributeId -> info
        self.module_info: dict[str, dict] = {}      # moduleId -> page object info
        self.manifest: dict = {"modules": {}, "testcases": {}, "blocks": {}}
        self.report = defaultdict(list)
        self.stats = Counter()
        self.markers: set[str] = set()
        self.el_by_tc: dict[str, list[str]] = defaultdict(list)
        for el in ir.get("executionLists", []):
            mk = "el_" + snake(el.get("name"), "list")
            self.markers.add(mk)
            for tid in el.get("testcaseIds", []):
                self.el_by_tc[tid].append(mk)

    # ---------------- files ----------------
    def write(self, rel: str, content: str):
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    # ---------------- modules -> page objects ----------------
    def standard_kind(self, module: dict) -> str | None:
        n = re.sub(r"[^a-z]", "", str(module.get("name", "")).lower())
        if "openurl" in n:
            return "open_url"
        if "closebrowser" in n:
            return "close_browser"
        if n in ("wait", "tboxwait") or n.endswith("tboxwait"):
            return "wait"
        if "setbuffer" in n:
            return "set_buffer"
        if "startprogram" in n or "windowoperation" in n or "evaluationtool" in n:
            return "unsupported_standard"
        return None

    def is_web(self, module: dict) -> bool:
        tech = str(module.get("technology") or "").lower()
        # Tosca reports web modules as Html, HtmlDocument, Html5, Web, Browser...
        return tech in WEB_TECHNOLOGIES or "html" in tech or "browser" in tech or tech.startswith("web")

    def gen_pages(self):
        file_names = NameRegistry()
        for mid, mod in self.modules.items():
            kind = self.standard_kind(mod)
            if kind:
                self.module_info[mid] = {"standard": kind, "module": mod}
                continue
            if not self.is_web(mod):
                self.module_info[mid] = {"unsupported": True, "module": mod}
                self.report["unsupported_modules"].append(f"{mod.get('name')} (technology: {mod.get('technology')})")
                continue
            fname = file_names.unique(snake(mod.get("name"), "module"))
            base_cls = pascal(mod.get("name"), "Module")
            cls = base_cls if re.search(r"(Page|Screen|Dialog|View|Form)$", base_cls) else base_cls + "Page"
            attr_names = NameRegistry()
            lines = [
                '"""Page object migrated from Tosca module.',
                "",
                f"Tosca module : {mod.get('name')}",
                f"Tosca id     : {mid}",
                f"Technology   : {mod.get('technology') or 'Html'}",
                '"""',
                "from playwright.sync_api import Locator, Page",
                "",
                "",
                f"class {cls}:",
            ]
            mp = props_lower(mod.get("properties"))
            hint = ", ".join(f"{k}={v}" for k, v in mp.items() if k in ("title", "url", "caption"))
            if hint:
                lines.append(f'    """Tosca module selection: {hint}"""')
                lines.append("")
            lines += ["    def __init__(self, page: Page):", "        self.page = page", ""]
            if "url" in mp:
                url = str(mp["url"]).replace("*", "")
                lines.append(f"    URL_HINT = {lit(url)}  # from Tosca module 'Url' property (wildcards removed)")
                lines.append("")
            self._emit_attrs(mod.get("attributes", []), "self.page", lines, attr_names, mid, [], cls, fname)
            self.write(f"pages/{fname}.py", "\n".join(lines).rstrip() + "\n")
            self.module_info[mid] = {"class": cls, "file": fname, "var": snake(cls, "page")}
            self.manifest["modules"][mid] = {"name": mod.get("name"), "file": f"pages/{fname}.py", "class": cls}
            self.stats["page_objects"] += 1

    def _emit_attrs(self, attrs, base, lines, names, mid, path, cls, fname):
        for attr in attrs or []:
            prop = names.unique(snake(attr.get("name"), "element"))
            expr, conf, why = build_locator(attr, base)
            self.stats[f"locator_{conf}"] += 1
            p = props_lower(attr.get("properties"))
            ctype = infer_control_type(attr)
            tech = "; ".join(f"{k}={v}" for k, v in sorted(p.items()) if k != "controltype")[:160]
            lines.append("    @property")
            lines.append(f"    def {prop}(self) -> Locator:")
            lines.append(f"        # tosca: '{'/'.join(path + [str(attr.get('name'))])}' [{ctype or 'unknown'}] {tech}")
            if conf in ("low", "none"):
                lines.append(f"        {TODO} locator confidence={conf} ({why}); prefer role/label/test-id")
                self.report["weak_locators"].append(f"{cls}.{prop}: {why}")
            lines.append(f"        return {expr}")
            lines.append("")
            self.attr_index[attr["id"]] = {"module": mid, "prop": prop, "controlType": ctype,
                                           "name": attr.get("name"), "confidence": conf}
            if attr.get("children"):
                self._emit_attrs(attr["children"], f"self.{prop}", lines, names, mid,
                                 path + [str(attr.get("name"))], cls, fname)

    # ---------------- steps ----------------
    def translate_steps(self, steps, ctx: ExprContext, indent: str, used_pages: dict) -> list[str]:
        out: list[str] = []
        for step in steps or []:
            if step.get("disabled"):
                out.append(f"{indent}# (disabled in Tosca) step: {step.get('name')}")
                continue
            t = step.get("type", "module")
            if t == "folder":
                out.append(f"{indent}# --- {step.get('name')} ---")
                out += self.translate_steps(step.get("steps"), ctx, indent, used_pages)
            elif t == "block":
                out += self._block_call(step, ctx, indent)
            elif t == "module":
                out += self._module_step(step, ctx, indent, used_pages)
            elif t == "manual":
                self.stats["manual_steps"] += 1
                out.append(f"{indent}# MANUAL step: {step.get('name')}")
                for v in step.get("values", []):
                    val = str(v.get("value") or "").replace("\n", " ")[:120]
                    out.append(f"{indent}#   {v.get('attributeName')} [{v.get('actionMode') or 'Input'}]: {val}")
            elif t in ("if", "loop", "while"):
                self.stats["control_flow_todo"] += 1
                out.append(f"{indent}{TODO} Tosca {t.upper()} construct '{step.get('name')}' needs manual translation.")
                out.append(f"{indent}#   condition/raw: {json.dumps(step.get('condition') or step.get('raw'))[:200]}")
                for sub in ("then", "steps", "else"):
                    if step.get(sub):
                        out.append(f"{indent}# [{sub}] branch:")
                        out += [indent + "# " + ln.strip() for ln in
                                self.translate_steps(step[sub], ctx, "", used_pages)]
            else:
                out.append(f"{indent}{TODO} unknown step type '{t}': {step.get('name')}")
        return out

    def _block_call(self, step, ctx, indent):
        bid = step.get("blockId")
        blk = self.blocks.get(bid)
        if not blk:
            self.stats["missing_refs"] += 1
            return [f"{indent}{TODO} reference to missing reusable block {bid} ({step.get('name')})"]
        fn = self.manifest["blocks"].get(bid, {}).get("function") or snake(blk.get("name"), "block")
        args = ", ".join(f"{lit(k)}: {translate_value(v, ctx)}" for k, v in (step.get("params") or {}).items())
        return [f"{indent}blocks.{fn}(page, buffers, {{{args}}})"]

    def _module_step(self, step, ctx, indent, used_pages):
        mid = step.get("moduleId")
        info = self.module_info.get(mid)
        name = step.get("name") or (self.modules.get(mid) or {}).get("name")
        out = [f"{indent}# Step: {name}"]
        if not info:
            self.stats["missing_refs"] += 1
            return out + [f"{indent}{TODO} step references unknown module {mid}"]
        if info.get("unsupported"):
            self.stats["unsupported_steps"] += 1
            return out + [f"{indent}{TODO} module technology '{info['module'].get('technology')}' "
                          "is not automatable with Playwright; keep in Tosca or use another tool."]
        if "standard" in info:
            return out + self._standard_step(info["standard"], step, ctx, indent)
        var = info["var"]
        used_pages[var] = info
        for val in step.get("values", []):
            out += self._value_line(val, var, ctx, indent)
        return out

    def _standard_step(self, kind, step, ctx, indent):
        vals = step.get("values", [])
        by_name = {str(v.get("attributeName", "")).lower(): v for v in vals}
        if kind == "open_url":
            url = (by_name.get("url") or (vals[0] if vals else {})).get("value", "")
            return [f"{indent}page.goto({translate_value(url, ctx)})"]
        if kind == "close_browser":
            return [f"{indent}# Close browser: handled by the pytest-playwright page fixture"]
        if kind == "wait":
            v = str((vals[0] if vals else {}).get("value", "1000"))
            ms = v if v.isdigit() else f"int({translate_value(v, ctx)})"
            return [f"{indent}{TODO} hard wait migrated from TBox Wait; replace with an expect() condition",
                    f"{indent}page.wait_for_timeout({ms})"]
        if kind == "set_buffer":
            return [f"{indent}buffers[{lit(v.get('attributeName'))}] = {translate_value(v.get('value'), ctx)}"
                    for v in vals] or [f"{indent}{TODO} empty Set Buffer step"]
        self.stats["unsupported_steps"] += 1
        return [f"{indent}{TODO} standard module step not translated: {step.get('name')}"]

    def _value_line(self, val, var, ctx, indent) -> list[str]:
        a = self.attr_index.get(val.get("attributeId"))
        mode = str(val.get("actionMode") or "Input").strip().lower()
        mode = ACTION_MODE_ABBREV.get(mode, mode)  # some Tosca versions export 'I', 'V', ...
        raw = val.get("value")
        if not a:
            self.stats["missing_refs"] += 1
            return [f"{indent}{TODO} unknown attribute {val.get('attributeId')} ({val.get('attributeName')})"]
        loc = f"{var}.{a['prop']}"
        ctype = a["controlType"]
        raw_s = "" if raw is None else str(raw)
        self.stats[f"action_{mode}"] += 1

        if mode == "input":
            if raw_s == "":
                return []  # Tosca skips empty input values
            up = raw_s.strip().upper()
            if up in ("{CLICK}", "{LEFTCLICK}", "X") and ctype not in CHECKABLE | FILLABLE:
                return [f"{indent}{loc}.click()"]
            if up == "{CLICK}":
                return [f"{indent}{loc}.click()"]
            if up == "{DOUBLECLICK}":
                return [f"{indent}{loc}.dblclick()"]
            if up == "{RIGHTCLICK}":
                return [f"{indent}{loc}.click(button='right')"]
            if up in ("{MOUSEOVER}", "{HOVER}"):
                return [f"{indent}{loc}.hover()"]
            km = re.fullmatch(r"\{([A-Z0-9]+)\}", up)
            if km and km.group(1) in KEY_MAP:
                return [f"{indent}{loc}.press({lit(KEY_MAP[km.group(1)])})"]
            sk = re.fullmatch(r"\{SENDKEYS\[(.*)\]\}", raw_s.strip(), re.I)
            if sk:
                return [f"{indent}{loc}.press_sequentially({translate_value(sk.group(1), ctx)})"]
            if ctype in CLICKABLE:
                return [f"{indent}{TODO} Input value {raw_s!r} on a {ctype}; interpreted as a click",
                        f"{indent}{loc}.click()"]
            if ctype in CHECKABLE:
                if up in ("TRUE", "X", "1", "ON", "YES"):
                    return [f"{indent}{loc}.check()"]
                if up in ("FALSE", "0", "OFF", "NO"):
                    return [f"{indent}{loc}.uncheck()"]
            if ctype in SELECTABLE:
                return [f"{indent}{loc}.select_option(label={translate_value(raw, ctx)})"]
            if ctype in RADIO_GROUPS or (a["confidence"] == "none" and ctype not in FILLABLE):
                # Tosca often models radio groups as one attribute and picks the option by its
                # label text (value 'Male', 'Yes', ...). Choose the option by label instead.
                return [f"{indent}{TODO} '{a['name']}' had no technical properties; assumed a radio/option "
                        "group selected by label. Verify against the page.",
                        f"{indent}page.get_by_label({translate_value(raw, ctx)}, exact=True).check()"]
            trailing = re.search(r"\{(ENTER|TAB)\}$", raw_s, re.I)
            if trailing:
                body = raw_s[:trailing.start()]
                return [f"{indent}{loc}.fill({translate_value(body, ctx)})",
                        f"{indent}{loc}.press({lit(KEY_MAP[trailing.group(1).upper()])})"]
            if ctype in FILLABLE or ctype == "":
                return [f"{indent}{loc}.fill({translate_value(raw, ctx)})"]
            return [f"{indent}{TODO} Input on '{ctype}' control; verify the intended interaction",
                    f"{indent}{loc}.fill({translate_value(raw, ctx)})"]

        if mode in ("verify", "waiton"):
            return self._verify(val, loc, ctype, ctx, indent, wait=(mode == "waiton"))

        if mode == "buffer":
            target = raw_s or a["name"]
            prop = str(val.get("property") or "").lower()
            getter = "input_value()" if ctype in FILLABLE | SELECTABLE else "inner_text().strip()"
            if prop and prop not in ("value", "innertext", "text"):
                getter = f"get_attribute({lit(val.get('property'))})"
            return [f"{indent}buffers[{lit(target)}] = {loc}.{getter}"]

        if mode == "do":
            return [f"{indent}{loc}.click()"]

        if mode == "select":
            if raw_s and ctype in SELECTABLE:
                return [f"{indent}{loc}.select_option(label={translate_value(raw, ctx)})"]
            return [f"{indent}# Select (navigation to '{a['name']}') - no action needed in Playwright"]

        if mode in ("constraint", "exclude"):
            self.stats["table_todo"] += 1
            return [f"{indent}{TODO} Tosca {mode} on '{a['name']}' = {raw_s!r}: implement as a row filter, e.g.",
                    f"{indent}#   row = page.get_by_role('row').filter(has_text=<value>)"]

        return [f"{indent}{TODO} ActionMode '{val.get('actionMode')}' on {loc} not translated (value={raw_s!r})"]

    def _verify(self, val, loc, ctype, ctx, indent, wait):
        raw = val.get("value")
        raw_s = "" if raw is None else str(raw).strip()
        op = str(val.get("operator") or "=").strip()
        prop = str(val.get("property") or "").lower()
        timeout = ", timeout=settings.wait_on_timeout_ms" if wait else ""
        truthy = raw_s.upper() in ("TRUE", "X", "1", "YES")
        falsy = raw_s.upper() in ("FALSE", "0", "NO")
        neg = "not_" if (op in ("!=", "<>") or falsy) else ""
        if prop in ("visible", "exists"):
            return [f"{indent}expect({loc}).{neg}to_be_visible({timeout.lstrip(', ')})"]
        if prop == "enabled":
            return [f"{indent}expect({loc}).{neg}to_be_enabled({timeout.lstrip(', ')})"]
        if prop in ("checked", "selected") and (truthy or falsy):
            return [f"{indent}expect({loc}).{neg}to_be_checked({timeout.lstrip(', ')})"]
        if prop and prop not in ("value", "innertext", "text"):
            return [f"{indent}expect({loc}).{'not_' if op in ('!=', '<>') else ''}to_have_attribute("
                    f"{lit(val.get('property'))}, {translate_value(raw, ctx)}{timeout})"]
        if raw_s == "" and wait:
            return [f"{indent}expect({loc}).to_be_visible({timeout.lstrip(', ')})"]
        if ctype in CHECKABLE and (truthy or falsy):
            return [f"{indent}expect({loc}).{neg}to_be_checked({timeout.lstrip(', ')})"]
        expected = translate_value(raw, ctx)
        if raw_s.startswith("*") or raw_s.endswith("*"):
            stripped = raw_s.strip("*")
            return [f"{indent}expect({loc}).to_contain_text({translate_value(stripped, ctx)}{timeout})"]
        if op.lower() in ("contains", "=~"):
            return [f"{indent}expect({loc}).to_contain_text({expected}{timeout})"]
        if op in ("<", ">", "<=", ">="):
            return [f"{indent}actual = rt.to_number({loc}.{'input_value()' if ctype in FILLABLE else 'inner_text()'})",
                    f"{indent}assert actual {op} rt.to_number({expected}), "
                    f"f\"{{actual}} {op} {{{expected}}} failed\""]
        method = "to_have_value" if ctype in FILLABLE | SELECTABLE else "to_have_text"
        n = "not_" if op in ("!=", "<>") else ""
        return [f"{indent}expect({loc}).{n}{method}({expected}{timeout})"]

    # ---------------- blocks ----------------
    def gen_blocks(self):
        names = NameRegistry()
        for bid, blk in self.blocks.items():
            self.manifest["blocks"][bid] = {"name": blk.get("name"),
                                            "function": names.unique(snake(blk.get("name"), "block"))}
        body = ['"""Reusable flows migrated from Tosca Reusable TestStep Blocks / Libraries."""',
                "from playwright.sync_api import Page, expect  # noqa: F401", "",
                "from config.settings import settings  # noqa: F401",
                "from utils import tosca_runtime as rt  # noqa: F401", "PAGES_IMPORTS", "", ""]
        all_pages: dict = {}
        for bid, blk in self.blocks.items():
            fn = self.manifest["blocks"][bid]["function"]
            ctx = ExprContext(in_block=True)
            used: dict = {}
            steps = self.translate_steps(blk.get("steps"), ctx, "    ", used)
            params = blk.get("parameters") or []
            doc = [f'    """Tosca block: {blk.get("name")} (id {bid})']
            if params:
                doc.append("")
                doc.append("    Business parameters:")
                doc += [f"        {p.get('name')}: default={p.get('default')!r}" for p in params]
            doc.append('    """')
            defaults = {p.get("name"): p.get("default") for p in params if p.get("default") is not None}
            lines = [f"def {fn}(page: Page, buffers: dict, params: dict | None = None) -> None:"] + doc
            lines.append(f"    params = {{**{json.dumps(defaults)}, **(params or {{}})}}")
            for var, info in used.items():
                lines.append(f"    {var} = {info['class']}(page)")
                all_pages[var] = info
            lines += [f"    {TODO} {t}" for t in ctx.todos]
            lines += ensure_body(steps, "    ")
            body += lines + ["", ""]
        imports = "\n".join(sorted({f"from pages.{i['file']} import {i['class']}" for i in all_pages.values()}))
        self.write("flows/blocks.py", "\n".join(body).replace("PAGES_IMPORTS", imports).rstrip() + "\n")
        self.write("flows/__init__.py", "")
        self.stats["blocks"] = len(self.blocks)

    # ---------------- test cases ----------------
    def gen_tests(self):
        file_names = NameRegistry()
        for tc in self.ir.get("testcases", []):
            self._gen_test(tc, file_names)

    def _gen_test(self, tc, file_names):
        folder = "/".join(snake(p, "folder") for p in str(tc.get("path") or "").split("/") if p)
        fname = file_names.unique(f"{folder}/test_{snake(tc.get('name'), 'case')}" if folder
                                  else f"test_{snake(tc.get('name'), 'case')}")
        func = "test_" + snake(tc.get("name"), "case")
        is_tpl = bool(tc.get("isTemplate") and tc.get("dataSheet"))
        ctx = ExprContext(in_template=is_tpl)
        used: dict = {}
        steps = self.translate_steps(tc.get("steps"), ctx, "        " if tc.get("teardown") else "    ", used)
        teardown = self.translate_steps(tc.get("teardown"), ctx, "        ", used) if tc.get("teardown") else []
        setup = self.translate_steps(tc.get("setup"), ctx, "    ", used) if tc.get("setup") else []

        uses_blocks = "blocks." in "\n".join(steps + teardown + setup)
        decorators = [f"@pytest.mark.tosca(id={lit(tc.get('id'))}, path={lit(tc.get('path') or '')})"]
        for tag in tc.get("tags") or []:
            mk = snake(tag, "tag")
            self.markers.add(mk)
            decorators.append(f"@pytest.mark.{mk}")
        for mk in self.el_by_tc.get(tc.get("id"), []):
            decorators.append(f"@pytest.mark.{mk}")
        tech_block = any("not automatable with Playwright" in s for s in steps)
        is_manual = bool(tc.get("steps")) and all(st.get("type") == "manual" for st in tc["steps"])
        if is_manual:
            self.markers.add("manual")
            decorators.append("@pytest.mark.manual")
            decorators.append('@pytest.mark.skip(reason="Manual test case in Tosca; automate using existing page objects")')
            self.report["manual_tests"].append(tc.get("name"))
            steps = [f"    {TODO} manual Tosca test case: automate these steps with the page objects in pages/"] + steps
        elif tech_block:
            decorators.append('@pytest.mark.skip(reason="TOSCA-MIGRATION: contains non-web technology steps")')
            self.report["skipped_tests"].append(tc.get("name"))

        params_sig = "page: Page, buffers: dict"
        if is_tpl:
            sheet = snake(tc["dataSheet"], "data")
            decorators.append(f'@pytest.mark.parametrize("row", rt.load_rows({lit(sheet)}), ids=rt.row_id)')
            params_sig += ", row: dict"
            if tc["dataSheet"] not in self.sheets:
                self.report["missing_data"].append(f"{tc.get('name')} -> {tc['dataSheet']}")
        if any("params[" in s for s in steps):
            params_sig += ", params: dict"  # unusual; params fixture provided

        lines = ['"""Migrated from Tosca test case.', "",
                 f"Tosca test case : {tc.get('name')}",
                 f"Tosca id        : {tc.get('id')}",
                 f"Tosca path      : {tc.get('path') or '/'}"]
        if tc.get("description"):
            lines += ["", "Description:", *("    " + d for d in str(tc["description"]).splitlines())]
        lines += ['"""', "import pytest", "from playwright.sync_api import Page, expect  # noqa: F401", "",
                  "from config.settings import settings  # noqa: F401",
                  "from utils import tosca_runtime as rt  # noqa: F401"]
        if uses_blocks:
            lines.append("from flows import blocks")
        lines += sorted({f"from pages.{i['file']} import {i['class']}" for i in used.values()})
        lines += ["", ""] + decorators + [f"def {func}({params_sig}) -> None:"]
        for var, info in used.items():
            lines.append(f"    {var} = {info['class']}(page)")
        lines += [f"    {TODO} {t}" for t in dict.fromkeys(ctx.todos)]
        lines += setup
        if teardown:
            lines += (["    try:"] + ensure_body(steps, "        ") +
                      ["    finally:", "        # Tosca cleanup steps"] + ensure_body(teardown, "        "))
        else:
            lines += ensure_body(steps or [f"    {TODO} test case has no translatable steps"], "    ")
        content = "\n".join(lines).rstrip() + "\n"
        self.write(f"tests/{fname}.py", content)
        self.stats["tests"] += 1
        self.stats["todos"] += content.count(TODO)
        self.manifest["testcases"][tc.get("id")] = {"name": tc.get("name"), "file": f"tests/{fname}.py",
                                                     "function": func, "todos": content.count(TODO)}

    # ---------------- data & config ----------------
    def gen_data(self):
        for name, sheet in self.sheets.items():
            rows = sheet.get("rows") or []
            self.write(f"data/{snake(name, 'data')}.json", json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
            self.stats["data_rows"] += len(rows)
        cfg = self.ir.get("config") or {}
        self.write("config/config.json", json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")

    def gen_static(self):
        assets = self.template_dir
        for src in assets.rglob("*"):
            if src.is_file():
                rel = src.relative_to(assets)
                dst = self.out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
        for pkg in ("pages", "tests", "utils", "config"):
            init = self.out / pkg / "__init__.py"
            init.parent.mkdir(parents=True, exist_ok=True)
            if not init.exists():
                init.write_text("")
        markers = ["tosca(id, path): traceability back to the Tosca test case"] + \
                  [f"{m}: migrated from Tosca tag / execution list" for m in sorted(self.markers)]
        ini = (self.out / "pytest.ini").read_text(encoding="utf-8")
        ini = ini.replace("    MARKERS_PLACEHOLDER", "\n".join("    " + m for m in markers))
        (self.out / "pytest.ini").write_text(ini, encoding="utf-8")

    def gen_report(self):
        s = self.stats
        total_loc = sum(s[k] for k in s if k.startswith("locator_")) or 1
        lines = [
            f"# Tosca → Playwright migration report: {self.ir.get('project', 'project')}", "",
            "Generated by the tosca-to-playwright skill (first, deterministic pass).",
            "Search the code for `TODO(tosca-migration)` to find every item needing review.", "",
            "## Summary", "",
            "| Item | Count |", "|---|---|",
            f"| Test cases generated | {s['tests']} |",
            f"| Page objects generated | {s['page_objects']} |",
            f"| Reusable blocks → flows | {s['blocks']} |",
            f"| Data rows migrated | {s['data_rows']} |",
            f"| TODO markers in tests | {s['todos']} |",
            f"| Unsupported (non-web) steps | {s['unsupported_steps']} |",
            f"| Control-flow constructs needing manual work | {s['control_flow_todo']} |",
            f"| Table constraint/exclude steps | {s['table_todo']} |",
            f"| Missing references | {s['missing_refs']} |",
            f"| Manual test cases (not automated in Tosca) | {len(self.report['manual_tests'])} |", "",
            "## Locator confidence", "",
            "| Confidence | Count | Share |", "|---|---|---|",
        ]
        for c in ("high", "medium", "low", "none"):
            lines.append(f"| {c} | {s['locator_' + c]} | {100 * s['locator_' + c] // total_loc}% |")
        lines += ["", "## Action modes seen", ""]
        lines += [f"- {k.replace('action_', '')}: {v}" for k, v in sorted(s.items()) if k.startswith("action_")]
        for key, title in (("unsupported_modules", "Unsupported modules (non-web technology)"),
                           ("skipped_tests", "Tests marked skip"),
                           ("manual_tests", "Manual Tosca test cases (skipped, steps kept as comments)"),
                           ("missing_data", "Template test cases with missing data sheets"),
                           ("weak_locators", "Weak locators to harden")):
            if self.report[key]:
                lines += ["", f"## {title}", ""] + [f"- {x}" for x in self.report[key][:200]]
                if len(self.report[key]) > 200:
                    lines.append(f"- … and {len(self.report[key]) - 200} more")
        lines += ["", "## Per test case", "", "| Tosca test case | File | TODOs |", "|---|---|---|"]
        for tid, t in self.manifest["testcases"].items():
            lines.append(f"| {t['name']} | `{t['file']}` | {t['todos']} |")
        self.write("MIGRATION_REPORT.md", "\n".join(lines) + "\n")
        self.write("migration_manifest.json", json.dumps(self.manifest, indent=2) + "\n")

    def run(self):
        self.gen_pages()
        self.gen_blocks()
        self.gen_tests()
        self.gen_data()
        self.gen_static()
        self.gen_report()
        return self.stats


REQUIRED_TEMPLATE_FILES = ("pytest.ini", "conftest.py", "requirements.txt",
                           "config/settings.py", "utils/tosca_runtime.py")


def find_template(explicit: str | None) -> Path:
    """Locate assets/project_template; fail early and clearly if it is missing."""
    here = Path(__file__).resolve().parent
    candidates = ([Path(explicit)] if explicit else []) + [
        here.parent / "assets" / "project_template",   # skill layout: scripts/ next to assets/
        here / "assets" / "project_template",
        here / "project_template",
    ]
    for c in candidates:
        if all((c / f).is_file() for f in REQUIRED_TEMPLATE_FILES):
            return c
    looked = "\n  ".join(str(c) for c in candidates)
    sys.exit("ERROR: project template not found. The generator needs the skill's "
             "assets/project_template folder (pytest.ini, conftest.py, config/, utils/ ...).\n"
             f"Looked in:\n  {looked}\n"
             "Fix: extract the complete skill so 'assets' sits next to 'scripts', "
             "or pass --template <path to project_template>.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ir", required=True, help="Path to Tosca IR JSON")
    ap.add_argument("--out", required=True, help="Output project directory")
    ap.add_argument("--force", action="store_true", help="Overwrite an existing output directory")
    ap.add_argument("--template", help="Path to assets/project_template (auto-detected by default)")
    a = ap.parse_args()
    template_dir = find_template(a.template)  # check before writing anything
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        if not a.force:
            sys.exit(f"Output dir {out} is not empty; use --force to overwrite.")
        shutil.rmtree(out)
    ir = json.loads(Path(a.ir).read_text(encoding="utf-8"))
    stats = Generator(ir, out, template_dir).run()
    print(json.dumps({k: v for k, v in sorted(stats.items())}, indent=2))
    print(f"\nProject written to {out.resolve()}  (see MIGRATION_REPORT.md)")


if __name__ == "__main__":
    main()
