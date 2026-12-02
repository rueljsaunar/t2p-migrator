# Migrated Playwright + pytest suite

Generated from a Tricentis Tosca workspace by the `tosca-to-playwright` skill.

## Setup
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install --with-deps chromium
```

## Run
```bash
pytest                              # all tests
pytest -m el_regression             # one migrated Tosca execution list
pytest -n auto                      # parallel
pytest --headed --slowmo 300 -k login
BASE_URL=https://test.example.com pytest
```
Config parameters (`{CP[...]}` in Tosca) resolve from `TOSCA_CP_<NAME>` env vars,
then `config/local.json` (git-ignored, put secrets here), then `config/config.json`.

## Layout
- `pages/` page objects (one per Tosca module)
- `flows/blocks.py` reusable flows (Tosca reusable TestStep blocks)
- `tests/` one file per Tosca test case, mirroring the Tosca folder tree
- `data/` data sheets for template test cases (TCD)
- `utils/tosca_runtime.py` helpers for Tosca dynamic expressions
- `MIGRATION_REPORT.md`, `migration_manifest.json` traceability back to Tosca
