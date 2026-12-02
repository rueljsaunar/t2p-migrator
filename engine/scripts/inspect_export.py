#!/usr/bin/env python3
"""
inspect_export.py - Unpack and profile a Tosca export whose schema is unknown
(.tsu subset, .zip, gzip'd XML, plain XML or JSON), so an adapter to the IR
can be written. Prints STRUCTURE ONLY: element/type names, attribute keys,
nesting paths and counts. Text values are masked so test data (which may hold
customer PII) never enters the conversation.

Usage:
    python inspect_export.py <file-or-dir> [--unpack-to ./tosca_unpacked] [--samples 2]
"""
import argparse
import gzip
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

INTERESTING = re.compile(r"(module|attribute|testcase|teststep|value|folder|reuse|block|template|"
                         r"sheet|instance|execution|param|buffer)", re.I)


def read_payloads(path: Path):
    """Yield (name, bytes) for every XML/JSON payload, transparently unpacking zip/gzip."""
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        yield from _classify(path.name + "!gunzip", gzip.decompress(data))
    elif data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if not n.endswith("/"):
                    yield from _classify(f"{path.name}!{n}", z.read(n))
    else:
        yield from _classify(path.name, data)


def _classify(name, data):
    if data[:2] == b"\x1f\x8b":
        yield from _classify(name + "!gunzip", gzip.decompress(data))
    elif data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if not n.endswith("/"):
                    yield from _classify(f"{name}!{n}", z.read(n))
    else:
        yield name, data


def mask(v: str) -> str:
    if v is None:
        return ""
    v = str(v)
    if re.fullmatch(r"[0-9a-fA-F-]{20,}", v):
        return "<guid>"
    if v.lower() in ("true", "false"):
        return v
    return f"<str:{len(v)}>"


def profile_xml(name, data, samples):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        print(f"  ! not parseable as XML ({e}); first bytes: {data[:16]!r}")
        return
    tags, types, attr_keys, paths = Counter(), Counter(), defaultdict(Counter), Counter()
    examples = defaultdict(list)

    def walk(el, path):
        tag = el.tag.split("}")[-1]
        tags[tag] += 1
        p = f"{path}/{tag}"
        paths[p if len(p) < 160 else p[-160:]] += 1
        for k in el.attrib:
            attr_keys[tag][k] += 1
        for k in ("Type", "type", "ObjectType", "ClassName", "xsi:type"):
            if k in el.attrib:
                types[el.attrib[k]] += 1
        if INTERESTING.search(tag) or any(INTERESTING.search(str(v)) for v in el.attrib.values()):
            if len(examples[tag]) < samples:
                examples[tag].append({k: mask(v) for k, v in el.attrib.items()} |
                                     {"_children": sorted({c.tag.split('}')[-1] for c in el})[:15]})
        for c in el:
            walk(c, p)

    walk(root, "")
    print(f"  root: <{root.tag}>  elements: {sum(tags.values())}")
    print("  top tags:", ", ".join(f"{t}({n})" for t, n in tags.most_common(30)))
    if types:
        print("  type-like attribute values:", ", ".join(f"{t}({n})" for t, n in types.most_common(40)))
    print("  attribute keys per tag (top 15 tags):")
    for t, _ in tags.most_common(15):
        if attr_keys[t]:
            print(f"    {t}: {', '.join(k for k, _ in attr_keys[t].most_common(20))}")
    print("  frequent nesting paths:")
    for p, n in paths.most_common(15):
        print(f"    {n:>6}  {p}")
    if examples:
        print("  masked samples of interesting elements:")
        for t, ex in list(examples.items())[:20]:
            for e in ex:
                print(f"    {t}: {json.dumps(e)[:300]}")


def profile_json(name, data):
    obj = json.loads(data)

    def shape(o, depth=0):
        if depth > 4:
            return "…"
        if isinstance(o, dict):
            return {k: shape(v, depth + 1) for k, v in list(o.items())[:25]}
        if isinstance(o, list):
            return [f"len={len(o)}", shape(o[0], depth + 1)] if o else []
        return type(o).__name__

    print(json.dumps(shape(obj), indent=2)[:4000])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--unpack-to", help="write unpacked payloads here for adapter development")
    ap.add_argument("--samples", type=int, default=2)
    a = ap.parse_args()
    root = Path(a.path)
    files = [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else [root]
    for f in files:
        for name, data in read_payloads(f):
            print(f"\n=== {name}  ({len(data):,} bytes)")
            if a.unpack_to:
                out = Path(a.unpack_to) / re.sub(r"[!/\\:]", "__", name)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
            head = data.lstrip()[:1]
            if head == b"<" or data[:3] == b"\xef\xbb\xbf":
                profile_xml(name, data, a.samples)
            elif head in (b"{", b"["):
                profile_json(name, data)
            else:
                print(f"  binary/unknown payload; first bytes {data[:16]!r}. "
                      "Use the TCAPI exporter (assets/ToscaIRExporter) instead.")


if __name__ == "__main__":
    main()
