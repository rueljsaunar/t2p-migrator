// ToscaIRExporter - exports a Tosca workspace (or a subtree) to the IR JSON
// consumed by scripts/generate_framework.py.
//
// Build:  dotnet build -c Release   (on a Windows machine with Tosca Commander installed)
// Run:    ToscaIRExporter.exe --workspace "C:\Tosca_Projects\Shop\Shop.tws" --user Admin --password ""
//                            --root "/Project/TestCases/Regression" --out tosca_ir.json
//
// DESIGN NOTE: TCAPI member names differ slightly between Tosca versions. To stay
// portable this exporter only hard-codes TCAPI.CreateInstance / OpenWorkspace /
// GetProject / Search(TQL) / CloseWorkspace and reads everything else through
// reflection with candidate names (see Get/Children helpers). If a field comes out
// empty, run with --dump-members <TypeName> to list the members your version has and
// add the right name to the candidate arrays. Run read-only: the exporter never
// modifies the workspace, and it never checks objects out.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using Newtonsoft.Json;
using Tricentis.TCAPI;
using Tricentis.TCAPIObjects.Objects;

internal static class Program
{
    static readonly Dictionary<string, object> Modules = new Dictionary<string, object>();
    static readonly Dictionary<string, object> Blocks = new Dictionary<string, object>();
    static readonly List<object> TestCases = new List<object>();
    static readonly List<object> ExecutionLists = new List<object>();

    // Main must not touch any TCAPI type: the runtime loads TCAPI assemblies as soon as
    // a method referencing them is JIT-compiled, i.e. before our resolver could run.
    [STAThread]
    static int Main(string[] args)
    {
        var toscaDir = FindToscaDir(ParseArgs(args));
        if (toscaDir == null)
        {
            Console.Error.WriteLine("Tosca Commander folder not found. Pass --tosca-dir \"<path to folder containing TCAPI.dll>\" " +
                                    "or set COMMANDER_HOME.");
            return 3;
        }
        Console.WriteLine($"Using Tosca assemblies from: {toscaDir}");
        // Native dependencies of Tosca assemblies are found via PATH.
        Environment.SetEnvironmentVariable("PATH", toscaDir + ";" + Environment.GetEnvironmentVariable("PATH"));
        AppDomain.CurrentDomain.AssemblyResolve += (sender, e) =>
        {
            var name = new AssemblyName(e.Name).Name;
            foreach (var ext in new[] { ".dll", ".exe" })
            {
                var candidate = Path.Combine(toscaDir, name + ext);
                if (File.Exists(candidate)) return Assembly.LoadFrom(candidate);
            }
            return null;
        };
        try { return Run(args); }
        catch (BadImageFormatException ex)
        {
            Console.Error.WriteLine("Bitness mismatch between this exporter and Tosca. Rebuild with " +
                                    "-p:PlatformTarget=x64 (or x86). Details: " + ex.Message);
            return 4;
        }
    }

