import io
import math
import zipfile

import pytest

from app.services import data_analysis as da


def csv_bytes(text: str) -> bytes:
    return text.encode("utf-8")


def col(result, name):
    return next(c for c in result["columns"] if c["name"] == name)


def test_numeric_statistics_match_hand_computation():
    r = da.analyze_bytes("t.csv", csv_bytes("x\n1\n2\n3\n4\n5\n"))
    s = col(r, "x")["stats"]
    assert (s["min"], s["max"], s["mean"], s["median"], s["q1"], s["q3"]) == (1, 5, 3, 3, 2, 4)
    assert s["stdev"] == pytest.approx(math.sqrt(2.5))
    assert r["rows"] == 5 and col(r, "x")["type"] == "numeric"


def test_perfect_correlation_and_ordering():
    r = da.analyze_bytes("t.csv", csv_bytes("x,y,z\n1,2,5\n2,4,1\n3,6,4\n4,8,2\n"))
    top = r["correlations"][0]
    assert {top["x"], top["y"]} == {"x", "y"} and top["pearson_r"] == 1.0 and top["n"] == 4
    assert any(f["kind"] == "strong_correlation" for f in r["findings"])


def test_missing_duplicates_constant_and_whitespace_are_reported():
    text = "name,score,flag\nann,1,k\nann,1,k\n bob ,,k\ncarl,NA,k\n,3,k\n"
    r = da.analyze_bytes("t.csv", csv_bytes(text))
    kinds = {(f["kind"], f["column"]) for f in r["findings"]}
    assert ("duplicate_rows", None) in kinds and r["duplicate_rows"] == 1
    assert col(r, "score")["missing"] == 2 and col(r, "score")["missing_pct"] == 40.0
    assert ("high_missing", "score") in kinds
    assert ("constant_column", "flag") in kinds
    assert ("whitespace", "name") in kinds


def test_mixed_type_column_is_flagged_not_silently_numeric():
    r = da.analyze_bytes("t.csv", csv_bytes("v\n1\n2\n3\nabc\n"))
    assert col(r, "v")["type"] == "text"
    assert any(f["kind"] == "mixed_types" for f in r["findings"])


def test_outliers_detected_with_iqr():
    r = da.analyze_bytes("t.csv", csv_bytes("v\n" + "\n".join(map(str, [10, 11, 12, 11, 10, 12, 11, 1000])) + "\n"))
    assert col(r, "v")["stats"]["outliers_iqr"] == 1


def test_dates_and_histogram_totals():
    r = da.analyze_bytes("t.csv", csv_bytes("d,n\n2024-01-05,1\n2024-03-01,2\n2024-02-10,9\n"))
    assert col(r, "d")["type"] == "date"
    assert col(r, "d")["stats"] == {"min": "2024-01-05T00:00:00", "max": "2024-03-01T00:00:00"}
    hist = next(c for c in r["charts"] if c["column"] == "n")
    assert sum(b["count"] for b in hist["bins"]) == 3


def test_semicolon_delimiter_and_ragged_rows_warned():
    r = da.analyze_bytes("t.csv", csv_bytes("a;b\n1;2\n3\n"))
    assert r["columns_count"] == 2 and any("different number of cells" in w for w in r["warnings"])


def test_latin1_fallback_is_disclosed():
    r = da.analyze_bytes("t.csv", "city\ncaf\xe9\n".encode("latin-1"))
    assert any("Latin-1" in w for w in r["warnings"])


def test_xlsx_ingestion_reads_first_sheet_values():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", "b"]); ws.append([1, 10]); ws.append([2, 20]); ws.append([3, 30])
    wb.create_sheet("other")
    buf = io.BytesIO(); wb.save(buf)
    r = da.analyze_bytes("t.xlsx", buf.getvalue())
    assert r["rows"] == 3 and col(r, "b")["stats"]["mean"] == 20
    assert any("only the first" in w for w in r["warnings"])


@pytest.mark.parametrize("name,data,status", [
    ("t.csv", b"", 422),
    ("t.exe", b"a\n1\n", 415),
    ("t.xls", b"a\n1\n", 415),
    ("t.csv", b"a,b\n", 422),
    ("t.xlsx", b"not a zip", 422),
])
def test_rejections(name, data, status):
    with pytest.raises(da.DataAnalysisError) as e:
        da.analyze_bytes(name, data)
    assert e.value.status == status


def test_limits_reject_instead_of_truncating(monkeypatch):
    monkeypatch.setattr(da, "MAX_ROWS", 3)
    with pytest.raises(da.DataAnalysisError) as e:
        da.analyze_bytes("t.csv", csv_bytes("a\n1\n2\n3\n4\n5\n"))
    assert e.value.status == 413
    monkeypatch.setattr(da, "MAX_BYTES", 5)
    with pytest.raises(da.DataAnalysisError) as e:
        da.analyze_bytes("t.csv", csv_bytes("a\n1\n2\n"))
    assert e.value.status == 413
    monkeypatch.setattr(da, "MAX_COLS", 2)
    monkeypatch.setattr(da, "MAX_BYTES", 10_000)
    with pytest.raises(da.DataAnalysisError):
        da.analyze_bytes("t.csv", csv_bytes("a,b,c\n1,2,3\n"))


def test_xlsx_zip_bomb_guard(monkeypatch):
    import openpyxl
    wb = openpyxl.Workbook(); wb.active.append(["a"]); wb.active.append([1])
    buf = io.BytesIO(); wb.save(buf)
    monkeypatch.setattr(da, "MAX_XLSX_UNCOMPRESSED", 100)
    with pytest.raises(da.DataAnalysisError) as e:
        da.analyze_bytes("t.xlsx", buf.getvalue())
    assert e.value.status == 413


def test_profile_export_neutralises_formula_injection():
    r = da.analyze_bytes("t.csv", csv_bytes("=cmd|' /C calc'!A0,ok\n1,2\n3,4\n"))
    out = da.profile_to_csv(r)
    lines = out.splitlines()
    assert lines[0].startswith("column,type")
    assert lines[1].startswith("'=cmd") or lines[1].startswith('"\'=cmd')
    assert not any(l.startswith("=") for l in lines)


# ------------------------------------------------------------------ API

def test_api_requires_authentication(client):
    r = client.post("/api/v1/data-analysis/analyze", files={"file": ("t.csv", b"a\n1\n", "text/csv")})
    assert r.status_code in (401, 403)


def test_api_analyze_and_export(client, auth_headers):
    headers = auth_headers[0] if isinstance(auth_headers, tuple) else auth_headers
    body = b"x,y\n1,2\n2,4\n3,6\n"
    r = client.post("/api/v1/data-analysis/analyze", files={"file": ("t.csv", body, "text/csv")}, headers=headers)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["rows"] == 3 and j["correlations"][0]["pearson_r"] == 1.0 and "No AI model" in j["method"]
    r = client.post("/api/v1/data-analysis/export-profile", files={"file": ("t.csv", body, "text/csv")}, headers=headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["x-content-type-options"] == "nosniff" and "attachment" in r.headers["content-disposition"]


def test_api_error_codes(client, auth_headers):
    headers = auth_headers[0] if isinstance(auth_headers, tuple) else auth_headers
    r = client.post("/api/v1/data-analysis/analyze", files={"file": ("t.exe", b"x", "application/octet-stream")}, headers=headers)
    assert r.status_code == 415
    r = client.post("/api/v1/data-analysis/analyze", files={"file": ("t.csv", b"", "text/csv")}, headers=headers)
    assert r.status_code == 422
