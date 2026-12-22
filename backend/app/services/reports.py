"""Report files (phase 4): Excel and PDF built only from computed results.

- Excel: cells that a spreadsheet would read as a formula (=, +, -, @, tab, CR) are written as
  text with a leading apostrophe (CSV/formula injection, OWASP). Numbers stay numbers.
- PDF: every page carries the classification of the data it contains and who generated it.
  Charts follow the data-viz rules: one series per chart, one axis, thin marks, a dashed
  reference line for targets, axis + direct labels in place of hover (static medium).
- Nothing here interprets or recommends: figures are what the engine computed. AI commentary
  will only be added when a provider is configured and authorized.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF, FontFace
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.core.config import get_settings
from app.schemas.analytics import QueryResult

CLASSIFICATION_LABEL = {"publico": "Público", "interno": "Interno", "confidencial": "Confidencial",
                        "restringido": "Restringido"}
CLASSIFICATION_ORDER = ("publico", "interno", "confidencial", "restringido")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

# Data-viz reference palette, light surface (static medium: one mode).
SERIES = (37, 125, 224)        # #257de0 slot 1
INK = (25, 25, 25)             # #191919 primary ink
INK_2 = (102, 102, 102)        # #666666 secondary ink
GRID = (231, 231, 231)         # #e7e7e7 hairline grid
AXIS = (194, 194, 194)         # #c2c2c2 baseline
GOOD = (0, 108, 16)            # #006c10 success text
CRITICAL = (220, 60, 61)       # #dc3c3d


@dataclass
class ReportMeta:
    title: str
    organization: str
    generated_by: str
    classification: str
    source: str
    details: list[str]


def highest_classification(values: list[str]) -> str:
    return max(values, key=CLASSIFICATION_ORDER.index) if values else "interno"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def fmt_number(v: float | int | None, unit: str | None = None) -> str:
    if v is None:
        return "—"
    if isinstance(v, float) and not v.is_integer():
        s = f"{v:,.2f}"
    else:
        s = f"{int(v):,}"
    s = s.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")  # 1.234.567,89 (es-CO)
    return f"{s} {unit}".strip() if unit else s


def _compact(v: float) -> str:
    """1.050.000 -> '1,05 M'; 2.000.000 -> '2 M' (up to two decimals, no trailing zeros)."""
    a = abs(v)
    for div, suffix in ((1e9, " mil M"), (1e6, " M"), (1e3, " mil")):
        if a >= div:
            return _trim(fmt_number(round(v / div, 2))) + suffix
    return _trim(fmt_number(round(v, 2) if not float(v).is_integer() else int(v)))


def _trim(s: str) -> str:
    return s.rstrip("0").rstrip(",") if "," in s else s


# ---------------------------------------------------------------- Excel

def safe_cell(v):
    if isinstance(v, str) and v.startswith(FORMULA_PREFIXES):
        return "'" + v
    return v


def to_xlsx(result: QueryResult, meta: ReportMeta) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Datos"
    bold = Font(bold=True)
    ws.append([safe_cell(c.label) for c in result.columns])
    for cell in ws[1]:
        cell.font = bold
    for row in result.rows:
        ws.append([safe_cell(v) for v in row])
    for i, col in enumerate(result.columns, start=1):
        width = max([len(str(col.label))] + [len(str(r[i - 1])) for r in result.rows[:200]]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 10), 60)
    ws.freeze_panes = "A2"

    info = wb.create_sheet("Información")
    rows = [("Informe", meta.title), ("Organización", meta.organization),
            ("Clasificación", CLASSIFICATION_LABEL.get(meta.classification, meta.classification)),
            ("Fuente", meta.source), ("Generado por", meta.generated_by), ("Fecha", _now())]
    rows += [("Condición", d) for d in meta.details]
    if result.truncated:
        rows.append(("Aviso", "El resultado se recortó al límite de filas de la consulta."))
    rows.append(("Origen de las cifras", "Calculadas por CORPUS AI directamente de los datos de la fuente."))
    for k, v in rows:
        info.append([k, safe_cell(v)])
        info.cell(row=info.max_row, column=1).font = bold
    info.column_dimensions["A"].width = 22
    info.column_dimensions["B"].width = 80
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PDF

class _Pdf(FPDF):
    def __init__(self, meta: ReportMeta):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.meta = meta
        self.unicode = False
        fonts = get_settings().pdf_font_dir
        regular, bold = Path(fonts) / "arial.ttf", Path(fonts) / "arialbd.ttf"
        if regular.exists() and bold.exists():
            self.add_font("Sans", "", str(regular))
            self.add_font("Sans", "B", str(bold))
            self.family = "Sans"
            self.unicode = True
        else:
            self.family = "Helvetica"
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(15, 15, 15)

    def multi_cell(self, *args, **kwargs):
        # Paragraph semantics: always continue on the next line at the left margin.
        kwargs.setdefault("new_x", "LMARGIN")
        kwargs.setdefault("new_y", "NEXT")
        return super().multi_cell(*args, **kwargs)

    def t(self, s: object) -> str:
        s = "" if s is None else str(s)
        return s if self.unicode else s.encode("latin-1", "replace").decode("latin-1")

    def header(self):
        self.set_font(self.family, "B", 8)
        self.set_text_color(*INK_2)
        label = CLASSIFICATION_LABEL.get(self.meta.classification, self.meta.classification).upper()
        self.cell(0, 5, self.t(f"{self.meta.organization}  ·  CLASIFICACIÓN: {label}"), align="L")
        self.ln(8)

    def footer(self):
        self.set_y(-12)
        self.set_font(self.family, "", 7)
        self.set_text_color(*INK_2)
        self.cell(0, 5, self.t(f"Generado por {self.meta.generated_by} · {_now()} · CORPUS AI"), align="L")
        self.cell(0, 5, self.t(f"Página {self.page_no()}/{{nb}}"), align="R")

    def title_block(self, subtitle: str | None = None):
        self.set_font(self.family, "B", 16)
        self.set_text_color(*INK)
        self.multi_cell(0, 8, self.t(self.meta.title))
        self.set_font(self.family, "", 9)
        self.set_text_color(*INK_2)
        self.multi_cell(0, 5, self.t(f"Fuente: {self.meta.source}"))
        for d in self.meta.details:
            self.multi_cell(0, 5, self.t(d))
        if subtitle:
            self.multi_cell(0, 5, self.t(subtitle))
        self.ln(3)


def _bar_chart(pdf: _Pdf, labels: list[str], values: list[float | None], x: float, y: float, w: float, h: float,
               title: str):
    """Columns from a zero baseline, <= ~6 mm wide, value on the cap of the largest and the last."""
    _axes_and_title(pdf, values, x, y, w, h, title)
    lo, hi = _range(values)
    n = len(values)
    band = w / max(n, 1)
    bw = min(6.0, band * 0.6)
    zero_y = _y(0, lo, hi, y, h)
    pdf.set_fill_color(*SERIES)
    top_i = max(range(n), key=lambda i: values[i] or float("-inf")) if n else None
    for i, v in enumerate(values):
        if v is None:
            continue
        cx = x + band * i + band / 2
        vy = _y(v, lo, hi, y, h)
        top, height = min(vy, zero_y), abs(zero_y - vy)
        if height > 0:
            pdf.rect(cx - bw / 2, top, bw, height, style="F")
        if i in (top_i, n - 1):
            pdf.set_font(pdf.family, "", 6.5)
            pdf.set_text_color(*INK)
            pdf.set_xy(cx - 12, top - 4.2 if v >= 0 else top + height + 0.5)
            pdf.cell(24, 4, pdf.t(_compact(v)), align="C")
    _x_labels(pdf, labels, x, y + h, band)


def _line_chart(pdf: _Pdf, labels: list[str], values: list[float | None], x: float, y: float, w: float, h: float,
                title: str, target: float | None = None):
    _axes_and_title(pdf, values + ([target] if target is not None else []), x, y, w, h, title)
    lo, hi = _range(values + ([target] if target is not None else []))
    n = len(values)
    step = w / max(n - 1, 1)
    if target is not None:
        ty = _y(target, lo, hi, y, h)
        pdf.set_draw_color(*INK_2)
        pdf.set_line_width(0.4)
        pdf.set_dash_pattern(dash=1.5, gap=1)
        pdf.line(x, ty, x + w, ty)
        pdf.set_dash_pattern()
        # Name and number at the start of the line, clear of the series end label on the right.
        pdf.set_font(pdf.family, "", 6.5)
        pdf.set_text_color(*INK_2)
        pdf.set_xy(x + 1, ty - 4)
        pdf.cell(40, 4, pdf.t(f"Meta {_compact(target)}"), align="L")
    pts = [(x + step * i if n > 1 else x + w / 2, _y(v, lo, hi, y, h)) for i, v in enumerate(values) if v is not None]
    pdf.set_draw_color(*SERIES)
    pdf.set_line_width(0.55)
    if len(pts) > 1:
        pdf.polyline(pts)
    if pts:
        ex, ey = pts[-1]
        pdf.set_fill_color(255, 255, 255)
        pdf.ellipse(ex - 1.6, ey - 1.6, 3.2, 3.2, style="F")  # 2px-ish surface ring
        pdf.set_fill_color(*SERIES)
        pdf.ellipse(ex - 1.1, ey - 1.1, 2.2, 2.2, style="F")
        last = next(v for v in reversed(values) if v is not None)
        pdf.set_font(pdf.family, "B", 7)
        pdf.set_text_color(*INK)
        pdf.set_xy(ex - 30, ey - 6)
        pdf.cell(30, 4, pdf.t(_compact(last)), align="R")
    _x_labels(pdf, labels, x - step / 2, y + h, step)


def _nice_step(span: float, ticks: int = 4) -> float:
    raw = span / ticks
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _range(values: list[float | None]) -> tuple[float, float]:
    """Axis from zero (or below, for negatives) to a round number: ticks read 0 / 2 M / 4 M ..."""
    vals = [v for v in values if v is not None] or [0.0]
    lo, hi = min(min(vals), 0.0), max(max(vals), 0.0)
    if hi == lo:
        hi = lo + 1
    step = _nice_step(hi - lo)
    return math.floor(lo / step) * step, math.ceil(hi / step) * step


def _ticks(lo: float, hi: float) -> list[float]:
    step = _nice_step(hi - lo)
    n = round((hi - lo) / step)
    return [lo + step * k for k in range(n + 1)]


def _y(v: float, lo: float, hi: float, y: float, h: float) -> float:
    return y + h - (v - lo) / (hi - lo) * h


def _axes_and_title(pdf: _Pdf, values, x, y, w, h, title):
    pdf.set_font(pdf.family, "B", 9)
    pdf.set_text_color(*INK)
    pdf.set_xy(x - 14, y - 11)
    pdf.cell(w + 14, 5, pdf.t(title))
    lo, hi = _range(values)
    pdf.set_line_width(0.2)
    for v in _ticks(lo, hi):
        yy = _y(v, lo, hi, y, h)
        pdf.set_draw_color(*(AXIS if v == 0 else GRID))
        pdf.line(x, yy, x + w, yy)
        pdf.set_font(pdf.family, "", 6)
        pdf.set_text_color(*INK_2)
        pdf.set_xy(x - 15, yy - 2)
        pdf.cell(14, 4, pdf.t(_compact(v)), align="R")
    if lo < 0:
        pdf.set_draw_color(*AXIS)
        zy = _y(0, lo, hi, y, h)
        pdf.line(x, zy, x + w, zy)


def _x_labels(pdf: _Pdf, labels: list[str], x0: float, y: float, band: float):
    n = len(labels)
    every = max(1, -(-n * 14 // 170))  # keep roughly one label per 14 mm
    pdf.set_font(pdf.family, "", 6)
    pdf.set_text_color(*INK_2)
    for i, lab in enumerate(labels):
        if i % every and i != n - 1:
            continue
        pdf.set_xy(x0 + band * i, y + 1)
        pdf.cell(band if band > 14 else 14, 4, pdf.t(str(lab)[:14]), align="C" if band > 14 else "L")


def _table(pdf: _Pdf, result: QueryResult, max_rows: int = 500):
    headers = [c.label for c in result.columns]
    numeric = [c.kind == "measure" and c.type == "number" for c in result.columns]
    pdf.set_font(pdf.family, "", 7.5)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*GRID)
    pdf.set_line_width(0.2)
    pdf.set_fill_color(255, 255, 255)
    heading = FontFace(emphasis="BOLD", color=INK_2, fill_color=(255, 255, 255))
    with pdf.table(text_align=tuple("RIGHT" if n else "LEFT" for n in numeric), line_height=4.6,
                   first_row_as_headings=True, headings_style=heading, borders_layout="HORIZONTAL_LINES",
                   cell_fill_mode="NONE") as table:
        table.row([pdf.t(hd) for hd in headers])
        for r in result.rows[:max_rows]:
            table.row([pdf.t(fmt_number(v) if numeric[i] and isinstance(v, (int, float)) else ("—" if v is None else v))
                       for i, v in enumerate(r)])
    if len(result.rows) > max_rows or result.truncated:
        pdf.set_font(pdf.family, "", 7)
        pdf.set_text_color(*INK_2)
        pdf.multi_cell(0, 4, pdf.t("El resultado tiene más filas de las que se muestran; el archivo Excel las "
                                   "contiene todas hasta el límite de la consulta."))


def _charts_for(pdf: _Pdf, result: QueryResult, chart: str):
    """Small multiples: one chart per measure (never two scales on one axis); 1 grouping only."""
    groups = [c for c in result.columns if c.kind == "group"]
    if chart == "table" or len(groups) != 1 or not result.rows:
        return
    labels = [("(vacío)" if r[0] is None else str(r[0])) for r in result.rows[:60]]
    for mi, col in enumerate(c for c in result.columns if c.kind == "measure"):
        if col.type != "number":
            continue
        idx = len(groups) + mi
        values = [None if r[idx] is None else float(r[idx]) for r in result.rows[:60]]
        if pdf.get_y() > 200:
            pdf.add_page()
        y = pdf.get_y() + 13
        draw = _line_chart if chart == "line" else _bar_chart
        draw(pdf, labels, values, 30, y, 165, 55, col.label)
        pdf.set_y(y + 55 + 9)
    if len(result.rows) > 60:
        pdf.set_font(pdf.family, "", 7)
        pdf.set_text_color(*INK_2)
        pdf.multi_cell(0, 4, pdf.t("El gráfico muestra las primeras 60 filas; la tabla las incluye todas."))


def to_pdf(result: QueryResult, meta: ReportMeta, chart: str) -> bytes:
    pdf = _Pdf(meta)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.title_block()
    _charts_for(pdf, result, chart)
    pdf.ln(2)
    _table(pdf, result)
    _closing_note(pdf)
    return bytes(pdf.output())


def _closing_note(pdf: _Pdf):
    pdf.ln(4)
    pdf.set_font(pdf.family, "", 7)
    pdf.set_text_color(*INK_2)
    pdf.multi_cell(0, 4, pdf.t("Cifras calculadas por CORPUS AI directamente de los datos de la fuente, con los "
                               "permisos de quien generó el informe. No contiene interpretaciones ni "
                               "recomendaciones generadas por IA."))


@dataclass
class IndicatorBlock:
    name: str
    source: str
    unit: str | None
    granularity: str
    periods: list[str]
    values: list[float | None]
    latest_period: str | None
    latest: float | None
    previous: float | None
    change_pct: float | None
    partial: bool
    trend: str | None
    trend_pct: float | None
    target: float | None
    target_status: str | None
    direction: str
    anomalies: list[str]


GRAN = {"day": "día", "week": "semana", "month": "mes", "quarter": "trimestre", "year": "año"}
TREND = {"up": "al alza", "down": "a la baja", "flat": "estable"}


def executive_pdf(blocks: list[IndicatorBlock], meta: ReportMeta) -> bytes:
    pdf = _Pdf(meta)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.title_block(f"{len(blocks)} indicador(es)")
    if not blocks:
        pdf.set_font(pdf.family, "", 10)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 6, pdf.t("No hay indicadores visibles para este usuario. Cree indicadores en "
                                   "Análisis › Indicadores."))
    for b in blocks:
        if pdf.get_y() > 190:
            pdf.add_page()
        _indicator_block(pdf, b)
    _closing_note(pdf)
    return bytes(pdf.output())


def _indicator_block(pdf: _Pdf, b: IndicatorBlock):
    pdf.set_font(pdf.family, "B", 11)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 6, pdf.t(b.name))
    pdf.set_font(pdf.family, "", 8)
    pdf.set_text_color(*INK_2)
    pdf.multi_cell(0, 4.5, pdf.t(f"{b.source} · por {GRAN.get(b.granularity, b.granularity)}"))
    pdf.set_font(pdf.family, "B", 18)
    pdf.set_text_color(*INK)
    pdf.cell(0, 9, pdf.t(fmt_number(b.latest, b.unit)), new_x="LMARGIN", new_y="NEXT")
    facts = []
    if b.latest_period:
        facts.append(f"Periodo {b.latest_period}" + (" (en curso, incompleto)" if b.partial else ""))
    if b.change_pct is not None:
        sign = "+" if b.change_pct > 0 else ""
        facts.append(f"{sign}{fmt_number(b.change_pct)} % frente al periodo anterior ({fmt_number(b.previous, b.unit)})")
    if b.target is not None:
        state = "cumplida" if b.target_status == "met" else "no cumplida"
        sense = "mínimo" if b.direction == "up" else "máximo"
        facts.append(f"Meta ({sense}) {fmt_number(b.target, b.unit)}: {state}")
    if b.trend:
        facts.append(f"Tendencia {TREND[b.trend]} ({fmt_number(b.trend_pct)} % por periodo, últimos periodos completos)")
    facts.append(f"Valores atípicos: {', '.join(b.anomalies)}" if b.anomalies else "Sin valores atípicos detectados")
    pdf.set_font(pdf.family, "", 8.5)
    for f in facts:
        color = INK
        if f.startswith("Meta"):
            color = GOOD if b.target_status == "met" else CRITICAL
        pdf.set_text_color(*color)
        pdf.multi_cell(0, 4.6, pdf.t(f"• {f}"))
    if len(b.values) >= 2:
        y = pdf.get_y() + 12
        _line_chart(pdf, b.periods[-24:], b.values[-24:], 30, y, 165, 38, "Evolución (últimos 24 periodos)",
                    target=b.target)
        pdf.set_y(y + 38 + 8)
    pdf.ln(3)
    pdf.set_draw_color(*GRID)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.ln(4)