    static string FindToscaDir(Dictionary<string, string> a)
    {
        var candidates = new List<string>();
        if (a.ContainsKey("tosca-dir")) candidates.Add(a["tosca-dir"]);
        var home = Environment.GetEnvironmentVariable("COMMANDER_HOME");
        if (!string.IsNullOrEmpty(home)) candidates.Add(home);
        candidates.Add(@"C:\Program Files (x86)\TRICENTIS\Tosca Testsuite\ToscaCommander");
        candidates.Add(@"C:\Program Files\TRICENTIS\Tosca Testsuite\ToscaCommander");
        return candidates.FirstOrDefault(d => File.Exists(Path.Combine(d, "TCAPI.dll")));
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int Run(string[] args)
    {
        var a = ParseArgs(args);
        if (!a.ContainsKey("workspace")) { Console.Error.WriteLine("--workspace is required"); return 2; }
        var api = TCAPI.CreateInstance();
        var ws = api.OpenWorkspace(a["workspace"], a.GetValueOrDefault("user", "Admin"), a.GetValueOrDefault("password", ""));
        try
        {
            var project = ws.GetProject();
            if (a.ContainsKey("dump-members")) { DumpMembers(project, a["dump-members"]); return 0; }

            // Scope: everything under --root (a Tosca node path) or the whole project.
            TCObject root = project;
            if (a.ContainsKey("root"))
                root = project.Search($"=>SUBPARTS[NodePath==\"{a["root"]}\"]").FirstOrDefault() ?? project;

            foreach (TCObject tc in root.Search("=>SUBPARTS:TestCase"))
                TestCases.Add(ExportTestCase(tc));

            // --all-modules: export every module in the project, not only those that steps link to.
            // Needed when some steps' module links cannot be read; repair_ir.py then matches
            // those steps to modules by attribute names.
            if (a.ContainsKey("all-modules"))
            {
                int before = Modules.Count;
                foreach (var tql in new[] { "=>SUBPARTS:XModule", "=>SUBPARTS:Module" })
                {
                    try { foreach (TCObject m in project.Search(tql)) EnsureModule(m); }
                    catch (Exception ex) { Console.Error.WriteLine($"TQL '{tql}' failed: {ex.Message}"); }
                }
                Console.WriteLine($"--all-modules: added {Modules.Count - before} modules not linked from any step.");
            }
            foreach (TCObject el in root.Search("=>SUBPARTS:ExecutionList"))
                ExecutionLists.Add(ExportExecutionList(el));

            var ir = new Dictionary<string, object>
            {
                ["irVersion"] = "1.0",
                ["project"] = Str(Get(project, "Name", "DisplayedName")),
                ["exportedFrom"] = Str(Get(root, "NodePath")),
                ["config"] = ExportConfig(root),
                ["modules"] = Modules.Values.ToList(),
                ["blocks"] = Blocks.Values.ToList(),
                ["testcases"] = TestCases,
                ["dataSheets"] = new List<object>(), // see SKILL.md: export TCD sheets to Excel, then merge_datasheets.py
                ["executionLists"] = ExecutionLists,
            };
            File.WriteAllText(a.GetValueOrDefault("out", "tosca_ir.json"), JsonConvert.SerializeObject(ir, Formatting.Indented));
            Console.WriteLine($"Exported {TestCases.Count} test cases, {Modules.Count} modules, {Blocks.Count} blocks.");
            return 0;
        }
        finally { api.CloseWorkspace(); }
    }

    // ------------------------------------------------------------------ test cases
    static object ExportTestCase(TCObject tc) => new Dictionary<string, object>
    {
        ["id"] = Id(tc),
        ["name"] = Str(Get(tc, "Name")),
        ["path"] = FolderPath(tc),
        ["description"] = Str(Get(tc, "Description")),
        ["isTemplate"] = Bool(Get(tc, "IsTemplate", "Template")),
        ["dataSheet"] = Str(Get(Get(tc, "TestSheet", "TemplateTestSheet"), "Name")),
        ["tags"] = SplitTags(Str(Get(tc, "Keywords", "Tags"))),
        ["steps"] = ExportItems(Children(tc, "Items", "TestCaseItems", "SubItems")),
    };

    static List<object> ExportItems(IEnumerable<object> items)
    {
        var list = new List<object>();
        foreach (var it in items)
        {
            var type = it.GetType().Name;
            var disabled = Bool(Get(it, "Disabled")) || !(Bool(Get(it, "Enabled"), true));
            if (type.Contains("TestStepFolderReference") || type.Contains("ReuseableTestStepBlockReference"))
            {
                var block = Get(it, "ReusedItem", "ReferencedItem", "ReusedBlock");
                if (block != null) EnsureBlock(block);
                list.Add(new Dictionary<string, object>
                {
                    ["type"] = "block", ["name"] = Str(Get(it, "Name")), ["disabled"] = disabled,
                    ["blockId"] = block != null ? Id(block) : null,
                    ["params"] = Children(it, "BusinessParameters", "Parameters", "ParameterLayer")
                        .ToDictionary(p => Str(Get(p, "Name")), p => (object)Str(Get(p, "Value"))),
                });
            }
            else if (type.Contains("Manual") && type.Contains("TestStep") && !type.Contains("Value"))
            {
                // Manual test steps (e.g. ManualXTestStep) are instructions for a human tester:
                // no module, and their values are free text (attribute name + expected input/result).
                list.Add(new Dictionary<string, object>
                {
                    ["type"] = "manual", ["name"] = Str(Get(it, "Name")), ["disabled"] = disabled,
                    ["toscaType"] = type,
                    ["values"] = ExportValues(Children(it, "TestStepValues", "Items", "SubValues")),
                });
            }
            else if (type.Contains("XTestStep") && !type.Contains("Value"))
            {
                var module = Get(it, "Module", "XModule", "TestStepModule", "ModuleReference", "ReferencedModule");
                if (module != null) EnsureModule(module);
                else ReportUnlinkedStep(it);
                list.Add(new Dictionary<string, object>
                {
                    ["type"] = "module", ["name"] = Str(Get(it, "Name")), ["disabled"] = disabled,
                    ["moduleId"] = module != null ? Id(module) : null,
                    ["values"] = ExportValues(Children(it, "TestStepValues", "Items", "SubValues")),
                    ["toscaType"] = type,
                });
            }
            else if (type.Contains("If") || type.Contains("Loop") || type.Contains("While"))
            {
                list.Add(new Dictionary<string, object>
                {
                    ["type"] = type.Contains("If") ? "if" : "loop", ["name"] = Str(Get(it, "Name")),
                    ["condition"] = Str(Get(it, "Condition", "ConditionString")),
                    ["then"] = ExportItems(Children(Get(it, "Then", "ThenStatement"), "Items")),
                    ["else"] = ExportItems(Children(Get(it, "Else", "ElseStatement"), "Items")),
                    ["steps"] = ExportItems(Children(it, "Items", "LoopItems")),
                });
            }
            else // folders and anything container-like
            {
                list.Add(new Dictionary<string, object>
                {
                    ["type"] = "folder", ["name"] = Str(Get(it, "Name")), ["disabled"] = disabled,
                    ["steps"] = ExportItems(Children(it, "Items", "SubItems")),
                    ["toscaType"] = type,
                });
            }
        }
        return list;
    }

    static List<object> ExportValues(IEnumerable<object> values)
    {
        var list = new List<object>();
        foreach (var v in values)
        {
            var attr = Get(v, "ModuleAttribute", "XModuleAttribute", "Attribute");
            list.Add(new Dictionary<string, object>
            {
                ["attributeId"] = attr != null ? Id(attr) : null,
                ["attributeName"] = Str(Get(attr ?? v, "Name")),
                ["actionMode"] = Str(Get(v, "ActionMode")),
                ["value"] = Str(Get(v, "Value")),
                ["operator"] = Str(Get(v, "Operator", "ActionProperty_Operator")),
                ["property"] = Str(Get(v, "ActionProperty", "Property")),
                ["dataType"] = Str(Get(v, "DataType")),
            });
            // Nested values (container attributes) are flattened; they reference child attribute ids.
            list.AddRange(ExportValues(Children(v, "SubValues", "TestStepValues")));
        }
        return list;
    }

    static readonly HashSet<string> ReportedStepTypes = new HashSet<string>();

    // Prints (once per type) the members of a step whose module link could not be read, so the
    // right member name can be added to the Get(...) candidates above. Names and types only.
    static void ReportUnlinkedStep(object step)
    {
        var t = step.GetType();
        if (!ReportedStepTypes.Add(t.FullName)) return;
        Console.Error.WriteLine($"[diagnostic] Step '{Str(Get(step, "Name"))}' of type {t.FullName} has no readable module link.");
        Console.Error.WriteLine("[diagnostic] Members that might hold the module (name : type):");
        foreach (var p in t.GetProperties().OrderBy(p => p.Name))
        {
            var pt = p.PropertyType.Name;
            if (pt.Contains("Module") || p.Name.Contains("Module") || pt.Contains("TCObject") || p.Name.Contains("Reference"))
                Console.Error.WriteLine($"    {p.Name} : {pt}");
        }
    }

    // ------------------------------------------------------------------ modules & blocks
    static void EnsureModule(object m)
    {
        var id = Id(m);
        if (Modules.ContainsKey(id)) return;
        Modules[id] = new Dictionary<string, object>
        {
            ["id"] = id,
            ["name"] = Str(Get(m, "Name")),
            ["technology"] = Str(Get(m, "Engine", "BusinessType", "Technology")) ?? TechParam(m, "Engine"),
            ["properties"] = Params(m),
            ["attributes"] = Children(m, "Attributes", "XModuleAttributes", "ModuleAttributes").Select(ExportAttr).ToList(),
        };
    }

    static object ExportAttr(object a) => new Dictionary<string, object>
    {
        ["id"] = Id(a),
        ["name"] = Str(Get(a, "Name")),
        ["controlType"] = TechParam(a, "ControlType") ?? Str(Get(a, "BusinessType", "ControlType")),
        ["properties"] = Params(a),
        ["children"] = Children(a, "Attributes", "XModuleAttributes", "SubAttributes").Select(ExportAttr).ToList(),
    };

    static void EnsureBlock(object b)
    {
        var id = Id(b);
        if (Blocks.ContainsKey(id)) return;
        Blocks[id] = null; // guard against recursive references
        Blocks[id] = new Dictionary<string, object>
        {
            ["id"] = id,
            ["name"] = Str(Get(b, "Name")),
            ["parameters"] = Children(b, "BusinessParameters", "Parameters").Select(p => (object)new Dictionary<string, object>
                { ["name"] = Str(Get(p, "Name")), ["default"] = Str(Get(p, "Value", "DefaultValue")) }).ToList(),
            ["steps"] = ExportItems(Children(b, "Items", "SubItems")),
        };
    }

    static object ExportExecutionList(TCObject el) => new Dictionary<string, object>
    {
        ["name"] = Str(Get(el, "Name")),
        ["testcaseIds"] = el.Search("=>SUBPARTS:ExecutionEntry")
            .Select(e => Get(e, "TestCase", "ExecutedTestCase")).Where(t => t != null).Select(Id).Distinct().ToList(),
    };

    static Dictionary<string, object> ExportConfig(TCObject root)
    {
        var cfg = new Dictionary<string, object>();
        foreach (TCObject p in root.Search("=>SUBPARTS:TCParameter"))
        {
            var name = Str(Get(p, "Name"));
            if (name != null && !cfg.ContainsKey(name)) cfg[name] = Str(Get(p, "Value"));
        }
        return cfg;
    }

    // ------------------------------------------------------------------ technical params
    static Dictionary<string, string> Params(object o)
    {
        var d = new Dictionary<string, string>();
        foreach (var p in Children(o, "XParams", "Params", "TechnicalParameters"))
        {
            var n = Str(Get(p, "Name"));
            var v = Str(Get(p, "Value"));
            if (!string.IsNullOrEmpty(n) && !string.IsNullOrEmpty(v) && !d.ContainsKey(n)) d[n] = v;
        }
        return d;
    }

    static string TechParam(object o, string name) => Params(o).TryGetValue(name, out var v) ? v : null;

    // ------------------------------------------------------------------ reflection helpers
    static object Get(object o, params string[] names)
    {
        if (o == null) return null;
        foreach (var n in names)
        {
            var p = o.GetType().GetProperty(n, BindingFlags.Public | BindingFlags.Instance);
            if (p == null) continue;
            try { return p.GetValue(o); } catch { /* lazy-load failures: try next */ }
        }
        return null;
    }

    static IEnumerable<object> Children(object o, params string[] names)
    {
        var v = Get(o, names);
        if (v is string || !(v is IEnumerable e)) return Enumerable.Empty<object>();
        return e.Cast<object>().ToList();
    }

    static string Id(object o) => Str(Get(o, "UniqueId", "Id", "NodePath"));
    static string Str(object o) => o == null ? null : (o is string s ? s : o.ToString());
    static bool Bool(object o, bool dflt = false) => o is bool b ? b : bool.TryParse(Str(o), out var r) ? r : dflt;

    static string FolderPath(TCObject tc)
    {
        var np = Str(Get(tc, "NodePath")) ?? "";
        var parts = np.Split('/').Where(s => s.Length > 0).ToList();
        if (parts.Count > 0) parts.RemoveAt(parts.Count - 1);          // drop the test case itself
        var i = parts.FindIndex(p => p.Equals("TestCases", StringComparison.OrdinalIgnoreCase));
        return string.Join("/", i >= 0 ? parts.Skip(i + 1) : parts.Skip(1));
    }

    static List<string> SplitTags(string s) =>
        string.IsNullOrWhiteSpace(s) ? new List<string>() : s.Split(',', ';').Select(t => t.Trim()).Where(t => t.Length > 0).ToList();

    static void DumpMembers(TCObject project, string tqlType)
    {
        var o = project.Search($"=>SUBPARTS:{tqlType}").FirstOrDefault();
        if (o == null) { Console.WriteLine($"No object of type {tqlType} found."); return; }
        Console.WriteLine($"Members of {o.GetType().FullName}:");
        foreach (var p in o.GetType().GetProperties().OrderBy(p => p.Name))
            Console.WriteLine($"  {p.Name} : {p.PropertyType.Name}");
    }

    static Dictionary<string, string> ParseArgs(string[] args)
    {
        var d = new Dictionary<string, string>();
        for (int i = 0; i < args.Length; i++)
            if (args[i].StartsWith("--"))
                d[args[i].Substring(2)] = i + 1 < args.Length && !args[i + 1].StartsWith("--") ? args[++i] : "true";
        return d;
    }

    static string GetValueOrDefault(this Dictionary<string, string> d, string k, string v) => d.TryGetValue(k, out var r) ? r : v;
}
