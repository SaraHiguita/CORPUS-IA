import { useEffect, useState } from 'react'
import { ColumnChart, LineChart } from '../../components/Charts'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, type useApi } from '../../hooks/useApi'
import { api, download } from '../../services/api'
import type {
  Agg, Analysis, Chart, ColumnType, Dataset, FilterOp, Granularity, Measure, QueryFilter, QueryResult, QuerySpec,
} from '../../types/api'
import { AGG_LABEL, formatNumber, formatRelative, GRANULARITY_LABEL, OP_LABEL } from '../../utils/format'

const AGGS_FOR: Record<ColumnType, Agg[]> = {
  number: ['sum', 'avg', 'min', 'max', 'count', 'count_distinct'],
  date: ['min', 'max', 'count', 'count_distinct'],
  text: ['count', 'count_distinct'],
}
const OPS_FOR: Record<ColumnType, FilterOp[]> = {
  number: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'between', 'in', 'empty', 'not_empty'],
  date: ['eq', 'gt', 'gte', 'lt', 'lte', 'between', 'empty', 'not_empty'],
  text: ['eq', 'ne', 'contains', 'in', 'empty', 'not_empty'],
}
const ALL_ROWS = '__rows__'

function defaultSpec(ds: Dataset): { spec: QuerySpec; chart: Chart } {
  const num = ds.columns.find((c) => c.type === 'number')
  const date = ds.columns.find((c) => c.type === 'date')
  const text = ds.columns.find((c) => c.type === 'text')
  const measure: Measure = num ? { agg: 'sum', column: num.key } : { agg: 'count', column: null }
  if (date) return { spec: { measures: [measure], group_by: [{ column: date.key, granularity: 'month' }], filters: [], sort: null, limit: 100 }, chart: 'line' }
  if (text) return { spec: { measures: [measure], group_by: [{ column: text.key, granularity: null }], filters: [], sort: null, limit: 100 }, chart: 'bar' }
  return { spec: { measures: [measure], group_by: [], filters: [], sort: null, limit: 100 }, chart: 'table' }
}

function colType(ds: Dataset, key: string | null): ColumnType | null {
  return ds.columns.find((c) => c.key === key)?.type ?? null
}

/* ---------- builder rows ---------- */

function MeasureRow({ ds, m, i, onChange, onRemove }: { ds: Dataset; m: Measure; i: number; onChange: (m: Measure) => void; onRemove?: () => void }) {
  const cols = m.agg === 'count' ? ds.columns : ds.columns.filter((c) => AGGS_FOR[c.type].includes(m.agg))
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Select id={`m-agg-${i}`} label={i === 0 ? 'Calcular' : 'y también'} value={m.agg} className="min-w-36 flex-1"
        onChange={(v) => {
          const agg = v as Agg
          const ok = agg === 'count' || (m.column && AGGS_FOR[colType(ds, m.column) ?? 'text'].includes(agg))
          const fallback = ds.columns.find((c) => AGGS_FOR[c.type].includes(agg))
          onChange({ agg, column: agg === 'count' ? m.column : ok ? m.column : fallback?.key ?? null })
        }}
        options={(Object.keys(AGG_LABEL) as Agg[]).filter((a) => a === 'count' || ds.columns.some((c) => AGGS_FOR[c.type].includes(a)))
          .map((a) => ({ value: a, label: AGG_LABEL[a] }))} />
      <Select id={`m-col-${i}`} label="de" value={m.column ?? ALL_ROWS} className="min-w-44 flex-[2]"
        onChange={(v) => onChange({ ...m, column: v === ALL_ROWS ? null : v })}
        options={[...(m.agg === 'count' ? [{ value: ALL_ROWS, label: 'Todas las filas' }] : []), ...cols.map((c) => ({ value: c.key, label: c.name }))]} />
      {onRemove && <Button size="sm" variant="ghost" aria-label="Quitar medida" onClick={onRemove}>Quitar</Button>}
    </div>
  )
}

