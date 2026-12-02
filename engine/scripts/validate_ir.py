#!/usr/bin/env python3
"""
validate_ir.py - Structural and referential checks on a Tosca IR JSON file
before generation. Prints counts and problems only (never data values).

Usage:
    python validate_ir.py tosca_ir.json
Exit code 0 = OK (warnings allowed), 1 = errors found.
"""
import json
import sys
from collections import Counter
from pathlib import Path

VALID_MODES = {"input", "verify", "buffer", "waiton", "select", "do", "constraint", "exclude", "insert", "delete"}
VALID_STEP_TYPES = {"module", "block", "folder", "if", "loop", "while", "manual"}


def walk_attrs(attrs, out):
    for a in attrs or []:
        out.append(a)
        walk_attrs(a.get("children"), out)


def main(path):
    ir = json.loads(Path(path).read_text(encoding="utf-8"))
    errors, warnings = [], []
    stats = Counter()

    mod_ids, attr_ids, attr_owner = set(), set(), {}
    techs = Counter()
    for m in ir.get("modules", []):
        if "id" not in m:
            errors.append(f"module without id: {m.get('name')}")
            continue
        if m["id"] in mod_ids:
            errors.append(f"duplicate module id {m['id']}")
        mod_ids.add(m["id"])
        techs[str(m.get("technology") or "Html")] += 1
        attrs = []
        walk_attrs(m.get("attributes"), attrs)
        for a in attrs:
            if "id" not in a:
                errors.append(f"attribute without id in module {m.get('name')}")
                continue
            attr_ids.add(a["id"])
            attr_owner[a["id"]] = m["id"]
            if not a.get("properties"):
                warnings.append(f"attribute '{a.get('name')}' in '{m.get('name')}' has no technical properties")
        stats["attributes"] += len(attrs)
    stats["modules"] = len(mod_ids)

    block_ids = {b.get("id") for b in ir.get("blocks", [])}
    sheet_names = {s.get("name") for s in ir.get("dataSheets", [])}
    modes = Counter()

    def check_steps(steps, where):
        for s in steps or []:
            t = s.get("type", "module")
            stats[f"step_{t}"] += 1
            if t not in VALID_STEP_TYPES:
                warnings.append(f"{where}: unknown step type '{t}'")
            if t == "module":
                if s.get("moduleId") not in mod_ids:
                    hint = " (try repair_ir.py: infers it from the attributes)" if s.get("moduleId") is None else ""
                    errors.append(f"{where}: step '{s.get('name')}' -> unknown moduleId {s.get('moduleId')}{hint}")
                for v in s.get("values", []):
                    mode = str(v.get("actionMode") or "Input").lower()
                    modes[mode] += 1
                    if mode not in VALID_MODES:
                        hint = " (abbreviation; run repair_ir.py)" if len(mode) == 1 else ""
                        warnings.append(f"{where}: unusual actionMode '{v.get('actionMode')}'{hint}")
                    aid = v.get("attributeId")
                    if aid and aid not in attr_ids:
                        errors.append(f"{where}: value -> unknown attributeId {aid}")
                    elif aid and attr_owner.get(aid) != s.get("moduleId"):
                        warnings.append(f"{where}: attribute {aid} belongs to another module")
            elif t == "block" and s.get("blockId") not in block_ids:
                errors.append(f"{where}: reference to unknown block {s.get('blockId')}")
            for sub in ("steps", "then", "else"):
                check_steps(s.get(sub), where)

    for b in ir.get("blocks", []):
        check_steps(b.get("steps"), f"block '{b.get('name')}'")
    tc_ids = set()
    for tc in ir.get("testcases", []):
        tc_ids.add(tc.get("id"))
        where = f"testcase '{tc.get('name')}'"
        for k in ("setup", "steps", "teardown"):
            check_steps(tc.get(k), where)
        if tc.get("isTemplate") and tc.get("dataSheet") not in sheet_names:
            errors.append(f"{where}: template references missing dataSheet '{tc.get('dataSheet')}' "
                          "(if its TCD instances are in the export, use repair_ir.py --drop-templates)")
        if not tc.get("steps"):
            warnings.append(f"{where}: no steps")
    stats["testcases"] = len(tc_ids)
    stats["manual_testcases"] = sum(1 for t in ir.get("testcases", [])
                                    if t.get("steps") and all(st.get("type") == "manual" for st in t["steps"]))
    stats["templates"] = sum(1 for t in ir.get("testcases", []) if t.get("isTemplate"))
    stats["blocks"] = len(block_ids)
    stats["dataSheets"] = len(sheet_names)
    stats["dataRows"] = sum(len(s.get("rows") or []) for s in ir.get("dataSheets", []))
    for el in ir.get("executionLists", []):
        for tid in el.get("testcaseIds", []):
            if tid not in tc_ids:
                warnings.append(f"execution list '{el.get('name')}' -> unknown testcase {tid}")

    print("== Counts ==")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")
    print("== Module technologies ==")
    for k, v in techs.most_common():
        print(f"  {k}: {v}")
    print("== Action modes ==")
    for k, v in modes.most_common():
        print(f"  {k}: {v}")
    print(f"== Warnings ({len(warnings)}) ==")
    for w in warnings[:50]:
        print("  - " + w)
    if len(warnings) > 50:
        print(f"  ... {len(warnings) - 50} more")
    print(f"== Errors ({len(errors)}) ==")
    for e in errors[:100]:
        print("  - " + e)
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
