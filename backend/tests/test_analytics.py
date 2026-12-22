"""Phase 4: datasets, the validated read-only query engine, indicators and reports."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.models import AuditLog, Department
from app.services import analytics, datasets
from tests.conftest import login, make_org, make_user, new_client

# Monthly sales (two cities). June is an outlier on purpose: 5 000 vs ~1 000.
MONTHS = ["2025-01", "2025-02", "2025-03", "2025-04", "2025-05", "2025-06", "2025-07", "2025-08"]
BOGOTA = [600, 620, 590, 610, 605, 4500, 615, 630]
MEDELLIN = [400, 410, 395, 405, 398, 500, 402, 420]


def _csv_spanish() -> bytes:
    """Semicolon-separated, Windows-1252, dd/mm/yyyy dates and 1.234,56 numbers: what Excel in
    Spanish saves by default."""
    lines = ["Fecha;Ciudad;Vendedor;Valor venta;Unidades"]
    for m, b, md in zip(MONTHS, BOGOTA, MEDELLIN, strict=True):
        y, mo = m.split("-")
        lines.append(f"15/{mo}/{y};Bogotá;Ana;{b * 1000:,.2f};3".replace(",", "X").replace(".", ",").replace("X", "."))
        lines.append(f"20/{mo}/{y};Medellín;Luis;{md * 1000:,.2f};2".replace(",", "X").replace(".", ",")
                     .replace("X", "."))
    lines.append("25/08/2025;Cali;=HYPERLINK(\"http://malo\");1.000,00;1")
    return ("\r\n".join(lines) + "\r\n").encode("cp1252")


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200
    return c


def _setup(db):
    a = make_org(db, "empresa-a")
    ventas, legal = Department(organization_id=a.id, name="Ventas"), Department(organization_id=a.id, name="Legal")
    db.add_all([ventas, legal])
    db.commit()
    owner = make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner")
    admin = make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin")
    m1 = make_user(db, a, "ana@a.co", ["member"], full_name="Ana Ventas")
    m2 = make_user(db, a, "luis@a.co", ["member"], full_name="Luis Legal")
    m1.department_id, m2.department_id = ventas.id, legal.id
    db.commit()
    b = make_org(db, "empresa-b")
    make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner")
    return {"a": a, "ventas": ventas, "legal": legal, "owner": owner, "admin": admin, "m1": m1, "m2": m2}


def upload(c, name, data, **form):
    return c.post("/api/analytics/datasets", files={"file": (name, data, "application/octet-stream")},
                  data={k: v for k, v in form.items() if v is not None})


def _ventas(c, **form):
    r = upload(c, "ventas.csv", _csv_spanish(), title="Ventas 2025", **form)
    assert r.status_code == 201, r.text
    return r.json()


def query(c, ds_id, spec):
    return c.post(f"/api/analytics/datasets/{ds_id}/query", json=spec)


# ---------------------------------------------------------------- intake

def test_spanish_csv_types_are_inferred(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c)
    types = {col["name"]: col["type"] for col in ds["columns"]}
    assert types == {"Fecha": "date", "Ciudad": "text", "Vendedor": "text", "Valor venta": "number",
                     "Unidades": "number"}
    assert ds["row_count"] == 17 and ds["file_type"] == "csv"
    rows = c.get(f"/api/analytics/datasets/{ds['id']}/preview").json()["rows"]
    assert rows[0] == {"c0": "2025-01-15", "c1": "Bogotá", "c2": "Ana", "c3": 600000, "c4": 3}
    assert rows[-1]["c2"] == '=HYPERLINK("http://malo")'  # stored as plain text, never evaluated


@pytest.mark.parametrize(("raw", "dec", "expected"), [
    ("1.234.567,89", ",", 1234567.89), ("1,234,567.89", ".", 1234567.89), ("1.234", ",", 1234),
    ("$ 2.500,5", ",", 2500.5), ("(1.000)", ",", -1000), ("12,5", ",", 12.5), ("-3.75", ".", -3.75),
])
def test_number_formats(raw, dec, expected):
    stripped = datasets._strip_number(raw)
    assert datasets._decimal_separator([stripped]) == dec
    assert float(datasets._parse_number(raw, dec)) == expected


def test_dates_and_mixed_columns():
    cols, recs = datasets.infer([["Día", "Código", "Nota"], ["31/12/2025", "00123", "ok"], ["2026-01-05", "A-9", "x"]])
    assert [c.type for c in cols] == ["date", "text", "text"]
    assert recs[0] == {"c0": "2025-12-31", "c1": "00123", "c2": "ok"}
    cols, _ = datasets.infer([["Fecha"], ["12/31/2025"], ["01/15/2026"]])  # month-first detected
    assert cols[0].type == "date" and cols[0].month_first


def _xlsx(rows, formula=False) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    if formula:
        ws["C2"] = "=A2*1000"  # no cached value: must not be evaluated
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_is_read_without_evaluating_formulas(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    data = _xlsx([["Fecha", "Valor", "Calculado"], [date(2025, 1, 1), 10, None], [date(2025, 2, 1), 20.5, 7]],
                 formula=True)
    r = upload(c, "libro.xlsx", data)
    assert r.status_code == 201, r.text
    ds = r.json()
    assert [col["type"] for col in ds["columns"]] == ["date", "number", "number"]
    rows = c.get(f"/api/analytics/datasets/{ds['id']}/preview").json()["rows"]
    assert rows[0] == {"c0": "2025-01-01", "c1": 10}  # formula cell left empty, never computed
    assert rows[1]["c2"] == 7


def test_unsafe_or_wrong_files_are_rejected(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    good = _xlsx([["a"], [1]])
    # macro-enabled workbook renamed to .xlsx
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(good)) as src, zipfile.ZipFile(buf, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item))
        dst.writestr("xl/vbaProject.bin", b"\x00macro")
    assert upload(c, "macros.xlsx", buf.getvalue()).json()["error"]["code"] == "macros_not_allowed"
    assert upload(c, "viejo.xls", b"\xd0\xcf\x11\xe0legacy").json()["error"]["code"] == "unsupported_type"
    assert upload(c, "datos.csv", good).json()["error"]["code"] == "type_mismatch"
    assert upload(c, "binario.csv", b"a,b\n\x00\x01,2\n").json()["error"]["code"] == "invalid_text"
    assert upload(c, "solo.csv", b"encabezado\n").json()["error"]["code"] == "empty_file"
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", "<x/>")
        z.writestr("xl/huge.xml", b"0" * (160 * 1_048_576))
    assert upload(c, "bomba.xlsx", bomb.getvalue()).json()["error"]["code"] == "unsafe_file"


# ---------------------------------------------------------------- engine

def test_aggregations_match_the_data(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c)
    r = query(c, ds["id"], {"measures": [{"agg": "sum", "column": "c3"}, {"agg": "count"}],
                            "group_by": [{"column": "c0", "granularity": "month"}],
                            "filters": [{"column": "c1", "op": "in", "value": ["Bogotá", "Medellín"]}]})
    assert r.status_code == 200, r.text
    res = r.json()
    assert [col["label"] for col in res["columns"]] == ["Fecha (mes)", "Suma de Valor venta", "Número de filas"]
    assert [row[0] for row in res["rows"]] == MONTHS  # date groups sorted chronologically
    assert [row[1] for row in res["rows"]] == [(b + m) * 1000 for b, m in zip(BOGOTA, MEDELLIN, strict=True)]
    assert all(row[2] == 2 for row in res["rows"])

    r = query(c, ds["id"], {"measures": [{"agg": "avg", "column": "c3"}, {"agg": "count_distinct", "column": "c1"}],
                            "filters": [{"column": "c0", "op": "between", "value": ["2025-03-01", "2025-04-30"]},
                                        {"column": "c3", "op": "gt", "value": 500000}]})
    assert r.json()["rows"] == [[(590 + 610) * 1000 / 2, 1]]

    r = query(c, ds["id"], {"measures": [{"agg": "sum", "column": "c4"}], "group_by": [{"column": "c1"}],
                            "sort": {"by": "measure", "index": 0, "dir": "desc"}, "limit": 1})
    assert r.json()["rows"] == [["Bogotá", 24]] and r.json()["truncated"] is True

    r = query(c, ds["id"], {"measures": [{"agg": "count"}], "group_by": [{"column": "c0", "granularity": "quarter"}]})
    assert [row[0] for row in r.json()["rows"]] == ["2025-T1", "2025-T2", "2025-T3"]


def test_queries_are_validated_never_sql(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c)
    bad = [
        ({"measures": [{"agg": "sum", "column": "c1"}]}, 422),                       # sum of text
        ({"measures": [{"agg": "count"}], "group_by": [{"column": "c9"}]}, 422),     # unknown column
        ({"measures": [{"agg": "count"}], "group_by": [{"column": "c1", "granularity": "month"}]}, 422),
        ({"measures": [{"agg": "count"}], "filters": [{"column": "c3", "op": "contains", "value": "1"}]}, 422),
        ({"measures": [{"agg": "count"}], "filters": [{"column": "c0", "op": "gt", "value": "ayer"}]}, 422),
        ({"measures": [{"agg": "count"}], "sql": "SELECT * FROM users"}, 422),       # extra fields forbidden
        ({"measures": [{"agg": "count(*)); DROP TABLE users; --"}]}, 422),           # enum only
        ({"measures": [{"agg": "count"}], "group_by": [{"column": "c0\") OR 1=1 --"}]}, 422),
        ({"measures": [{"agg": "count"}], "limit": 100000}, 422),
    ]
    for spec, status in bad:
        r = query(c, ds["id"], spec)
        assert r.status_code == status, (spec, r.text)
    # Hostile text in a value is just a value (bound parameter): it matches nothing.
    r = query(c, ds["id"], {"measures": [{"agg": "count"}],
                            "filters": [{"column": "c1", "op": "eq", "value": "x' OR '1'='1"}]})
    assert r.status_code == 200 and r.json()["rows"] == [[0]]
    r = query(c, ds["id"], {"measures": [{"agg": "count"}],
                            "filters": [{"column": "c2", "op": "contains", "value": "%"}]})
    assert r.json()["rows"] == [[0]]  # LIKE wildcards are escaped


def test_engine_runs_read_only_with_the_reader_account():
    engine = analytics.get_reader_engine()
    assert engine.url.username == "corpus_reader"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT @@session.transaction_read_only")).scalar() == 1
        assert conn.execute(text("SELECT @@session.max_execution_time")).scalar() == 10000
        with pytest.raises(DBAPIError):
            conn.execute(text("DELETE FROM datasets"))
        conn.rollback()


# ---------------------------------------------------------------- access

def test_dataset_visibility_and_isolation(app, db):
    s = _setup(db)
    ana, luis = _as(app, "ana@a.co"), _as(app, "luis@a.co")
    dep = _ventas(ana, visibility="department", department_id=s["ventas"].id, classification="confidencial")
    priv = upload(ana, "p.csv", b"x,y\n1,2\n", visibility="private").json()
    spec = {"measures": [{"agg": "count"}]}
    assert query(luis, dep["id"], spec).status_code == 404
    assert query(luis, priv["id"], spec).status_code == 404
    assert luis.get(f"/api/analytics/datasets/{dep['id']}/download").status_code == 404
    assert {d["id"] for d in luis.get("/api/analytics/datasets").json()} == set()
    other = _as(app, "owner@b.co")
    assert query(other, dep["id"], spec).status_code == 404
    assert other.post(f"/api/analytics/datasets/{dep['id']}/export",
                      json={"title": "x", "spec": spec, "format": "xlsx"}).status_code == 404
    # members cannot edit someone else's data; the admin (datasets:manage) can
    org_ds = _ventas(ana)
    assert luis.patch(f"/api/analytics/datasets/{org_ds['id']}", json={"title": "Mío"}).status_code == 403
    assert luis.delete(f"/api/analytics/datasets/{org_ds['id']}").status_code == 403
    admin = _as(app, "admin@a.co")
    r = admin.patch(f"/api/analytics/datasets/{org_ds['id']}", json={"column_names": {"c3": "Venta (COP)"}})
    assert r.status_code == 200 and r.json()["columns"][3]["name"] == "Venta (COP)"
    db.rollback()
    assert db.scalar(select(AuditLog).where(AuditLog.action == "datasets.update", AuditLog.outcome == "denied"))


def test_saved_analyses_follow_dataset_access(app, db):
    s = _setup(db)
    ana, luis = _as(app, "ana@a.co"), _as(app, "luis@a.co")
    ds = _ventas(ana)
    spec = {"measures": [{"agg": "sum", "column": "c3"}], "group_by": [{"column": "c1"}]}
    private = ana.post("/api/analytics/analyses", json={"dataset_id": ds["id"], "name": "Mío", "spec": spec}).json()
    shared = ana.post("/api/analytics/analyses", json={"dataset_id": ds["id"], "name": "Por ciudad", "spec": spec,
                                                       "chart": "bar", "shared": True}).json()
    assert {a["id"] for a in luis.get("/api/analytics/analyses").json()} == {shared["id"]}
    assert luis.get(f"/api/analytics/analyses/{private['id']}").status_code == 404
    assert luis.patch(f"/api/analytics/analyses/{shared['id']}", json={"name": "x"}).status_code == 403
    bad = ana.post("/api/analytics/analyses", json={"dataset_id": ds["id"], "name": "x",
                                                    "spec": {"measures": [{"agg": "sum", "column": "c1"}]}})
    assert bad.status_code == 422
    # restricting the dataset hides what was built on it
    ana.patch(f"/api/analytics/datasets/{ds['id']}", json={"visibility": "department",
                                                          "department_id": s["ventas"].id})
    assert luis.get(f"/api/analytics/analyses/{shared['id']}").status_code == 404
    assert luis.get("/api/analytics/analyses").json() == []


# ---------------------------------------------------------------- indicators

def test_indicator_statistics_are_computed_from_data(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c)
    r = c.post("/api/analytics/indicators", json={"dataset_id": ds["id"], "name": "Ventas mensuales", "agg": "sum",
                                                  "value_column": "c3", "date_column": "c0", "granularity": "month",
                                                  "target": 1000000, "direction": "up", "unit": "COP"})
    assert r.status_code == 201, r.text
    ind = r.json()
    totals = [(b + m) * 1000 for b, m in zip(BOGOTA, MEDELLIN, strict=True)]
    totals[-1] += 1000  # the Cali row in August ("1.000,00")
    assert [p["value"] for p in ind["series"]] == totals
    assert [p["period"] for p in ind["series"] if p["anomaly"]] == ["2025-06"]
    assert ind["latest"]["period"] == "2025-08" and ind["partial_period"] is False
    assert ind["change_pct"] == round((totals[-1] - totals[-2]) / totals[-2] * 100, 2)
    assert ind["target_status"] == "met" and ind["anomalies"] == 1
    bad = c.post("/api/analytics/indicators", json={"dataset_id": ds["id"], "name": "x", "agg": "sum",
                                                    "value_column": "c3", "date_column": "c1"})
    assert bad.status_code == 422  # needs a date column


def test_trend_and_partial_period_helpers():
    pts = [("2026-09", 100.0), ("2026-10", 110.0), ("2026-11", 121.0), ("2026-12", 5.0)]
    st = analytics.indicator_stats(pts, "month", 50.0, "down", today=date(2026, 12, 22))
    assert st.partial_period is True                 # December 2026 is still running
    assert st.trend == "up" and st.trend_pct > 0     # computed on complete periods only
    assert st.target_status == "met"                 # 5 <= 50 with "lower is better"
    assert analytics.current_period("week", date(2026, 12, 22)) == "2026-S52"


# ---------------------------------------------------------------- reports

def test_excel_export_neutralizes_formulas(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c, classification="confidencial")
    spec = {"measures": [{"agg": "count"}], "group_by": [{"column": "c2"}]}
    r = c.post(f"/api/analytics/datasets/{ds['id']}/export", json={"title": "Vendedores", "spec": spec,
                                                                    "format": "xlsx"})
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    values = [row[0].value for row in wb["Datos"].iter_rows(min_row=2)]
    assert "'=HYPERLINK(\"http://malo\")" in values
    assert all(cell.data_type != "f" for row in wb["Datos"].iter_rows() for cell in row)
    info = {row[0].value: row[1].value for row in wb["Información"].iter_rows()}
    assert info["Clasificación"] == "Confidencial" and info["Generado por"] == "Ana Ventas"


def test_pdf_reports_carry_classification(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c, classification="confidencial")
    spec = {"measures": [{"agg": "sum", "column": "c3"}], "group_by": [{"column": "c0", "granularity": "month"}]}
    saved = c.post("/api/analytics/analyses", json={"dataset_id": ds["id"], "name": "Ventas por mes", "spec": spec,
                                                    "chart": "line"}).json()
    r = c.get(f"/api/analytics/analyses/{saved['id']}/export", params={"format": "pdf"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    pdf_text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    assert "CONFIDENCIAL" in pdf_text and "Ventas por mes" in pdf_text and "2025-08" in pdf_text

    c.post("/api/analytics/indicators", json={"dataset_id": ds["id"], "name": "Ventas mensuales", "agg": "sum",
                                              "value_column": "c3", "date_column": "c0", "shared": True})
    r = c.get("/api/analytics/reports/executive")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    pdf_text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    assert "Ventas mensuales" in pdf_text and "2025-06" in pdf_text  # anomalous period listed
    db.rollback()
    exports = db.scalars(select(AuditLog).where(AuditLog.action == "reports.export")).all()
    assert len(exports) == 2
    queries = db.scalars(select(AuditLog).where(AuditLog.action.in_(["analytics.query", "reports.export"]))).all()
    assert all("600000" not in str(a.details) and "Bogot" not in str(a.details) for a in queries)


def test_app_never_processes_images_with_pillow():
    """Guard for the accepted Pillow advisory (GHSA-rr9w-vmjp-9cg9): Pillow is only an fpdf2 dependency.
    The app must not open user images or use ImageMath; if that changes, the risk must be re-assessed."""
    import pathlib
    import re
    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    offenders = [str(p) for p in app_dir.rglob("*.py")
                 if re.search(r"\bPIL\b|ImageMath|\.image\(", p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_query_rate_limit(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    ds = _ventas(c)
    codes = [query(c, ds["id"], {"measures": [{"agg": "count"}]}).status_code for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429
