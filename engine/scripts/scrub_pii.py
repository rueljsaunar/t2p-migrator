#!/usr/bin/env python3
"""
scrub_pii.py - Replace likely personal data in a Tosca IR (data sheets, step
values, config, block defaults) with deterministic synthetic values BEFORE the
IR is read into an LLM context or committed to the new repository.

The report lists only locations and categories, never the original values.

Usage:
    python scrub_pii.py tosca_ir.json --out tosca_ir.scrubbed.json [--report pii_report.json]
                        [--extra-columns "Customer,Policy No"] [--keep-columns "Country"]

Detection:
  * value patterns: email, phone, credit card (Luhn), IBAN, US SSN, IPv4,
    dates of birth in columns that look like DOB fields
  * column/attribute names suggesting PII (name, address, dob, ssn, passport,
    account, iban, phone, email, ...) -> whole value replaced
Replacement is deterministic (same input -> same fake) so cross-references
between data rows and verifications keep working.
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

PATTERNS = {
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "iban": re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,3})?\b"),
    "card": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": re.compile(r"(?<![\w])\+?\d{1,3}[\s.-]?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?![\w])"),
    "ipv4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
}
# Field-name hints are matched against WHOLE WORDS of the field name (camelCase, spaces,
# underscores and punctuation split words), so "Automobile" does not match "mobile" and
# "Capacity" does not match "city". Multi-word hints match consecutive words.
PII_WORD_HINTS = {
    ("first", "name"), ("last", "name"), ("full", "name"), ("given", "name"), ("surname",),
    ("firstname",), ("lastname",), ("fullname",), ("name",), ("customer",), ("client",), ("patient",),
    ("address",), ("street",), ("city",), ("zip",), ("zipcode",), ("postal",), ("postcode",),
    ("dob",), ("birth",), ("birthdate",), ("birthday",), ("ssn",), ("social", "security"),
    ("passport",), ("national", "id"), ("tax", "id"), ("account",), ("iban",), ("bic",),
    ("card",), ("cvv",), ("phone",), ("telephone",), ("mobile",), ("cell",), ("email",), ("e", "mail"),
    ("license",), ("licence",), ("policy", "number"), ("policy", "no"), ("member", "id"),
    ("username",), ("user", "name"), ("user", "id"), ("userid",), ("login",),
}
SECRET_WORD_HINTS = {("password",), ("passwd",), ("pwd",), ("secret",), ("token",), ("apikey",),
                     ("api", "key"), ("passcode",), ("pin",)}

# Tosca action values that are never data: {Click}, {ENTER}, {SENDKEYS[..]}, {B[x]}, X, True ...
ACTION_VALUE = re.compile(r"^(?:\s*\{[A-Za-z]+(?:\[[^\]]*\])*\}\s*)+$")
NON_DATA_VALUES = {"x", "o", "true", "false", "yes", "no", "on", "off"}


def field_words(field: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(field or ""))
    return [w for w in re.split(r"[^0-9A-Za-z]+", s.lower()) if w]


def has_hint(words: list[str], hints: set) -> bool:
    for hint in hints:
        n = len(hint)
        if any(tuple(words[i:i + n]) == hint for i in range(len(words) - n + 1)):
            return True
    return False


def luhn_ok(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    s = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n *= 2
            n -= 9 if n > 9 else 0
        s += n
    return s % 10 == 0


def h(v: str, n=6) -> str:
    return hashlib.sha256(v.encode()).hexdigest()[:n]


def fake_for(category: str, original: str) -> str:
    k = h(original)
    num = int(k, 16)
    return {
        "email": f"user_{k}@example.test",
        "card": "4111111111111111",
        "iban": f"GB00TEST{num % 10**14:014d}",
        "ssn": f"000-{num % 100:02d}-{num % 10000:04d}",
        "phone": f"+1-555-{num % 1000:03d}-{num % 10000:04d}",
        "ipv4": f"192.0.2.{num % 254 + 1}",
    }.get(category, f"TEST_{category.upper()}_{k}")


class Scrubber:
    def __init__(self, extra, keep):
        self.found = Counter()
        self.secrets: set[str] = set()
        self.locations = []
        self.extra = {e.strip().lower() for e in extra if e.strip()}
        self.keep = {e.strip().lower() for e in keep if e.strip()}

    def field_is_pii(self, field: str) -> str | None:
        f = (field or "").lower()
        if f in self.keep:
            return None
        if f in self.extra:
            return "named_field"
        words = field_words(field)
        if has_hint(words, SECRET_WORD_HINTS):
            return "secret"
        if has_hint(words, PII_WORD_HINTS):
            return "named_field"
        return None

    def scrub_value(self, value, field: str, where: str):
        if not isinstance(value, str) or value.strip() == "" or ACTION_VALUE.match(value) \
                or value.strip().lower() in NON_DATA_VALUES:
            return value  # Tosca actions/expressions ({Click}, {ENTER}, {CP[x]}) and flags are not data
        cat = self.field_is_pii(field)
        if cat == "secret":
            # Move the secret out of the code: reference a config parameter that must be
            # supplied via env var TOSCA_CP_SECRET_<hash> or config/local.json.
            # Trailing keyboard tokens such as {ENTER} are preserved.
            m = re.search(r"((?:\{[A-Z]+\})+)$", value)
            tail = m.group(1) if m else ""
            body = value[:len(value) - len(tail)]
            if not body:
                return value
            key = f"SECRET_{h(body).upper()}"
            self._hit(cat, where, field)
            self.secrets.add(key)
            return "{CP[" + key + "]}" + tail
        if cat:
            self._hit(cat, where, field)
            return fake_for(cat, value)
        new = value
        for name, rx in PATTERNS.items():
            def repl(m, name=name):
                s = m.group(0)
                if name == "card" and not luhn_ok(s):
                    return s
                if name == "phone" and len(re.sub(r"\D", "", s)) < 9:
                    return s
                if name == "ipv4" and not all(0 <= int(x) <= 255 for x in s.split(".")):
                    return s
                self._hit(name, where, field)
                return fake_for(name, s)
            new = rx.sub(repl, new)
        return new

    def _hit(self, cat, where, field):
        self.found[cat] += 1
        self.locations.append({"category": cat, "where": where, "field": field})

    def scrub_steps(self, steps, where):
        for s in steps or []:
            for v in s.get("values", []):
                v["value"] = self.scrub_value(v.get("value"), v.get("attributeName") or "", where)
            if s.get("params"):
                for k in list(s["params"]):
                    s["params"][k] = self.scrub_value(s["params"][k], k, where)
            for sub in ("steps", "then", "else"):
                self.scrub_steps(s.get(sub), where)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default="pii_report.json")
    ap.add_argument("--extra-columns", default="")
    ap.add_argument("--keep-columns", default="")
    a = ap.parse_args()
    ir = json.loads(Path(a.ir).read_text(encoding="utf-8"))
    sc = Scrubber(a.extra_columns.split(","), a.keep_columns.split(","))

    for sheet in ir.get("dataSheets", []):
        for i, row in enumerate(sheet.get("rows") or []):
            for col in list(row):
                if col.startswith("_"):
                    continue
                row[col] = sc.scrub_value(row[col], col, f"dataSheet:{sheet.get('name')}[row {i}]")
    for tc in ir.get("testcases", []):
        for k in ("setup", "steps", "teardown"):
            sc.scrub_steps(tc.get(k), f"testcase:{tc.get('id')}")
    for b in ir.get("blocks", []):
        sc.scrub_steps(b.get("steps"), f"block:{b.get('id')}")
        for p in b.get("parameters") or []:
            p["default"] = sc.scrub_value(p.get("default"), p.get("name") or "", f"block:{b.get('id')}")
    cfg = ir.get("config") or {}
    for k in list(cfg):
        if isinstance(cfg[k], str):
            if sc.field_is_pii(k) == "secret":
                del cfg[k]  # never commit secrets; supply via TOSCA_CP_<NAME> or config/local.json
                sc._hit("secret", "config", k)
                sc.secrets.add(k)
            else:
                cfg[k] = sc.scrub_value(cfg[k], k, "config")

    Path(a.out).write_text(json.dumps(ir, indent=2, ensure_ascii=False), encoding="utf-8")
    Path(a.report).write_text(json.dumps({"counts": sc.found, "locations": sc.locations,
                                          "secrets_to_supply": sorted(sc.secrets)}, indent=2), encoding="utf-8")
    print(f"Replacements by category: {dict(sc.found) or 'none'}")
    print(f"Scrubbed IR  -> {a.out}")
    print(f"Location log -> {a.report} (contains no original values)")
    if sc.secrets:
        print(f"Secrets removed; supply at runtime via env TOSCA_CP_<NAME> or config/local.json: "
              f"{', '.join(sorted(sc.secrets))}")
    print("Review the log: whitelist false positives with --keep-columns and re-run.")


if __name__ == "__main__":
    main()