function FilterRow({ ds, f, i, onChange, onRemove }: { ds: Dataset; f: QueryFilter; i: number; onChange: (f: QueryFilter) => void; onRemove: () => void }) {
  const type = colType(ds, f.column) ?? 'text'
  const values = Array.isArray(f.value) ? f.value : f.value === null ? [] : [f.value]
  const inputType = type === 'date' ? 'date' : type === 'number' ? 'number' : 'text'
  const set = (vals: string[]) => {
    const conv = (s: string) => (type === 'number' && s !== '' ? Number(s) : s)
    if (f.op === 'in') onChange({ ...f, value: vals.map(conv) })
    else if (f.op === 'between') onChange({ ...f, value: [conv(vals[0] ?? ''), conv(vals[1] ?? '')] })
    else onChange({ ...f, value: conv(vals[0] ?? '') })
  }
  return (
    <div className="flex flex-wrap items-end gap-2 rounded-xl bg-soft p-2.5">
      <Select id={`f-col-${i}`} label="Columna" value={f.column} className="min-w-40 flex-1"
        onChange={(v) => {
          const t = colType(ds, v) ?? 'text'
          onChange({ column: v, op: OPS_FOR[t].includes(f.op) ? f.op : OPS_FOR[t][0], value: null })
        }}
        options={ds.columns.map((c) => ({ value: c.key, label: c.name }))} />
      <Select id={`f-op-${i}`} label="Condición" value={f.op} className="min-w-40 flex-1"
        onChange={(v) => onChange({ ...f, op: v as FilterOp, value: null })}
        options={OPS_FOR[type].map((o) => ({ value: o, label: OP_LABEL[o] }))} />
      {f.op === 'between' ? (
        <>
          <Field id={`f-v1-${i}`} label="Desde" type={inputType} className="min-w-32 flex-1" value={String(values[0] ?? '')} onChange={(e) => set([e.target.value, String(values[1] ?? '')])} />
          <Field id={`f-v2-${i}`} label="Hasta" type={inputType} className="min-w-32 flex-1" value={String(values[1] ?? '')} onChange={(e) => set([String(values[0] ?? ''), e.target.value])} />
        </>
      ) : f.op === 'in' ? (
        <Field id={`f-v-${i}`} label="Valores (separados por coma)" className="min-w-48 flex-[2]" maxLength={2000}
          value={values.join(', ')} onChange={(e) => set(e.target.value.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 50))} />
      ) : f.op !== 'empty' && f.op !== 'not_empty' ? (
        <Field id={`f-v-${i}`} label="Valor" type={inputType} className="min-w-32 flex-1" maxLength={200}
          value={String(values[0] ?? '')} onChange={(e) => set([e.target.value])} />
      ) : null}
      <Button size="sm" variant="ghost" aria-label="Quitar filtro" onClick={onRemove}>Quitar</Button>
    </div>
  )
}

/* ---------- results ---------- */

