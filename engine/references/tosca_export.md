# Getting data out of Tosca

Pick the first option the user can actually run. Ask them which is available.

## Option A (preferred): TCAPI exporter → IR directly

`assets/ToscaIRExporter/` is a small read-only C# console app using Tosca's
Commander API (TCAPI). It must run on Windows with Tosca Commander installed and
licensed. Claude Code usually cannot run it in the user's environment, so hand the
user the folder and the commands in its README, and ask them to return
`tosca_ir.json`. Output already matches `ir_schema.md`; continue with validation.

If the user's Tosca version names a member differently, fields come out null.
Have them run `--dump-members <TypeName>` (e.g. `XTestStepValue`, `XModuleAttribute`)
and add the member name to the candidate list in the relevant `Get(...)` call.

Useful TQL for scoping (the exporter accepts `--root` as a node path):
- `=>SUBPARTS:TestCase` all test cases under a node
- `=>SUBPARTS:XModule` all modules
- `=>SUBPARTS:TestCase[Name=~"Login"]` filter by name
- `=>SUBPARTS:ExecutionList` execution lists

## Option B: Tosca subset export (.tsu) or other file exports

A `.tsu` subset is a compressed container of Tosca objects. Its internal layout is
not publicly documented and varies by version, so do NOT guess. Profile it first:

```bash
python scripts/inspect_export.py export.tsu --unpack-to ./tosca_unpacked
```

The inspector prints only structure (tags, type names, attribute keys, nesting
paths, masked samples), never raw values. If it reports a binary payload, the
format is not readable outside Tosca: switch to Option A.

If it is XML, write `scripts_local/adapter_<name>.py` that maps the export to the
IR. Typical Tosca object type names to look for in the profile:

| Tosca type | IR target |
|---|---|
| `XModule` / `Module` | `modules[]` |
| `XModuleAttribute` | `attributes[]` / `children[]` |
| `XParam` (ParamType technical/configuration) | `properties` (+ `controlType` from `ControlType` param, `technology` from `Engine`) |
| `TestCase` | `testcases[]` |
| `XTestStep` | step `type: module` |
| `XTestStepValue` | `values[]` (`ActionMode`, `Value`, `ActionProperty`, operator) |
| `TestStepFolder` | step `type: folder` |
| `TestStepFolderReference` | step `type: block` (+ business parameter values) |
| `ReuseableTestStepBlock` | `blocks[]` |
| `BusinessParameter` | `blocks[].parameters` / step `params` |
| `IfStatement` / `WhileStatement` / `DoStatement` | step `type: if` / `loop` / `while` |
| `TestSheet`, `TDInstance`, `TDAttribute` | `dataSheets[]` (prefer Option C) |
| `ExecutionList`, `ExecutionEntry` | `executionLists[]` |
| `TCParameter` | `config` |

References between objects are usually by GUID (`UniqueId`); build id→object maps
first, then resolve. Write the adapter to be deterministic and re-runnable, then
validate with `validate_ir.py`. Never print data values while developing it.

## Option C: Test Case Design sheets

TCD data is easiest to bring over as Excel: in Tosca, right-click the TestSheet →
export to Excel (or copy the instance grid). Then:

```bash
python scripts/merge_datasheets.py tosca_ir.json exports/*.xlsx --out tosca_ir.json
```
The sheet name must equal the template's `dataSheet` value (`--sheet-name` overrides).

## Option D: last resort (no export possible)

Ask the user for screenshots or the Tosca "print" report of a few test cases and
their modules, and hand-author IR entries for a pilot. Only for small pilots.
