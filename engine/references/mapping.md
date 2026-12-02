# Tosca → Playwright/pytest mapping and refinement playbook

Contents: 1. Concept map · 2. ActionModes · 3. Input special values ·
4. Dynamic expressions · 5. Locators · 6. Resolving each TODO type ·
7. Things that change behaviour silently

## 1. Concept map

| Tosca | Generated Python |
|---|---|
| Module (XScan) | `pages/<module>.py` class, one `@property` Locator per attribute |
| Module attribute, nested | chained locator `self.parent.locator(...)` |
| TestCase | `tests/<folder path>/test_<name>.py::test_<name>` |
| TestStep folder | `# --- name ---` comment |
| Reusable TestStep block / Library | function in `flows/blocks.py(page, buffers, params)` |
| Business parameters `{PL[x]}` | `params["x"]` with defaults merged in |
| Template + TCD instances `{XL[x]}` | `@pytest.mark.parametrize("row", rt.load_rows(...))`, `row["x"]` |
| Buffers `{B[x]}` | `buffers` fixture (per-test dict) |
| Configuration params `{CP[x]}` | `settings.cp("x")` (env `TOSCA_CP_X` > local.json > config.json) |
| Cleanup / teardown steps | `try: ... finally:` |
| Recovery scenarios | not migrated: use `pytest-rerunfailures` (`--reruns 1`) or explicit fixture logic |
| ExecutionList | marker `el_<name>`; CI job runs `pytest -m el_<name>` |
| Test case keywords/tags | pytest markers |
| Tosca result / logs | pytest-playwright screenshot, video and trace on failure |
| Distributed Execution (DEX) | `pytest -n auto` (pytest-xdist) and CI matrix |

## 2. ActionModes

| ActionMode | Generated |
|---|---|
| Input | see §3 |
| Verify `=` | `expect(loc).to_have_text(v)` (or `to_have_value` for text boxes/combos) |
| Verify `*x*` wildcard / `Contains` | `to_contain_text` |
| Verify `!=` | `not_to_have_text` / `not_to_have_value` |
| Verify `<` `>` `<=` `>=` | `rt.to_number(...)` comparison with `assert` |
| Verify property Visible/Exists/Enabled/Checked | `to_be_visible` / `to_be_enabled` / `to_be_checked` (negated for False) |
| Verify other property | `to_have_attribute(prop, v)` |
| WaitOn | same as Verify with `timeout=settings.wait_on_timeout_ms` |
| Buffer | `buffers[name] = loc.input_value()` or `.inner_text().strip()` |
| Select | navigation only → comment; on combobox with value → `select_option` |
| Do | `click()` |
| Constraint / Exclude | TODO: table row filtering (§6) |
| Insert / Delete | TODO (API/DB oriented) |

## 3. Input special values

`{CLICK}` → `click()`, `{DOUBLECLICK}` → `dblclick()`, `{RIGHTCLICK}` →
`click(button="right")`, `{MOUSEOVER}` → `hover()`, `{ENTER}`/`{TAB}`/`{ESC}`… →
`press(...)`, `text{ENTER}` → `fill` + `press`, `{SENDKEYS[x]}` →
`press_sequentially`, CheckBox `True/False` → `check()/uncheck()`, ComboBox →
`select_option(label=...)`. Empty values are skipped, as in Tosca.

## 4. Dynamic expressions

| Tosca | Python |
|---|---|
| `{B[x]}` | `buffers["x"]` |
| `{CP[x]}` | `settings.cp("x")` |
| `{XL[x]}` | `row["x"]` |
| `{PL[x]}` | `params["x"]` |
| `{RND[n]}` | `rt.rnd("n")` |
| `{DATE[base][offset][fmt]}` | `rt.tosca_date(base, offset, fmt)` (.NET format codes converted) |
| `{MATH[expr]}` | `rt.math_expr(expr, buffers)` (safe AST arithmetic, no eval) |
| `{NUMBEROFDAYS[a,b]}`, `{STRINGTOLOWER}`, `{STRINGTOUPPER}`, `{TRIM}` | helpers / str methods |
| anything else (`{XB}`, `{REGEX}`, `{BASE64}`, `{ENCRYPT}`…) | kept as literal + TODO |

