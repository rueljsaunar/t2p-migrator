# Tosca IR (Intermediate Representation) v1.0

The IR is the contract between *extraction* (TCAPI exporter, or a custom adapter
written for an unusual export) and *generation* (`generate_framework.py`). Any
adapter Claude writes must emit exactly this shape. `assets/sample/sample_ir.json`
is a complete, working example; copy its patterns.

Unknown extra keys are ignored by the generator, so adapters may keep extra
Tosca metadata (e.g. `toscaType`) for traceability.

## Top level

```jsonc
{
  "irVersion": "1.0",
  "project": "WebShop Regression",           // used in the report title
  "config": { "BaseUrl": "https://..." },    // Tosca configuration params -> {CP[..]}
  "modules": [Module],
  "blocks": [Block],                          // reusable TestStep blocks / libraries
  "testcases": [TestCase],
  "dataSheets": [DataSheet],                  // TCD sheets for template test cases
  "executionLists": [ExecutionList]
}
```

## Module (→ page object)

```jsonc
{
  "id": "M-LOGIN",                  // unique, stable (Tosca UniqueId)
  "name": "Login Page",
  "technology": "Html",             // Html|Web|Browser|API|Standard are treated as web.
                                    // Anything else (SAP, Java, WPF, Mainframe, Mobile...) is
                                    // reported as unsupported and its tests are skip-marked.
  "properties": { "Title": "Sign in*", "Url": "*/login" },   // module-level technical params
  "attributes": [Attribute]
}
```
Standard Tosca modules are recognised **by name**: `OpenUrl` → `page.goto`,
`CloseBrowser` → no-op, `TBox Wait` → `wait_for_timeout` (+TODO),
`TBox Set Buffer` → `buffers[...] =`. Start Program / Window Operation /
Evaluation Tool → TODO.

## Attribute (→ locator property)

```jsonc
{
  "id": "A-USER",
  "name": "User Name",
  "controlType": "TextBox",   // Button, Link, TextBox, TextArea, CheckBox, RadioButton,
                              // ComboBox, ListBox, Table, Row, Cell, Image, Tab, Div, Span...
  "properties": {             // Tosca technical identification params, any subset:
    "Id": "username", "Name": "username", "InnerText": "...", "ClassName": "...",
    "Tag": "INPUT", "XPath": "...", "Label": "...", "Placeholder": "...",
    "Title": "...", "aria-label": "...", "data-testid": "..."
  },
  "children": [Attribute]     // nested attributes; locators are chained from the parent
}
```
Property keys are matched case-insensitively.

## Step (inside testcases.steps / setup / teardown and blocks.steps)

```jsonc
// module step
{ "type": "module", "moduleId": "M-LOGIN", "name": "Login Page", "disabled": false,
  "values": [StepValue] }
// reusable block reference
{ "type": "block", "blockId": "B-LOGIN", "name": "Login As",
  "params": { "User": "standard_user", "Password": "{CP[AdminPassword]}" } }
// manual test step (ManualXTestStep): instructions for a human, no module.
// values carry attributeName + free-text value; generated as comments, test skip-marked 'manual'
{ "type": "manual", "name": "Enter Vehicle Data", "values": [StepValue without attributeId] }
// TestStep folder (grouping only)
{ "type": "folder", "name": "Search", "steps": [Step] }
// control flow -> emitted as TODO with the translated branch shown as comments
{ "type": "if", "name": "...", "condition": "raw Tosca condition", "then": [Step], "else": [Step] }
{ "type": "loop" | "while", "name": "...", "condition": "...", "steps": [Step] }
```

## StepValue

```jsonc
{
  "attributeId": "A-USER",
  "attributeName": "User Name",      // used for standard modules and PII detection
  "actionMode": "Input",             // Input|Verify|Buffer|WaitOn|Select|Do|Constraint|Exclude|Insert
  "value": "{CP[User]}",             // raw Tosca value incl. dynamic expressions & {CLICK} etc.
  "operator": "=",                   // optional: = != < > <= >= Contains
  "property": "Visible"              // optional: property to verify/buffer (Visible, Enabled,
                                     // Exists, Checked, or any HTML attribute name)
}
```

## TestCase

```jsonc
{
  "id": "TC-003",
  "name": "Search And Sort",
  "path": "Catalog/Search",          // folder path below TestCases; mirrored under tests/
  "description": "...",
  "tags": ["smoke"],                 // become pytest markers
  "isTemplate": true,                // + dataSheet -> @pytest.mark.parametrize over rows
  "dataSheet": "Product Search",
  "setup": [Step],                   // optional, runs first
  "steps": [Step],
  "teardown": [Step]                 // optional; emitted in try/finally (Tosca cleanup)
}
```

## DataSheet

```jsonc
{ "name": "Product Search", "columns": ["Term", "SortLabel"],
  "rows": [ { "_id": "laptop_case", "Term": "laptop", "SortLabel": "Name" } ] }
```
`_id` becomes the pytest test id; `_disabled: true` skips a row. Column names
must match `{XL[...]}` references in the template.

## ExecutionList

```jsonc
{ "name": "Nightly Regression", "testcaseIds": ["TC-001", "TC-002"] }
```
Becomes marker `el_nightly_regression` → `pytest -m el_nightly_regression`.
