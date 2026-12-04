"""Per-column type inference with confidence scores."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from .util import is_idlike, wilson_lower

NULL_TOKENS = {"", "n/a", "na", "null", "none", "-", "--", "nil", "#n/a", "?"}
TRUE = {"true", "yes", "y", "t"}
FALSE = {"false", "no", "n", "f"}
INT_RE = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)$")
DEC_RE = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$")
PCT_RE = re.compile(r"^([+-]?\d+(\.\d+)?)\s*%$")
CUR_SYMBOLS = ("$", "€", "£", "¥", "USD", "EUR", "GBP")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PHONE_CHARS_RE = re.compile(r"^[\d\s().+\-x]+$")
SLASH_RE = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}")
DATE_HINT = re.compile(r"(date|_on$|_at$|^dob$|time|^day$|_day$)")
PHONE_HINT = re.compile(r"(phone|tel|mobile|fax|cell)")
SERIAL_MIN, SERIAL_MAX = 20000, 80000
EXCEL_EPOCH = dt.datetime(1899, 12, 30)

BASE_DATE_FMTS = ["%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%d-%b-%y", "%b %d %Y", "%Y/%m/%d"]
MDY_FMTS = ["%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y"]
DMY_FMTS = ["%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d.%m.%Y"]
TIME_SUFFIXES = [" %H:%M", " %H:%M:%S", " %I:%M %p", " %I:%M:%S %p"]

FAIL = object()
TYPES = ("bool", "int", "decimal", "currency", "percent", "date", "datetime", "email", "phone", "enum", "text")


@dataclass
class ColumnProfile:
    name: str
    header: str = ""
    logical: str = "text"
    confidence: float = 0.0
    n: int = 0
    nulls: int = 0
    null_tokens: int = 0
    distinct: int = 0
    precision: int | None = None
    scale: int | None = None
    max_len: int = 0
    max_abs: int = 0
    dayfirst: bool | None = None
    rates: dict[str, float] = field(default_factory=dict)
    values: list[Any] = field(default_factory=list)
    violations: list[tuple[int, Any]] = field(default_factory=list)
    group: str | None = None
    note: str = ""

    @property
    def nonnull(self) -> int:
        return sum(v is not None for v in self.values)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "header": self.header,
            "type": self.logical,
            "confidence": self.confidence,
            "nulls": self.nulls,
            "distinct": self.distinct,
            "precision": self.precision,
            "scale": self.scale,
            "max_len": self.max_len,
            "violations": len(self.violations),
            "rates": self.rates,
            "note": self.note,
        }


def is_null(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NULL_TOKENS)


def p_bool(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        t = v.strip().lower()
        if t in TRUE:
            return True
        if t in FALSE:
            return False
    return FAIL


def p_int(v: Any) -> Any:
    if isinstance(v, bool):
        return FAIL
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if INT_RE.match(s) and not (len(s) > 1 and s.lstrip("+-").startswith("0")):
            return int(s.replace(",", ""))
    return FAIL


def p_decimal(v: Any) -> Any:
    if isinstance(v, bool):
        return FAIL
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(v)) if v == v and abs(v) != float("inf") else FAIL
    if isinstance(v, str):
        s = v.strip()
        if s and any(ch.isdigit() for ch in s) and DEC_RE.match(s):
            try:
                return Decimal(s.replace(",", ""))
            except InvalidOperation:
                return FAIL
    return FAIL


def has_currency(s: str) -> bool:
    return any(sym in s for sym in CUR_SYMBOLS)


def p_currency(v: Any) -> Any:
    if not isinstance(v, str):
        return p_decimal(v)
    s = v.strip()
    neg = s.startswith("(") and s.endswith(")")
    for sym in CUR_SYMBOLS:
        s = s.replace(sym, "")
    s = s.strip("() ").replace(" ", "")
    if s.startswith("-"):
        neg, s = True, s[1:]
    d = p_decimal(s)
    if d is FAIL:
        return FAIL
    return -d if neg else d


def p_percent(v: Any) -> Any:
    if isinstance(v, str):
        m = PCT_RE.match(v.strip())
        if m:
            return Decimal(m.group(1)) / 100
    return FAIL


def p_email(v: Any) -> Any:
    return v.strip() if isinstance(v, str) and EMAIL_RE.match(v.strip()) else FAIL


def make_phone(hinted: bool):
    def p_phone(v: Any) -> Any:
        if isinstance(v, int) and not isinstance(v, bool) and hinted:
            v = str(v)
        if not isinstance(v, str):
            return FAIL
        s = v.strip()
        digits = sum(ch.isdigit() for ch in s)
        if not (7 <= digits <= 15) or not PHONE_CHARS_RE.match(s):
            return FAIL
        if s.isdigit() and not hinted:
            return FAIL
        return s

    return p_phone


def _strptime_any(s: str, fmts: list[str]) -> dt.datetime | None:
    for f in fmts:
        try:
            return dt.datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def make_temporal(dayfirst: bool, serial_ok: bool):
    slash = DMY_FMTS + MDY_FMTS if dayfirst else MDY_FMTS + DMY_FMTS
    date_fmts = BASE_DATE_FMTS + slash
    time_fmts = [d + t for d in ["%Y/%m/%d", *slash] for t in TIME_SUFFIXES]

    def parse(v: Any) -> Any:
        if isinstance(v, dt.datetime):
            return v
        if isinstance(v, dt.date):
            return dt.datetime(v.year, v.month, v.day)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if serial_ok and SERIAL_MIN <= v <= SERIAL_MAX:
                return EXCEL_EPOCH + dt.timedelta(days=float(v))
            return FAIL
        if not isinstance(v, str):
            return FAIL
        s = v.strip()
        if len(s) >= 10 and s[:4].isdigit() and s[4] == "-":
            try:
                out = dt.datetime.fromisoformat(s)
                return out.replace(tzinfo=None)
            except ValueError:
                return FAIL
        if not any(ch.isdigit() for ch in s):
            return FAIL
        return _strptime_any(s, date_fmts) or _strptime_any(s, time_fmts) or FAIL

    return parse


def _has_time(d: dt.datetime) -> bool:
    return bool(d.hour or d.minute or d.second or d.microsecond)


def _decimal_shape(values: list[Decimal]) -> tuple[int, int]:
    scale, int_digits = 0, 1
    for d in values:
        t = d.as_tuple()
        exp = int(t.exponent)
        if exp < 0:
            scale = max(scale, -exp)
            int_digits = max(int_digits, len(t.digits) + exp)
        else:
            int_digits = max(int_digits, len(t.digits) + exp)
    return int_digits + scale, scale


def infer_column(name: str, raw: list[Any], header: str = "") -> ColumnProfile:
    prof = ColumnProfile(name=name, header=header or name, n=len(raw))
    nonnull: list[tuple[int, Any]] = []
    for i, v in enumerate(raw):
        if v is None:
            prof.nulls += 1
        elif is_null(v):
            prof.nulls += 1
            prof.null_tokens += 1
        else:
            nonnull.append((i, v))
    k = len(nonnull)
    prof.values = [None] * len(raw)
    if k == 0:
        prof.note = "empty column"
        return prof
    strs = [v for _, v in nonnull if isinstance(v, str)]
    prof.max_len = max(len(str(v)) for _, v in nonnull)

    # Day-first vs month-first for slash dates: decided per column.
    firsts = [SLASH_RE.match(s) for s in strs]
    firsts = [m for m in firsts if m]
    dayfirst = any(int(m.group(1)) > 12 for m in firsts) and not any(int(m.group(2)) > 12 for m in firsts)
    if firsts:
        prof.dayfirst = dayfirst
    plain_temporal = make_temporal(dayfirst, serial_ok=False)
    real_dates = sum(plain_temporal(v) is not FAIL for _, v in nonnull)
    serial_ok = bool(DATE_HINT.search(name)) or real_dates / k >= 0.3
    temporal = make_temporal(dayfirst, serial_ok)
    phone_hint = bool(PHONE_HINT.search(name))

    def p_date(v: Any) -> Any:
        d = temporal(v)
        return FAIL if d is FAIL or _has_time(d) else d.date()

    parsers = {
        "bool": p_bool,
        "int": p_int,
        "decimal": p_decimal,
        "currency": p_currency,
        "percent": p_percent,
        "date": p_date,
        "datetime": temporal,
        "email": p_email,
        "phone": make_phone(phone_hint),
    }
    results: dict[str, tuple[int, list[Any]]] = {}
    for t, fn in parsers.items():
        parsed = [fn(v) for _, v in nonnull]
        results[t] = (sum(p is not FAIL for p in parsed), parsed)
    # A column of plain numbers is not currency; at least 30% must carry a currency symbol.
    if sum(has_currency(s) for s in strs) < 0.3 * k:
        results["currency"] = (0, results["currency"][1])
    # Leading zeros are significant (zip codes, account numbers): such a column is never int.
    if any(len(s) > 1 and s.isdigit() and s.startswith("0") for s in strs):
        results["int"] = (0, results["int"][1])
        results["decimal"] = (0, results["decimal"][1])
    prof.rates = {t: round(ok / k, 3) for t, (ok, _) in results.items()}

    order = ["bool", "date", "datetime", "int", "percent", "currency", "decimal", "email", "phone"]
    if phone_hint:
        order.remove("phone")
        order.insert(1, "phone")
    min_rate = 0.8 if k >= 5 else 1.0
    best = None
    for t in order:
        ok = results[t][0]
        if ok / k >= min_rate and (best is None or ok > results[best][0]):
            best = t
    if best is not None:
        ok, parsed = results[best]
        prof.logical = best
        prof.confidence = wilson_lower(ok, k)
        for (i, v), p in zip(nonnull, parsed, strict=True):
            if p is FAIL:
                prof.violations.append((i, v))
            else:
                prof.values[i] = p
    else:
        best_other = max(ok for ok, _ in results.values())
        prof.logical = "text"
        prof.confidence = wilson_lower(k - best_other, k)
        for i, v in nonnull:
            prof.values[i] = str(v).strip() if not isinstance(v, str) else v
        if best_other:
            top = max(results, key=lambda t: results[t][0])
            prof.note = f"mixed column: {best_other}/{k} values parse as {top}"
        cf = {str(v).casefold() for v in prof.values if v is not None}
        avg = sum(len(str(v)) for v in prof.values if v is not None) / k
        if k >= 6 and len(cf) <= min(15, k // 2) and avg <= 30 and not is_idlike(name):
            prof.logical = "enum"
            reps = k / max(1, len(cf))
            prof.confidence = round(prof.confidence * min(1.0, 0.5 + reps / 10), 3)

    present = [v for v in prof.values if v is not None]
    prof.distinct = len(set(present))
    if prof.logical in ("decimal", "currency", "percent") and present:
        prec, scale = _decimal_shape(present)
        if prof.logical == "currency":
            prec, scale = prec + max(0, 2 - scale), max(scale, 2)
        prof.precision, prof.scale = prec, scale
    if prof.logical == "int" and present:
        prof.max_abs = max(abs(v) for v in present)
    return prof