export function ResultView({ result, chart, unit }: { result: QueryResult; chart: Chart; unit?: string | null }) {
  const groups = result.columns.filter((c) => c.kind === 'group')
  const measures = result.columns.filter((c) => c.kind === 'measure')
  const canChart = chart !== 'table' && groups.length === 1 && result.rows.length > 0
  const shown = result.rows.slice(0, 60)
  const labels = shown.map((r) => (r[0] === null ? '(vacío)' : String(r[0])))
  return (
    <div className="flex flex-col gap-6">
      {chart !== 'table' && !canChart && result.rows.length > 0 && (
        <p className="text-[13px] text-tx-3">El gráfico necesita exactamente una agrupación; con {groups.length === 0 ? 'ninguna' : 'dos'} se muestra la tabla.</p>
      )}
      {canChart && (
        // Small multiples: one chart per measure, never two scales on one axis.
        <div className={cx('grid gap-6', measures.length > 1 && 'lg:grid-cols-2')}>
          {measures.map((m, mi) => m.type === 'number' ? (
            chart === 'line'
              ? <LineChart key={m.key} title={m.label} labels={labels} unit={unit} values={shown.map((r) => r[groups.length + mi] as number | null)} />
              : <ColumnChart key={m.key} title={m.label} labels={labels} unit={unit} values={shown.map((r) => r[groups.length + mi] as number | null)} />
          ) : null)}
          {result.rows.length > 60 && <p className="text-[12.5px] text-tx-3">El gráfico muestra las primeras 60 filas; la tabla las incluye todas.</p>}
        </div>
      )}
      <div className="max-h-[420px] overflow-auto rounded-xl border border-line">
        <table className="w-full text-[13px]">
          <thead className="sticky top-0 bg-soft text-left text-tx-3">
            <tr>{result.columns.map((c) => <th key={c.key} className={cx('whitespace-nowrap px-3 py-2 font-medium', c.kind === 'measure' && c.type === 'number' && 'text-right')}>{c.label}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line-2">
            {result.rows.map((r, i) => (
              <tr key={i}>
                {r.map((v, j) => {
                  const col = result.columns[j]
                  const numeric = col.kind === 'measure' && col.type === 'number'
                  return <td key={j} className={cx('whitespace-nowrap px-3 py-1.5', numeric && 'num text-right')}>
                    {v === null ? <span className="text-tx-3">{col.kind === 'group' ? '(vacío)' : '—'}</span> : typeof v === 'number' ? formatNumber(v) : v}
                  </td>
                })}
              </tr>
            ))}
            {result.rows.length === 0 && <tr><td colSpan={result.columns.length} className="px-3 py-6 text-center text-tx-3">Ninguna fila cumple las condiciones.</td></tr>}
          </tbody>
        </table>
      </div>
      {result.truncated && <p className="text-[12.5px] text-tx-3">Hay más resultados que el límite elegido. Aumente el límite o agregue filtros.</p>}
    </div>
  )
}

/* ---------- tab ---------- */

type Loaded = { id: string; name: string; shared: boolean; can_edit: boolean } | null

export function ExploreTab({ datasets, datasetId, setDatasetId, analyses, openAnalysis, onOpen, clearOpen }: {
  datasets: Dataset[]; datasetId: string; setDatasetId: (id: string) => void
  analyses: ReturnType<typeof useApi<Analysis[]>>; openAnalysis: Analysis | null; onOpen: (a: Analysis) => void; clearOpen: () => void
}) {
  const toast = useToast()
  const ds = datasets.find((d) => d.id === datasetId) ?? null
  const [spec, setSpec] = useState<QuerySpec | null>(null)
  const [chart, setChart] = useState<Chart>('table')
  const [result, setResult] = useState<QueryResult | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState<Loaded>(null)
  const [saveOpen, setSaveOpen] = useState(false)
  const [exporting, setExporting] = useState<'xlsx' | 'pdf' | null>(null)
  const [specFor, setSpecFor] = useState<string | null>(null)

  // A different dataset (or a saved analysis) resets the builder.
  if (openAnalysis && specFor !== `a:${openAnalysis.id}:${openAnalysis.updated_at}`) {
    setSpecFor(`a:${openAnalysis.id}:${openAnalysis.updated_at}`)
    setSpec(openAnalysis.spec)
    setChart(openAnalysis.chart)
    setLoaded({ id: openAnalysis.id, name: openAnalysis.name, shared: openAnalysis.shared, can_edit: openAnalysis.can_edit })
    setResult(null)
    setError(null)
  } else if (!openAnalysis && ds && specFor !== `d:${ds.id}` && !specFor?.startsWith('a:')) {
    const d = defaultSpec(ds)
    setSpecFor(`d:${ds.id}`)
    setSpec(d.spec)
    setChart(d.chart)
    setLoaded(null)
    setResult(null)
    setError(null)
  }

  async function run(s: QuerySpec | null = spec) {
    if (!ds || !s) return
    setRunning(true)
    setError(null)
    try {
      setResult(await api<QueryResult>(`/api/analytics/datasets/${encodeURIComponent(ds.id)}/query`, { method: 'POST', body: s }))
    } catch (e) {
      setError(errorMessage(e))
      setResult(null)
    } finally {
      setRunning(false)
    }
  }

  // Run automatically when a dataset or a saved analysis is opened.
  useEffect(() => {
    if (specFor && ds && spec && !result && !running && !error) void run(spec)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specFor, ds?.id])

  async function exportAs(format: 'xlsx' | 'pdf') {
    if (!ds || !spec) return
    setExporting(format)
    const title = loaded?.name ?? `Análisis de ${ds.title}`
    try {
      if (loaded) await download(`/api/analytics/analyses/${encodeURIComponent(loaded.id)}/export?format=${format}`, `${title}.${format}`)
      else await download(`/api/analytics/datasets/${encodeURIComponent(ds.id)}/export`, `${title}.${format}`, { body: { title, spec, chart, format } })
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setExporting(null)
    }
  }

  async function saveChanges() {
    if (!loaded || !spec) return
    try {
      await api(`/api/analytics/analyses/${encodeURIComponent(loaded.id)}`, { method: 'PATCH', body: { spec, chart } })
      toast('success', 'Análisis actualizado.')
      analyses.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  async function removeAnalysis(a: Analysis) {
    if (!window.confirm(`¿Eliminar el análisis «${a.name}»? Los datos no se borran.`)) return
    try {
      await api(`/api/analytics/analyses/${encodeURIComponent(a.id)}`, { method: 'DELETE' })
      if (loaded?.id === a.id) { setLoaded(null); clearOpen() }
      analyses.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  const update = (patch: Partial<QuerySpec>) => { if (spec) { setSpec({ ...spec, ...patch }); setResult(null) } }
  const sortOptions = spec ? [
    { value: '', label: 'Automático' },
    ...spec.group_by.flatMap((g, i) => {
      const n = ds?.columns.find((c) => c.key === g.column)?.name ?? g.column
      return [{ value: `group:${i}:asc`, label: `${n} (A→Z / antiguo→reciente)` }, { value: `group:${i}:desc`, label: `${n} (Z→A / reciente→antiguo)` }]
    }),
    ...spec.measures.flatMap((m, i) => {
      const n = `${AGG_LABEL[m.agg]}${m.column ? ` de ${ds?.columns.find((c) => c.key === m.column)?.name}` : ''}`
      return [{ value: `measure:${i}:desc`, label: `${n} (mayor primero)` }, { value: `measure:${i}:asc`, label: `${n} (menor primero)` }]
    }),
  ] : []

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_300px]">
      <div className="flex min-w-0 flex-col gap-6">
        <Card title={loaded ? loaded.name : 'Nueva consulta'} eyebrow={loaded ? 'Análisis guardado' : undefined}
          action={datasets.length > 0 && (
            <Select id="ex-ds" label="Datos" className="min-w-56" value={datasetId}
              onChange={(v) => { clearOpen(); setSpecFor(null); setDatasetId(v) }}
              options={[{ value: '', label: 'Elija un conjunto…' }, ...datasets.map((d) => ({ value: d.id, label: d.title }))]} />
          )}>
          {datasets.length === 0 ? (
            <EmptyState title="Primero suba datos">En la pestaña «Datos» puede subir un CSV o un Excel con la información que quiere analizar.</EmptyState>
          ) : !ds || !spec ? (
            <p className="text-sm text-tx-3">Elija un conjunto de datos para empezar.</p>
          ) : (
            <form className="flex flex-col gap-5" onSubmit={(e) => { e.preventDefault(); void run() }}>
              <fieldset className="flex flex-col gap-2.5">
                <legend className="mb-1 text-[13px] font-semibold text-ink">Qué medir</legend>
                {spec.measures.map((m, i) => (
                  <MeasureRow key={i} ds={ds} m={m} i={i} onChange={(nm) => update({ measures: spec.measures.map((x, j) => (j === i ? nm : x)), sort: null })}
                    onRemove={spec.measures.length > 1 ? () => update({ measures: spec.measures.filter((_, j) => j !== i), sort: null }) : undefined} />
                ))}
                {spec.measures.length < 5 && <div><Button type="button" size="sm" variant="secondary" onClick={() => update({ measures: [...spec.measures, { agg: 'count', column: null }] })}>Añadir medida</Button></div>}
              </fieldset>

              <fieldset className="flex flex-col gap-2.5">
                <legend className="mb-1 text-[13px] font-semibold text-ink">Agrupar por</legend>
                {[0, 1].map((i) => {
                  const g = spec.group_by[i]
                  if (i === 1 && !spec.group_by[0]) return null
                  const t = g ? colType(ds, g.column) : null
                  return (
                    <div key={i} className="flex flex-wrap items-end gap-2">
                      <Select id={`g-col-${i}`} label={i === 0 ? 'Primera agrupación' : 'Segunda agrupación'} className="min-w-48 flex-[2]" value={g?.column ?? ''}
                        onChange={(v) => {
                          const next = [...spec.group_by]
                          if (!v) next.splice(i)
                          else next[i] = { column: v, granularity: colType(ds, v) === 'date' ? 'month' : null }
                          update({ group_by: next, sort: null })
                        }}
                        options={[{ value: '', label: i === 0 ? 'Sin agrupar (un solo total)' : 'Ninguna' }, ...ds.columns.map((c) => ({ value: c.key, label: c.name }))]} />
                      {g && t === 'date' && (
                        <Select id={`g-gran-${i}`} label="Periodo" className="min-w-36 flex-1" value={g.granularity ?? 'day'}
                          onChange={(v) => update({ group_by: spec.group_by.map((x, j) => (j === i ? { ...x, granularity: v as Granularity } : x)) })}
                          options={(Object.keys(GRANULARITY_LABEL) as Granularity[]).map((k) => ({ value: k, label: GRANULARITY_LABEL[k] }))} />
                      )}
                    </div>
                  )
                })}
              </fieldset>

              <fieldset className="flex flex-col gap-2.5">
                <legend className="mb-1 text-[13px] font-semibold text-ink">Filtros</legend>
                {spec.filters.map((f, i) => (
                  <FilterRow key={i} ds={ds} f={f} i={i} onChange={(nf) => update({ filters: spec.filters.map((x, j) => (j === i ? nf : x)) })}
                    onRemove={() => update({ filters: spec.filters.filter((_, j) => j !== i) })} />
                ))}
                {spec.filters.length < 10 && (
                  <div><Button type="button" size="sm" variant="secondary"
                    onClick={() => { const c = ds.columns[0]; update({ filters: [...spec.filters, { column: c.key, op: OPS_FOR[c.type][0], value: null }] }) }}>Añadir filtro</Button></div>
                )}
              </fieldset>

              <div className="grid gap-3 sm:grid-cols-[2fr_1fr_auto]">
                <Select id="ex-sort" label="Orden" value={spec.sort ? `${spec.sort.by}:${spec.sort.index}:${spec.sort.dir}` : ''}
                  onChange={(v) => {
                    if (!v) return update({ sort: null })
                    const [by, index, dir] = v.split(':')
                    update({ sort: { by: by as 'group' | 'measure', index: Number(index), dir: dir as 'asc' | 'desc' } })
                  }} options={sortOptions} />
                <Field id="ex-limit" label="Máximo de filas" type="number" min={1} max={1000} value={spec.limit}
                  onChange={(e) => update({ limit: Math.max(1, Math.min(1000, Number(e.target.value) || 1)) })} />
                <div className="flex flex-col gap-1.5">
                  <span className="text-[13px] font-medium text-tx-2" id="ex-chart-label">Ver como</span>
                  <div role="radiogroup" aria-labelledby="ex-chart-label" className="flex h-11 rounded-xl border border-line p-1">
                    {(['table', 'bar', 'line'] as Chart[]).map((c) => (
                      <button key={c} type="button" role="radio" aria-checked={chart === c} onClick={() => setChart(c)}
                        className={cx('rounded-lg px-3 text-[13px] font-medium', chart === c ? 'bg-ink text-surface' : 'text-tx-2 hover:bg-soft')}>
                        {c === 'table' ? 'Tabla' : c === 'bar' ? 'Barras' : 'Líneas'}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-2 pt-4">
                {loaded?.can_edit && <Button type="button" variant="ghost" onClick={saveChanges}>Guardar cambios</Button>}
                <Button type="button" variant="secondary" onClick={() => setSaveOpen(true)}>{loaded ? 'Guardar como nuevo' : 'Guardar análisis'}</Button>
                <Button type="submit" loading={running}>Calcular</Button>
              </div>
            </form>
          )}
        </Card>

        {ds && spec && (error || result || running) && (
          <Card title="Resultado" action={result && (
            <div className="flex gap-1">
              <Button size="sm" variant="ghost" loading={exporting === 'xlsx'} onClick={() => exportAs('xlsx')}>Excel</Button>
              <Button size="sm" variant="ghost" loading={exporting === 'pdf'} onClick={() => exportAs('pdf')}>PDF</Button>
            </div>
          )}>
            {running && !result ? <LoadingRows rows={5} /> : error ? <ErrorState message={error} onRetry={() => run()} /> : result && <ResultView result={result} chart={chart} />}
            {result && <p className="mt-4 text-[12.5px] text-tx-3">Calculado con permisos de solo lectura sobre «{ds.title}». Los informes exportados llevan la clasificación de estos datos y quedan registrados en la auditoría.</p>}
          </Card>
        )}
      </div>

      <Card title="Análisis guardados" className="self-start">
        {analyses.loading ? <LoadingRows rows={3} /> : analyses.error ? <ErrorState message={analyses.error} onRetry={analyses.reload} /> :
          (analyses.data ?? []).length === 0 ? <p className="text-sm text-tx-3">Guarde una consulta para volver a ella o compartirla con quienes pueden ver esos datos.</p> : (
            <ul className="flex flex-col gap-1">
              {(analyses.data ?? []).map((a) => (
                <li key={a.id} className={cx('group rounded-xl px-3 py-2.5', loaded?.id === a.id ? 'bg-soft' : 'hover:bg-soft')}>
                  <button type="button" className="w-full text-left" onClick={() => onOpen(a)}>
                    <p className="text-sm font-medium">{a.name}</p>
                    <p className="text-[12px] text-tx-3">{a.dataset_title} · {a.created_by_name ?? '—'} · {formatRelative(a.updated_at)}</p>
                  </button>
                  <div className="mt-1 flex items-center gap-2">
                    {a.shared ? <Badge tone="good">Compartido</Badge> : <Badge>Privado</Badge>}
                    {a.can_edit && <button type="button" className="text-[12px] text-coral-ink hover:underline" onClick={() => removeAnalysis(a)}>Eliminar</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
      </Card>

      <SaveDialog open={saveOpen} onClose={() => setSaveOpen(false)} ds={ds} spec={spec} chart={chart}
        onSaved={(a) => { analyses.reload(); setLoaded({ id: a.id, name: a.name, shared: a.shared, can_edit: true }) }} />
    </div>
  )
}

function SaveDialog({ open, onClose, ds, spec, chart, onSaved }: {
  open: boolean; onClose: () => void; ds: Dataset | null; spec: QuerySpec | null; chart: Chart; onSaved: (a: Analysis) => void
}) {
  const toast = useToast()
  const [name, setName] = useState('')
  const [shared, setShared] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <Dialog open={open} onClose={() => { setError(null); onClose() }} title="Guardar análisis">
      <form className="flex flex-col gap-3" onSubmit={async (e) => {
        e.preventDefault()
        if (!ds || !spec) return
        setBusy(true)
        setError(null)
        try {
          const a = await api<Analysis>('/api/analytics/analyses', { method: 'POST', body: { dataset_id: ds.id, name: name.trim(), spec, chart, shared } })
          toast('success', 'Análisis guardado.')
          onSaved(a)
          setName('')
          onClose()
        } catch (err) {
          setError(errorMessage(err))
        } finally {
          setBusy(false)
        }
      }}>
        <FormError message={error} />
        <Field id="save-name" label="Nombre" maxLength={200} required value={name} onChange={(e) => setName(e.target.value)} placeholder="Por ejemplo: Ventas por ciudad" />
        <label className="flex items-start gap-2.5 text-sm">
          <input type="checkbox" className="mt-0.5 size-4 accent-[var(--coral)]" checked={shared} onChange={(e) => setShared(e.target.checked)} />
          <span>Compartir con quienes pueden ver «{ds?.title}»<span className="block text-[12.5px] text-tx-3">Nadie más lo verá: el análisis sigue los permisos de los datos.</span></span>
        </label>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
          <Button type="submit" loading={busy} disabled={!name.trim()}>Guardar</Button>
        </div>
      </form>
    </Dialog>
  )
}
