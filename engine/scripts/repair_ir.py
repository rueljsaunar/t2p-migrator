#!/usr/bin/env python3
"""
repair_ir.py - Fix common, mechanical defects in an exported IR before validation:

  1. Abbreviated ActionModes (e.g. 'I') -> full names ('Input').
  2. Steps with a missing moduleId: inferred from the module that owns the step's
     attributes (only when all attributes agree on one module).
  2b. --manual-testcase NAME: steps without a module in that test case are Tosca manual
      steps (ManualXTestStep) and are marked type 'manual' (exporters before v1.1).
  3. Template test cases whose TCD instances were exported as ordinary test cases:
     --drop-templates removes templates that have no usable data sheet (the
     instances carry concrete values). Templates with a valid sheet are kept.
     --link-sheet "Template Name=Sheet Name" links a template to a data sheet instead.

Prints only counts and names of test cases/steps, never data values.

Usage:
    python repair_ir.py tosca_ir.json --out tosca_ir.repaired.json [--drop-templates]
                        [--link-sheet "Create Automobile Quote=Automobile"] ...
"""
import argparse
import json
from collections import Counter
from pathlib import Path

ACTION_MODE_ABBREV = {
    "i": "Input", "v": "Verify", "b": "Buffer", "w": "WaitOn",
    "s": "Select", "d": "Do", "c": "Constraint", "x": "Exclude",
}
CANONICAL = {m.lower(): m for m in
             ("Input", "Verify", "Buffer", "WaitOn", "Select", "Do", "Constraint", "Exclude", "Insert", "Delete")}


