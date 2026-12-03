"""Deterministic data analysis for uploaded CSV / XLSX tables.

Everything returned is computed from the uploaded bytes. Nothing is estimated,
sampled silently, or invented; files over the limits are *rejected*, never
silently truncated, so no statistic can be mistaken for a full-data result.
The service is stateless: uploaded data is never written to disk or the database,
so there is no cross-user / cross-organisation exposure of table contents.
"""
from __future__ import annotations

import csv
import io
import math
import statistics
import zipfile
from datetime import date, datetime
from typing import Any

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLS = 200
MAX_XLSX_UNCOMPRESSED = 60 * 1024 * 1024   # zip-bomb guard
MAX_CELL_CHARS = 2_000
PREVIEW_ROWS = 20
HIST_BINS = 10


class DataAnalysisError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- parsing

def _clean_cell(v: Any) -> Any:
    if isinstance(v, str):
        return v[:MAX_CELL_CHARS]
    return v


def _detect_delimiter(text: str) -> str:
    """Pick the delimiter that splits the header line into the most fields (quote-aware).
    More predictable than csv.Sniffer on small or ragged files; ties resolve to comma."""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    best, best_n = ",", 1
    for d in (",", ";", "\t", "|"):
        try:
            n = len(next(csv.reader([first], delimiter=d)))
        except (csv.Error, StopIteration):
            continue
        if n > best_n:
            best, best_n = d, n
    return best


def _parse_csv(data: bytes) -> tuple[list[str], list[list[Any]], list[str]]:
    warnings: list[str] = []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        warnings.append("File is not valid UTF-8; decoded as Latin-1. Check special characters.")
    if not text.strip():
        raise DataAnalysisError("The file is empty.")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_detect_delimiter(text))
    rows: list[list[Any]] = []
    for r in reader:
        rows.append([_clean_cell(c) for c in r])
        if len(rows) > MAX_ROWS + 1:
            raise DataAnalysisError(f"Too many rows (limit {MAX_ROWS:,}). Split or aggregate the file.", 413)
    if not rows:
        raise DataAnalysisError("The file contains no rows.")
    return rows[0], rows[1:], warnings


def _parse_xlsx(data: bytes) -> tuple[list[str], list[list[Any]], list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_XLSX_UNCOMPRESSED:
                raise DataAnalysisError("Workbook expands to an unsafe size and was rejected.", 413)
    except zipfile.BadZipFile:
        raise DataAnalysisError("Not a valid .xlsx workbook.") from None
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except DataAnalysisError:
        raise
    except Exception:
        raise DataAnalysisError("The workbook could not be read.") from None
    warnings: list[str] = []
    try:
        ws = wb.worksheets[0]
        if len(wb.worksheets) > 1:
            warnings.append(f"Workbook has {len(wb.worksheets)} sheets; only the first ('{ws.title}') was analysed.")
        rows: list[list[Any]] = []
        for r in ws.iter_rows(values_only=True):
            rows.append([_clean_cell(c) for c in r])
            if len(rows) > MAX_ROWS + 1:
                raise DataAnalysisError(f"Too many rows (limit {MAX_ROWS:,}). Split or aggregate the file.", 413)
    finally:
        wb.close()
    while rows and all(c is None for c in rows[-1]):
        rows.pop()
    if not rows:
        raise DataAnalysisError("The first sheet is empty.")
    warnings.append("Formula cells are read as their last saved values; formulas are not re-evaluated.")
    return ["" if c is None else str(c) for c in rows[0]], rows[1:], warnings


# --------------------------------------------------------------------------- typing

_MISSING = {"", "na", "n/a", "nan", "null", "none", "-"}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")


def _is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in _MISSING) or \
        (isinstance(v, float) and math.isnan(v))


def _to_number(v: Any):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        s = v.strip().replace(",", "") if v.count(",") and v.replace(",", "").replace(".", "", 1).lstrip("-").isdigit() else v.strip()
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _to_date(v: Any):
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    if isinstance(v, str):
        s = v.strip()
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
    return None


def _infer_type(values: list[Any]) -> str:
    present = [v for v in values if not _is_missing(v)]
    if not present:
        return "empty"
    if all(isinstance(v, bool) or (isinstance(v, str) and v.strip().lower() in ("true", "false")) for v in present):
        return "boolean"
    if all(_to_number(v) is not None for v in present):
        return "numeric"
    if all(_to_date(v) is not None for v in present):
        return "date"
    return "text"


# --------------------------------------------------------------------------- statistics

