# ToscaIRExporter

Read-only exporter from a Tosca workspace to the IR JSON used by the skill.

1. Copy this folder to a Windows machine that has Tosca Commander installed
   (and a license that allows TCAPI use).
2. Close Tosca Commander on that workspace, or point at a copy of it.
3. `dotnet build -c Release` (set `-p:ToscaDir=...` if the DLLs are not found;
   `TCAPI.dll` / `TCAPIObjects.dll` live in the ToscaCommander install folder).
4. Run:
   ```
   bin\Release\net48\ToscaIRExporter.exe --workspace C:\path\to\Project.tws ^
       --user Admin --password "" --root "/Project/TestCases/Regression" --out tosca_ir.json
   ```
   The exporter loads Tosca's assemblies from the install folder at runtime. If it is
   not in a default location, add `--tosca-dir "<folder containing TCAPI.dll>"`
   or set `COMMANDER_HOME`.
   Add `--all-modules` to export every module in the project, including ones no step
   links to (needed when `repair_ir.py` reports "no module has all N attribute names").
5. If some fields come out empty, inspect what your Tosca version exposes:
   `ToscaIRExporter.exe --workspace ... --dump-members XTestStepValue`
   and add the member name to the candidate list in the matching `Get(...)` call.

Multi-user (repository) workspaces: the exporter only reads, so no checkout is
needed, but run "Update all" in Commander first so the local cache is current.