def walk_attrs(attrs, owner, mid):
    for a in attrs or []:
        owner[a.get("id")] = mid
        walk_attrs(a.get("children"), owner, mid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--drop-templates", action="store_true")
    ap.add_argument("--manual-testcase", action="append", default=[], metavar="NAME",
                    help="mark this test case's module-less steps as manual steps (repeatable)")
    ap.add_argument("--exclude-testcase", action="append", default=[], metavar="NAME",
                    help="remove the test case with this exact name (repeatable)")
    ap.add_argument("--exclude-path", action="append", default=[], metavar="TEXT",
                    help="remove test cases whose folder path contains TEXT, case-insensitive (repeatable), "
                         "e.g. 'Standard module examples'")
    ap.add_argument("--prune-modules", action="store_true",
                    help="drop modules and blocks no remaining step references")
    ap.add_argument("--list-paths", action="store_true",
                    help="print each folder path with its test case count and module technologies, then exit")
    ap.add_argument("--link-sheet", action="append", default=[], metavar="TEMPLATE=SHEET")
    a = ap.parse_args()
    ir = json.loads(Path(a.ir).read_text(encoding="utf-8"))
    stats = Counter()

    if a.list_paths:
        mods = {m.get("id"): str(m.get("technology") or "?") for m in ir.get("modules", [])}
        rows = {}
        def techs(steps, acc):
            for st in steps or []:
                if st.get("moduleId") in mods:
                    acc.add(mods[st["moduleId"]])
                for sub in ("steps", "then", "else"):
                    techs(st.get(sub), acc)
            return acc
        for tc in ir.get("testcases", []):
            r = rows.setdefault(tc.get("path") or "/", [0, set()])
            r[0] += 1
            for k in ("setup", "steps", "teardown"):
                techs(tc.get(k), r[1])
        print(f"{'Test cases':>10}  Folder path  [module technologies]")
        for path, (n, t) in sorted(rows.items()):
            print(f"{n:>10}  {path}  [{', '.join(sorted(t)) or '-'}]")
        return

    # Exclusions first, so nothing below repairs or reports removed test cases.
    names = set(a.exclude_testcase)
    paths = [p.lower() for p in a.exclude_path]
    before = ir.get("testcases", [])
    ir["testcases"] = [tc for tc in before
                       if tc.get("name") not in names
                       and not any(p in str(tc.get("path") or "").lower() for p in paths)]
    for tc in before:
        if tc not in ir["testcases"]:
            print(f"excluded: {tc.get('name')}  ({tc.get('path') or '/'})")
            stats["testcases_excluded"] += 1
    missing = names - {tc.get("name") for tc in before}
    for n in sorted(missing):
        print(f"warning: --exclude-testcase '{n}' matched no test case")
    unresolved = []

    owner = {}
    for m in ir.get("modules", []):
        walk_attrs(m.get("attributes"), owner, m.get("id"))
    module_ids = {m.get("id") for m in ir.get("modules", [])}

    # name index for steps exported without any attribute links: module -> {attr name -> attr id}
    def names_of(attrs, out, prefix=""):
        for at in attrs or []:
            nm = str(at.get("name") or "").strip().lower()
            out.setdefault(nm, at.get("id"))
            names_of(at.get("children"), out)
        return out
    module_attr_names = {m.get("id"): names_of(m.get("attributes"), {}) for m in ir.get("modules", [])}
    module_names = {m.get("id"): str(m.get("name") or "").lower() for m in ir.get("modules", [])}

    def attr_fingerprint(attrs, out):
        for at in attrs or []:
            props = tuple(sorted((str(k).lower(), str(v)) for k, v in (at.get("properties") or {}).items()))
            out[str(at.get("name") or "").strip().lower()] = (str(at.get("controlType") or "").lower(), props)
            attr_fingerprint(at.get("children"), out)
        return out
    fingerprints = {m.get("id"): attr_fingerprint(m.get("attributes"), {}) for m in ir.get("modules", [])}

    # Evidence from steps that DID resolve: step name -> modules used, and overall module usage.
    usage_by_step, usage_total = {}, Counter()
    def collect(steps):
        for st in steps or []:
            if st.get("type", "module") == "module" and st.get("moduleId") in module_ids:
                key = str(st.get("name") or "").strip().lower()
                usage_by_step.setdefault(key, Counter())[st["moduleId"]] += 1
                usage_total[st["moduleId"]] += 1
            for sub in ("steps", "then", "else"):
                collect(st.get(sub))
    for tc in ir.get("testcases", []):
        for k in ("setup", "steps", "teardown"):
            collect(tc.get(k))
    for b in ir.get("blocks", []):
        collect(b.get("steps"))

    last_ambiguity = {}

    def infer_by_names(step):
        """Pick the module containing ALL attribute names used by the step.
        Ties are broken by (1) the step name containing exactly one candidate's module name,
        (2) which candidate other test cases use for a step with the same name,
        (3) candidates being identical for the attributes used (then any is equivalent)."""
        wanted = {str(v.get("attributeName") or "").strip().lower() for v in step.get("values", [])}
        wanted.discard("")
        if not wanted:
            last_ambiguity["reason"] = "no attribute names on values"
            return None
        cands = [mid for mid, names in module_attr_names.items() if wanted <= set(names)]
        if not cands:
            best = max(module_attr_names, key=lambda m: len(wanted & set(module_attr_names[m])), default=None)
            missing = sorted(wanted - set(module_attr_names.get(best, {}))) if best else sorted(wanted)
            last_ambiguity["reason"] = (f"no module has all {len(wanted)} attribute names; closest "
                                        f"'{module_names.get(best)}' lacks {missing[:5]}")
            return None
        if len(cands) > 1:
            sname = str(step.get("name") or "").lower()
            named = [mid for mid in cands if module_names[mid] and module_names[mid] in sname]
            if named:
                cands = named
        if len(cands) > 1:
            votes = usage_by_step.get(str(step.get("name") or "").strip().lower(), Counter())
            ranked = [mid for mid, _ in votes.most_common() if mid in cands]
            if ranked:
                stats["tie_broken_by_sibling_steps"] += 1
                return ranked[0]
        if len(cands) > 1:
            fps = {tuple(sorted((n, fingerprints[mid].get(n)) for n in wanted)) for mid in cands}
            if len(fps) == 1:
                stats["tie_broken_identical_modules"] += 1
                return max(cands, key=lambda m: (usage_total[m], m))
            last_ambiguity["reason"] = ("ambiguous between differing modules: " +
                                        ", ".join(f"'{module_names[m]}' ({m})" for m in cands[:6]))
            return None
        return cands[0]

    def fix_steps(steps, where):
        for s in steps or []:
            for v in s.get("values", []) or []:
                mode = str(v.get("actionMode") or "").strip()
                low = mode.lower()
                if low in CANONICAL and mode != CANONICAL[low]:
                    v["actionMode"] = CANONICAL[low]
                    stats["actionMode_case_fixed"] += 1
                elif low in ACTION_MODE_ABBREV:
                    v["actionMode"] = ACTION_MODE_ABBREV[low]
                    stats[f"actionMode_{mode}->{v['actionMode']}"] += 1
            if s.get("type", "module") == "module" and s.get("moduleId") not in module_ids:
                owners = {owner.get(v.get("attributeId")) for v in s.get("values", []) if v.get("attributeId")}
                owners.discard(None)
                if len(owners) == 1:
                    s["moduleId"] = owners.pop()
                    stats["moduleId_inferred"] += 1
                elif not owners and (mid := infer_by_names(s)):
                    s["moduleId"] = mid
                    names = module_attr_names[mid]
                    for v in s.get("values", []):
                        if not v.get("attributeId"):
                            v["attributeId"] = names.get(str(v.get("attributeName") or "").strip().lower())
                            stats["attributeId_inferred_by_name"] += 1
                    stats["moduleId_inferred_by_attribute_names"] += 1
                else:
                    n_vals = len(s.get("values", []))
                    n_named = sum(1 for v in s.get("values", []) if v.get("attributeName"))
                    reason = last_ambiguity.pop("reason", "") if not owners else f"attributes span {len(owners)} modules"
                    unresolved.append(f"{where} / step '{s.get('name')}' (values: {n_vals}, "
                                      f"with attribute name: {n_named}) -> {reason}")
            for sub in ("steps", "then", "else"):
                fix_steps(s.get(sub), where)

    links = dict(x.split("=", 1) for x in a.link_sheet)
    sheets = {s.get("name") for s in ir.get("dataSheets", [])}
    kept = []
    for tc in ir.get("testcases", []):
        if tc.get("isTemplate"):
            if tc.get("name") in links:
                tc["dataSheet"] = links[tc["name"]]
                stats["templates_linked"] += 1
            elif tc.get("dataSheet") in sheets:
                pass  # healthy template: keep and parametrize
            elif a.drop_templates:
                stats["templates_dropped"] += 1
                print(f"dropped template: {tc.get('name')}")
                continue
            elif not tc.get("dataSheet"):
                # Without a data sheet a template cannot be parametrized; migrate it as a plain test.
                tc["isTemplate"] = False
                stats["templates_demoted_to_plain"] += 1
        kept.append(tc)
    ir["testcases"] = kept
    manual_names = set(a.manual_testcase)
    for tc in kept:
        if tc.get("name") in manual_names:
            for st in tc.get("steps") or []:
                if st.get("type", "module") == "module" and st.get("moduleId") not in module_ids:
                    st["type"] = "manual"
                    st.pop("moduleId", None)
                    stats["steps_marked_manual"] += 1
    # Repair after dropping, so removed templates are neither fixed nor reported.
    for b in ir.get("blocks", []):
        fix_steps(b.get("steps"), f"block '{b.get('name')}'")
    for tc in ir.get("testcases", []):
        for k in ("setup", "steps", "teardown"):
            fix_steps(tc.get(k), f"testcase '{tc.get('name')}'")
    if a.drop_templates:  # execution lists may reference dropped templates
        ids = {t.get("id") for t in kept}
        for el in ir.get("executionLists", []):
            el["testcaseIds"] = [t for t in el.get("testcaseIds", []) if t in ids]

    kept_ids = {t.get("id") for t in ir["testcases"]}
    for el in ir.get("executionLists", []):
        el["testcaseIds"] = [t for t in el.get("testcaseIds", []) if t in kept_ids]

    if a.prune_modules:
        used_mods, used_blocks = set(), set()
        def mark(steps):
            for st in steps or []:
                if st.get("moduleId"):
                    used_mods.add(st["moduleId"])
                if st.get("blockId") and st["blockId"] not in used_blocks:
                    used_blocks.add(st["blockId"])
                    blk = next((b for b in ir.get("blocks", []) if b.get("id") == st["blockId"]), None)
                    if blk:
                        mark(blk.get("steps"))
                for sub in ("steps", "then", "else"):
                    mark(st.get(sub))
        for tc in ir["testcases"]:
            for k in ("setup", "steps", "teardown"):
                mark(tc.get(k))
        n_mod, n_blk = len(ir.get("modules", [])), len(ir.get("blocks", []))
        ir["modules"] = [m for m in ir.get("modules", []) if m.get("id") in used_mods]
        ir["blocks"] = [b for b in ir.get("blocks", []) if b.get("id") in used_blocks]
        stats["modules_pruned"] = n_mod - len(ir["modules"])
        stats["blocks_pruned"] = n_blk - len(ir["blocks"])

    Path(a.out).write_text(json.dumps(ir, indent=2, ensure_ascii=False), encoding="utf-8")
    print("== Repairs ==")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")
    if unresolved:
        print(f"== Unresolved module references ({len(unresolved)}) ==")
        for u in unresolved[:50]:
            print("  - " + u)
    print(f"Repaired IR -> {a.out}. Next: validate_ir.py on it.")


if __name__ == "__main__":
    main()
