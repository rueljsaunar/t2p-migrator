# T2P Migrator

Desktop app that converts Tricentis Tosca test automation into a Playwright + Python (pytest)
project. It is a guided front end for the conversion scripts of the `tosca-to-playwright` skill.

## The six steps

| Step | What happens |
|---|---|
| 1. Source | Export a Tosca workspace (Windows, needs Tosca Commander), or open an exported `tosca_ir.json` |
| 2. Scope | Tick the folders to convert. Non-web folders and Tosca's bundled examples start unticked |
| 3. Check | Export problems are repaired automatically. Anything left gets a decision: keep as manual, or leave out |
| 4. Protect | Personal data is replaced with made-up values and passwords are moved out of the tests |
| 5. Generate | Creates the pytest project: tests, page objects, data, settings, migration report |
| 6. Results | Review counts, locator reliability, per-test review work; install and check the project |

The app never shows test data values. Original exports stay in the work folder on your computer
(`Documents\T2P Migrator\<project>\export`); only the generated project is meant for version control.

> **Full walkthrough:** [`docs/tutorial.html`](docs/tutorial.html) is a complete user and scripting
> guide — the six wizard steps and every command-line script with its options and examples. Open it in
> any browser.

## Run from source

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

`python app.py --selftest` runs the bundled sample through the whole conversion without the
window and prints `OK` when the installation works.

## Build the Windows program

```powershell
.\build.ps1
```

This creates `dist\T2P Migrator\T2P Migrator.exe` (a folder you can zip and hand to colleagues;
they need no Python to convert). When the .NET SDK and Tosca Commander are present, the script
also builds the Tosca exporter into `dist\T2P Migrator\exporter`. Otherwise use **Build exporter**
on the Source step later.

## What each machine needs

| Task | Needs |
|---|---|
| Convert an exported file | Nothing besides the app |
| Export from a workspace | Windows, Tosca Commander (licensed for TCAPI), .NET SDK 6+ to build the exporter once |
| "Install and check" on the Results step | Python 3.10+ and internet access (for `pip install`) |

## Limits

- The Tosca export has only been exercised through the command-line exporter, not through this
  app's Export form, because that needs a Tosca installation. The form passes the same arguments.
- Generated tests need a review against the live application (weak locators, IF/loop and table
  steps, hard waits). The Results step gives the prompt to continue in Claude Code.
- Non-web tests (SAP, desktop, mainframe) are not converted; they are skip-marked or left out.
- "Replace the earlier project" deletes and recreates the project folder, including a `.venv`
  inside it. The app only ever replaces a folder that holds a project it generated.

## Layout

```
app.py                 entry point (and --selftest)
t2p/engine.py          runs the scripts, parses results (no Qt; testable headless)
t2p/window.py          main window, navigation, background jobs
t2p/pages.py           the six steps
t2p/widgets.py         progress rail, ledger, banners, lists
t2p/theme.py           colours and style sheet for the light and dark themes
t2p/icons.py           icons drawn in code
engine/                conversion scripts, project template, exporter source, sample export
tools/drive.py         drives the whole flow without a display and saves screenshots
t2p.spec, build.ps1    packaging
```

## License

Copyright © 2026 Ruel J. Saunar. All rights reserved.

This is proprietary software. No license is granted to use, copy, modify, or
distribute this code or its generated output without the author's written
permission.
