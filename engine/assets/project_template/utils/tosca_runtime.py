"""Helpers that emulate Tosca dynamic expressions and data handling."""
import ast
import json
import operator
import random
import re
import string
from datetime import datetime, timedelta
from pathlib import Path

from dateutil.relativedelta import relativedelta

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


# ---------- data-driven (Test Case Design / templates) ----------
def load_rows(sheet: str) -> list[dict]:
    path = DATA_DIR / f"{sheet}.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [r for r in rows if not r.get("_disabled")]


def row_id(row: dict) -> str:
    return str(row.get("_id") or row.get("Name") or row.get("name") or "row")


# ---------- {RND[n]} ----------
def rnd(arg: str) -> str:
    """{RND[5]} -> 5 random digits."""
    n = int(arg or 6)
    return "".join(random.choice(string.digits) for _ in range(n))


# ---------- {DATE[base][offset][format]} ----------
_FMT = [("yyyy", "%Y"), ("yy", "%y"), ("MMMM", "%B"), ("MMM", "%b"), ("MM", "%m"),
        ("dddd", "%A"), ("ddd", "%a"), ("dd", "%d"), ("HH", "%H"), ("hh", "%I"),
        ("mm", "%M"), ("ss", "%S"), ("tt", "%p")]


def _net_to_strftime(fmt: str) -> str:
    """Convert a .NET-style date format (as used by Tosca) to strftime."""
    if not fmt:
        return "%m/%d/%Y"
    out, i = "", 0
    while i < len(fmt):
        for net, py in _FMT:
            if fmt.startswith(net, i):
                out += py
                i += len(net)
                break
        else:
            ch = fmt[i]
            out += {"d": "%d", "M": "%m"}.get(ch, "%%" if ch == "%" else ch)
            i += 1
    return out


def tosca_date(base: str = "", offset: str = "", fmt: str = "", *_ignored) -> str:
    """Approximates Tosca {DATE[base][offset][format]}.
    base: '' / 'TODAY' / 'NOW' = now, or an ISO / MM/DD/YYYY date.
    offset: e.g. '+3d', '-1M', '+2y', '+4h' (combinable)."""
    dt = datetime.now()
    if base and base.upper() not in ("TODAY", "NOW"):
        try:
            dt = datetime.fromisoformat(base)
        except ValueError:
            dt = datetime.strptime(base, "%m/%d/%Y")
    for sign, num, unit in re.findall(r"([+-])\s*(\d+)\s*([dDMyYhHmws])", offset or ""):
        n = int(num) * (1 if sign == "+" else -1)
        dt += {"d": timedelta(days=n), "D": timedelta(days=n), "w": timedelta(weeks=n),
               "M": relativedelta(months=n), "y": relativedelta(years=n), "Y": relativedelta(years=n),
               "h": timedelta(hours=n), "H": timedelta(hours=n), "m": timedelta(minutes=n),
               "s": timedelta(seconds=n)}[unit]
    return dt.strftime(_net_to_strftime(fmt))


def number_of_days(arg: str) -> int:
    a, b = [datetime.fromisoformat(x.strip()) for x in arg.split(",")]
    return abs((b - a).days)


# ---------- {MATH[...]} (safe arithmetic only, no eval) ----------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def math_expr(expr: str, buffers: dict | None = None):
    expr = re.sub(r"\{B\[(.*?)\]\}", lambda m: str((buffers or {})[m.group(1)]), expr)

    def ev(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        raise ValueError(f"Unsupported MATH expression: {expr}")

    result = ev(ast.parse(expr, mode="eval").body)
    return int(result) if float(result).is_integer() else result


def to_number(text) -> float:
    cleaned = re.sub(r"[^0-9.\-]", "", str(text))
    return float(cleaned) if cleaned not in ("", "-", ".") else 0.0