def _quantiles(sorted_vals: list[float]):
    if len(sorted_vals) < 2:
        v = sorted_vals[0]
        return v, v, v
    q = statistics.quantiles(sorted_vals, n=4, method="inclusive")
    return q[0], q[1], q[2]


def _numeric_profile(nums: list[float]) -> tuple[dict, dict]:
    s = sorted(nums)
    q1, med, q3 = _quantiles(s)
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    outliers = sum(1 for x in s if x < lo or x > hi) if iqr > 0 else 0
    prof = {"min": s[0], "max": s[-1], "mean": statistics.fmean(s), "median": med, "q1": q1, "q3": q3,
            "stdev": statistics.stdev(s) if len(s) > 1 else 0.0, "outliers_iqr": outliers}
    # histogram
    lo_v, hi_v = s[0], s[-1]
    if lo_v == hi_v:
        hist = {"bins": [{"start": lo_v, "end": hi_v, "count": len(s)}]}
    else:
        width = (hi_v - lo_v) / HIST_BINS
        counts = [0] * HIST_BINS
        for x in s:
            counts[min(int((x - lo_v) / width), HIST_BINS - 1)] += 1
        hist = {"bins": [{"start": lo_v + i * width, "end": lo_v + (i + 1) * width, "count": c}
                         for i, c in enumerate(counts)]}
    return prof, hist