## 5. Locators

Priority and confidence used by the generator:

1. **high**: `data-testid`/`data-test`/`data-qa` → `get_by_test_id`; role + accessible
   name for buttons/links/tabs → `get_by_role(..., exact=True)`; stable `Id` → `#id`
2. **medium**: `Label` → `get_by_label`; `Name` → `[name=...]`; `Placeholder`; `Title`
3. **low** (TODO): `InnerText` → `get_by_text`; `ClassName` → css `.first`; `XPath`;
   ids that look generated (`4+ digits`, `ember123`, `ext-gen`)
4. **none** (TODO, will fail): no usable property → `locator('TODO_LOCATOR')`

When hardening low/none locators, open the page (Playwright MCP, `playwright codegen`,
or `page.pause()`) and prefer, in order: `get_by_role` with name, `get_by_label`,
`get_by_test_id` (ask the app team to add test ids where missing; this is the single
best long-term investment), then scoped CSS. Never keep positional XPath such as
`//tr[1]/td[3]`; express intent instead:
`self.results.get_by_role("row").first.get_by_role("cell").nth(2)`.

Tosca module `Title`/`Url` are *window selection* criteria, not navigation. They are
emitted as docstring / `URL_HINT`; if a test relies on a new tab or popup, use
`with page.expect_popup() as p: ...` and build the page object on `p.value`.

## 6. Resolving each TODO type

- **IF / loop constructs**: translate the condition into Python using locator state, e.g.
  `if catalog.cart_count.inner_text() == "0":`. For loops over table rows use
  `for row in table.get_by_role("row").all():`. Prefer removing conditional logic
  entirely if the test data can make the state deterministic: conditionals in tests
  usually hide flakiness.
- **Constraint/Exclude (table steering)**:
  `row = table.get_by_role("row").filter(has_text=value)` then act on `row.get_by_role(...)`.
  Multiple constraints chain `.filter()`; Exclude uses `.filter(has_not_text=...)`.
- **TBox Wait**: delete and replace with an `expect(...)` on the condition the wait was for.
  Playwright auto-waits for actionability, so most Tosca waits are unnecessary.
- **Weak locators**: §5.
- **Unsupported technology**: leave the test skip-marked and list it in the report as
  "remains in Tosca" (or route to an API test with Playwright `APIRequestContext` if the
  SAP/desktop step was only creating test data).
- **Unknown dynamic expressions**: implement in `utils/tosca_runtime.py`, keep names readable.
- **Missing references**: re-export; the subset usually missed a library or module folder.
- **XL/PL used out of context**: the step was copied between template and block in Tosca;
  pass the value explicitly as a block parameter.

## 7. Things that change behaviour silently (check these)

- **Buffers across test cases.** Tosca buffers persist per agent/run; pytest `buffers` is
  per test. A test that reads a buffer it never wrote depended on an earlier test.
  Make that dependency explicit (session fixture, API setup) rather than ordering tests.
- **Verify on text** in Tosca often matches the InnerText of the whole control including
  child text; `to_have_text` normalises whitespace but matches the full text. Use
  `to_contain_text` if a verification starts failing on extra child text.
- **Case-sensitivity and wildcards**: Tosca `*` wildcards become `to_contain_text`; other
  regex-like Tosca matching needs `re.compile(...)`.
- **Timeouts**: Tosca's default sync timeouts are long; generated code uses 15 s
  (`DEFAULT_TIMEOUT_MS`) and 30 s for WaitOn. Tune via env, not per step.
- **Self-healing / Vision AI**: there is no equivalent; the locator review in §5 is the
  replacement.
