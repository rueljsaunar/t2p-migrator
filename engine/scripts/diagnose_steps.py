#!/usr/bin/env python3
"""
diagnose_steps.py - Show the STRUCTURE of steps in selected test cases, to debug
export problems. Values are masked (length + dynamic-expression kinds only).

Usage:
    python diagnose_steps.py tosca_ir.json "Create Automobile Quote" ["Other test case" ...]
    python diagnose_steps.py tosca_ir.json --unresolved      # all steps with a missing module
"""
import json
import re
import sys
from pathlib import Path


def mask(v):
    if v in (None, ""):
        return "<empty>"
    kinds = sorted(set(re.findall(r"\{([A-Z]+)", str(v))))
    return f"<len {len(str(v))}{' expr:' + ','.join(kinds) if kinds else ''}>"


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    ir = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    mods = {m["id"]: m for m in ir.get("modules", [])}
    only_unresolved = sys.argv[2] == "--unresolved"
    names = set(sys.argv[2:])

    def has_unresolved(steps):
        return any((s.get("type", "module") == "module" and s.get("moduleId") not in mods)
                   or has_unresolved(s.get("steps")) or has_unresolved(s.get("then")) or has_unresolved(s.get("else"))
                   for s in steps or [])

    def show(steps, depth):
        for s in steps or []:
            t = s.get("type", "module")
            mid = s.get("moduleId")
            if only_unresolved and t == "module" and mid in mods:
                continue
            if only_unresolved and t != "module" and not has_unresolved(s.get("steps") or s.get("then")):
                continue
            mname = mods[mid]["name"] if mid in mods else "MISSING"
            print(f"{'  ' * depth}- [{t}] '{s.get('name')}' module={mname} toscaType={s.get('toscaType')}")
            for v in s.get("values", []):
                print(f"{'  ' * depth}    value: attr='{v.get('attributeName')}' attrId={'yes' if v.get('attributeId') else 'NO'}"
                      f" mode={v.get('actionMode')} value={mask(v.get('value'))}")
            for sub in ("steps", "then", "else"):
                show(s.get(sub), depth + 1)

    for tc in ir.get("testcases", []):
        if (only_unresolved and has_unresolved(tc.get("steps"))) or tc.get("name") in names:
            print(f"\n=== {tc.get('name')}  (id {tc.get('id')}, path {tc.get('path')}, template={tc.get('isTemplate')})")
            show(tc.get("steps"), 1)


if __name__ == "__main__":
    main()