def analyze_bytes(filename: str, data: bytes) -> dict:
    if not data:
        raise DataAnalysisError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise DataAnalysisError(f"File exceeds the {MAX_BYTES // (1024 * 1024)} MB limit.", 413)
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        header, rows, warnings = _parse_xlsx(data)
    elif name.endswith((".csv", ".tsv", ".txt")):
        header, rows, warnings = _parse_csv(data)
    else:
        raise DataAnalysisError("Unsupported file type. Upload .csv, .tsv or .xlsx.", 415)

    if len(header) > MAX_COLS:
        raise DataAnalysisError(f"Too many columns (limit {MAX_COLS}).", 413)
    ncols = len(header)
    # normalise header names; keep order, make unique
    names: list[str] = []
    for i, h in enumerate(header):
        base = (str(h).strip() or f"column_{i + 1}")[:80]
        n, k = base, 2
        while n in names:
            n, k = f"{base}_{k}", k + 1
        names.append(n)
    # pad/truncate ragged rows, and report it
    ragged = sum(1 for r in rows if len(r) != ncols)
    if ragged:
        warnings.append(f"{ragged} row(s) had a different number of cells than the header; padded or truncated.")
    rows = [(list(r) + [None] * ncols)[:ncols] for r in rows]
    if not rows:
        raise DataAnalysisError("The file has a header but no data rows.")

    findings: list[dict] = []
    columns: list[dict] = []
    charts: list[dict] = []
    numeric_cols: dict[str, list[float | None]] = {}

    seen: dict[tuple, int] = {}
    for r in rows:
        key = tuple("" if _is_missing(c) else str(c) for c in r)
        seen[key] = seen.get(key, 0) + 1
    duplicates = sum(c - 1 for c in seen.values() if c > 1)
    if duplicates:
        findings.append({"severity": "warning", "kind": "duplicate_rows", "column": None,
                         "message": f"{duplicates} duplicate row(s) found ({duplicates / len(rows):.1%} of rows)."})

    for ci, name_ in enumerate(names):
        col = [r[ci] for r in rows]
        present = [v for v in col if not _is_missing(v)]
        missing = len(col) - len(present)
        ctype = _infer_type(col)
        entry: dict[str, Any] = {"name": name_, "type": ctype, "count": len(present), "missing": missing,
                                 "missing_pct": round(missing / len(col) * 100, 2),
                                 "unique": len({str(v) for v in present})}
        if missing / len(col) >= 0.2:
            findings.append({"severity": "warning", "kind": "high_missing", "column": name_,
                             "message": f"'{name_}' is {missing / len(col):.0%} missing; consider dropping, imputing or investigating the source."})
        if ctype != "empty" and entry["unique"] == 1 and len(present) > 1:
            findings.append({"severity": "info", "kind": "constant_column", "column": name_,
                             "message": f"'{name_}' has a single value and carries no information."})
        if ctype == "empty":
            findings.append({"severity": "warning", "kind": "empty_column", "column": name_,
                             "message": f"'{name_}' contains no values."})
        if ctype == "numeric":
            nums = [_to_number(v) for v in present]
            prof, hist = _numeric_profile(nums)  # type: ignore[arg-type]
            entry["stats"] = prof
            numeric_cols[name_] = [None if _is_missing(v) else _to_number(v) for v in col]
            charts.append({"type": "histogram", "column": name_, "bins": hist["bins"]})
            if prof["outliers_iqr"]:
                findings.append({"severity": "info", "kind": "outliers", "column": name_,
                                 "message": f"'{name_}' has {prof['outliers_iqr']} value(s) outside 1.5×IQR."})
        elif ctype == "date":
            ds = sorted(_to_date(v) for v in present)  # type: ignore[type-var]
            entry["stats"] = {"min": ds[0].isoformat(), "max": ds[-1].isoformat()}
        elif ctype in ("text", "boolean"):
            counts: dict[str, int] = {}
            for v in present:
                counts[str(v)] = counts.get(str(v), 0) + 1
            top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
            entry["top_values"] = [{"value": k[:80], "count": c} for k, c in top]
            if ctype == "text" and entry["unique"] <= 25 and len(present) >= 5:
                charts.append({"type": "bar", "column": name_,
                               "categories": [{"label": k[:40], "count": c} for k, c in top]})
            padded = sum(1 for v in present if isinstance(v, str) and v != v.strip())
            if padded:
                findings.append({"severity": "info", "kind": "whitespace", "column": name_,
                                 "message": f"'{name_}' has {padded} value(s) with leading/trailing whitespace."})
            lowered = {}
            for k in counts:
                lowered.setdefault(k.strip().lower(), []).append(k)
            variants = [v for v in lowered.values() if len(v) > 1]
            if variants:
                findings.append({"severity": "info", "kind": "inconsistent_case", "column": name_,
                                 "message": f"'{name_}' has values differing only by case/spacing, e.g. {variants[0][:3]}."})
        elif ctype == "numeric":
            pass
        # mixed numeric-looking text
        if ctype == "text" and present:
            share = sum(1 for v in present if _to_number(v) is not None) / len(present)
            if 0.5 <= share < 1:
                findings.append({"severity": "warning", "kind": "mixed_types", "column": name_,
                                 "message": f"'{name_}' is {share:.0%} numeric but contains non-numeric entries; cleaning needed before numeric analysis."})
        columns.append(entry)

    # pairwise Pearson correlations (complete cases, >=3 observations, non-constant)
    correlations: list[dict] = []
    keys = list(numeric_cols)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            pairs = [(a, b) for a, b in zip(numeric_cols[keys[i]], numeric_cols[keys[j]]) if a is not None and b is not None]
            if len(pairs) < 3:
                continue
            xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
            if len(set(xs)) < 2 or len(set(ys)) < 2:
                continue
            try:
                r = statistics.correlation(xs, ys)
            except statistics.StatisticsError:
                continue
            correlations.append({"x": keys[i], "y": keys[j], "pearson_r": round(r, 4), "n": len(pairs)})
    correlations.sort(key=lambda c: -abs(c["pearson_r"]))
    correlations = correlations[:15]
    for c in correlations:
        if abs(c["pearson_r"]) >= 0.8:
            findings.append({"severity": "info", "kind": "strong_correlation", "column": None,
                             "message": f"'{c['x']}' and '{c['y']}' are strongly correlated (r={c['pearson_r']}, n={c['n']}). Correlation does not imply causation."})

    preview = [{names[i]: ("" if r[i] is None else (r[i].isoformat() if isinstance(r[i], (date, datetime)) else r[i]))
                for i in range(ncols)} for r in rows[:PREVIEW_ROWS]]
    return {
        "filename": filename, "rows": len(rows), "columns_count": ncols, "duplicate_rows": duplicates,
        "columns": columns, "correlations": correlations, "charts": charts[:12], "findings": findings,
        "preview": preview, "warnings": warnings,
        "method": "Computed deterministically from the uploaded file. No AI model produced these numbers.",
    }


# --------------------------------------------------------------------------- export

def _safe_cell(v: Any) -> Any:
    """Neutralise spreadsheet formula injection (CSV injection)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def profile_to_csv(result: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["column", "type", "count", "missing", "missing_pct", "unique", "min", "max", "mean", "median", "stdev", "outliers_iqr"])
    for c in result["columns"]:
        s = c.get("stats") or {}
        w.writerow([_safe_cell(x) for x in (c["name"], c["type"], c["count"], c["missing"], c["missing_pct"], c["unique"],
                                            s.get("min"), s.get("max"), s.get("mean"), s.get("median"), s.get("stdev"),
                                            s.get("outliers_iqr"))])
    return out.getvalue()
