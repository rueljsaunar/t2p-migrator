#!/usr/bin/env python3
"""
merge_datasheets.py - Add Tosca Test Case Design (TCD) sheets, exported to
Excel/CSV, into the IR's `dataSheets` so template test cases become
parametrized pytest tests.

Usage:
    python merge_datasheets.py tosca_ir.json sheets/*.xlsx sheets/*.csv --out tosca_ir.json
        [--orientation auto|rows|columns] [--sheet-name "Product Search"]

Orientation:
  rows    : header row = attribute names, each following row = one instance
  columns : first column = attribute names, each following column = one instance
            (typical of Tosca's TestSheet Excel export)
  auto    : choose 'columns' when column A contains more distinct labels than row 1
The sheet name defaults to the file stem (or the worksheet title for multi-sheet
workbooks); it must match a template test case's `dataSheet` value.
Nested TCD attributes exported as "Parent.Child" are kept as flat keys, which
is exactly what {XL[Parent.Child]} references expect.

Prints only shapes (sheet, rows, columns), never cell values.
"""
import argparse
import csv
import json
import re
from pathlib import Path


def read_grid(path: Path):
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as f:
            yield path.stem, [row for row in csv.reader(f)]
        return
    from openpyxl import load_workbook  # pip install openpyxl
    wb = load_workbook(path, read_only=True, data_only=True)
    multi = len(wb.worksheets) > 1
    for ws in wb.worksheets:
        grid = [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
        grid = [r for r in grid if any(x.strip() for x in r)]
        if grid:
            yield (ws.title if multi else path.stem), grid


def to_rows(grid, orientation):
    if orientation == "auto":
        col_a = [r[0] for r in grid[1:] if r and r[0].strip()]
        corner = (grid[0][0] if grid[0] else "").strip().lower()
        label_corner = corner in ("", "attribute", "attributes", "name", "parameter", "testsheet", "instance")
        many_labels = len(set(col_a)) > len([h for h in grid[0] if h.strip()])
        orientation = "columns" if (label_corner or many_labels) else "rows"
    if orientation == "columns":
        width = max(len(r) for r in grid)
        grid = [[(grid[r][c] if c < len(grid[r]) else "") for r in range(len(grid))] for c in range(width)]
    header = [h.strip() for h in grid[0]]
    rows = []
    for i, r in enumerate(grid[1:]):
        rec = {h: (r[j] if j < len(r) else "") for j, h in enumerate(header) if h}
        if not any(v.strip() for v in rec.values()):
            continue
        first = next(iter(rec.values()), "") or f"row{i}"
        rec.setdefault("_id", re.sub(r"\W+", "_", first).strip("_")[:40] or f"row{i}")
        rows.append(rec)
    return header, rows, orientation


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ir")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--orientation", default="auto", choices=["auto", "rows", "columns"])
    ap.add_argument("--sheet-name", help="override the sheet name (single input only)")
    a = ap.parse_args()
    ir = json.loads(Path(a.ir).read_text(encoding="utf-8"))
    sheets = {s["name"]: s for s in ir.get("dataSheets", [])}
    wanted = {tc.get("dataSheet") for tc in ir.get("testcases", []) if tc.get("isTemplate")}
    for f in a.files:
        for name, grid in read_grid(Path(f)):
            name = a.sheet_name or name
            header, rows, orient = to_rows(grid, a.orientation)
            ids = [r["_id"] for r in rows]
            for i, r in enumerate(rows):  # make ids unique for pytest
                if ids.count(r["_id"]) > 1:
                    r["_id"] = f"{r['_id']}_{i}"
            sheets[name] = {"name": name, "columns": [h for h in header if h], "rows": rows}
            flag = "" if name in wanted else "  (no template references this name yet!)"
            print(f"sheet '{name}': {len(rows)} rows x {len(header)} columns, orientation={orient}{flag}")
    ir["dataSheets"] = list(sheets.values())
    Path(a.out).write_text(json.dumps(ir, indent=2, ensure_ascii=False), encoding="utf-8")
    missing = wanted - set(sheets)
    if missing:
        print("Templates still missing data sheets:", ", ".join(sorted(str(m) for m in missing)))
    print("Run scrub_pii.py next: TCD sheets are the most likely place for real customer data.")


if __name__ == "__main__":
    main()
