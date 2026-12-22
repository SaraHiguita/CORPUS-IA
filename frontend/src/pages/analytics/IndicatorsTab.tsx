import { useState, type FormEvent } from 'react'
import { LineChart, Sparkline } from '../../components/Charts'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, type useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { Agg, Dataset, Granularity, Indicator } from '../../types/api'
import { AGG_LABEL, formatCompact, formatNumber, GRANULARITY_LABEL } from '../../utils/format'

const TREND_LABEL = { up: 'al alza', down: 'a la baja', flat: 'estable' } as const

function withUnit(v: number | null, unit: string | null, compact = false): string {
  if (v === null) return '—'
  return `${compact ? formatCompact(v) : formatNumber(v)}${unit ? ` ${unit}` : ''}`
}

/** Delta: signed, against the named period; color = direction × whether up is good, plus arrow + words. */
function Delta({ ind }: { ind: Indicator }) {
  if (ind.change_pct === null || !ind.previous) return <p className="text-[12.5px] text-tx-3">Sin periodo anterior para comparar</p>
  const up = ind.change_pct > 0
  const flat = ind.change_pct === 0
  const good = flat ? null : (up === (ind.direction === 'up'))
  return (
    <p className={cx('text-[12.5px] font-medium', good === null ? 'text-tx-3' : good ? 'text-green' : 'text-coral-ink')}>
      <span aria-hidden="true">{flat ? '→' : up ? '▲' : '▼'}</span>{' '}
      {up ? '+' : ''}{formatNumber(ind.change_pct)} % <span className="font-normal text-tx-3">vs. {ind.previous.period}</span>
      <span className="sr-only">{good === null ? '' : good ? ' (favorable)' : ' (desfavorable)'}</span>
    </p>
  )
}

function TargetBadge({ ind }: { ind: Indicator }) {
  if (ind.target_status === null) return null
  return ind.target_status === 'met'
    ? <Badge tone="good"><span aria-hidden="true">✓&nbsp;</span>Meta cumplida</Badge>
    : <Badge tone="bad"><span aria-hidden="true">!&nbsp;</span>Meta no cumplida</Badge>
}

function IndicatorCard({ ind, onOpen }: { ind: Indicator; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen}
      className="flex flex-col gap-2 rounded-[20px] border border-line bg-surface p-5 text-left transition hover:border-tx-3 focus-visible:border-ink">
      <div className="flex items-start justify-between gap-2">
        <p className="text-[13.5px] font-medium text-tx-2">{ind.name}</p>
        {ind.shared ? <Badge tone="good">Compartido</Badge> : null}
      </div>
      <p className="font-display text-[30px] font-semibold leading-none tracking-tight">{withUnit(ind.latest?.value ?? null, ind.unit, true)}</p>
      <p className="text-[12px] text-tx-3">
        {ind.latest ? `${GRANULARITY_LABEL[ind.granularity]} ${ind.latest.period}` : 'Sin datos con fecha'}
        {ind.partial_period && ' · en curso, incompleto'}
      </p>
      <Delta ind={ind} />
      <Sparkline values={ind.series.map((p) => p.value)} />
      <div className="flex flex-wrap gap-1.5">
        <TargetBadge ind={ind} />
        {ind.anomalies > 0 && <Badge tone="warn">{ind.anomalies} valor{ind.anomalies > 1 ? 'es' : ''} atípico{ind.anomalies > 1 ? 's' : ''}</Badge>}
      </div>
    </button>
  )
}

function DetailDialog({ ind, onClose, onChanged }: { ind: Indicator | null; onClose: () => void; onChanged: () => void }) {
  const toast = useToast()
  const [loaded, setLoaded] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [target, setTarget] = useState('')
  const [direction, setDirection] = useState<'up' | 'down'>('up')
  const [unit, setUnit] = useState('')
  const [granularity, setGranularity] = useState<Granularity>('month')
  const [shared, setShared] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (ind && loaded !== ind.id) {
    setLoaded(ind.id)
    setName(ind.name)
    setTarget(ind.target === null ? '' : String(ind.target))
    setDirection(ind.direction)
    setUnit(ind.unit ?? '')
    setGranularity(ind.granularity)
    setShared(ind.shared)
    setError(null)
  }
  const close = () => { setLoaded(null); onClose() }
  const recent = ind ? ind.series.slice(-36) : []

  async function save(e: FormEvent) {
    e.preventDefault()
    if (!ind) return
    setBusy(true)
    setError(null)
    try {
      await api(`/api/analytics/indicators/${encodeURIComponent(ind.id)}`, {
        method: 'PATCH',
        body: { name: name.trim(), target: target.trim() === '' ? null : Number(target), direction, unit: unit.trim() || null, granularity, shared },
      })
      toast('success', 'Indicador actualizado.')
      onChanged()
      close()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!ind || !window.confirm(`¿Eliminar el indicador «${ind.name}»? Los datos no se borran.`)) return
    try {
      await api(`/api/analytics/indicators/${encodeURIComponent(ind.id)}`, { method: 'DELETE' })
      toast('success', 'Indicador eliminado.')
      onChanged()
      close()
    } catch (err) {
      toast('error', errorMessage(err))
    }
  }

  return (
    <Dialog open={!!ind} onClose={close} title={ind?.name ?? ''} wide>
      {ind && (
        <div className="flex flex-col gap-5">
          <p className="text-[13px] text-tx-3">
            {AGG_LABEL[ind.agg]}{ind.value_column_name ? ` de ${ind.value_column_name}` : ' de filas'} por {GRANULARITY_LABEL[ind.granularity].toLowerCase()} según «{ind.date_column_name}» · {ind.dataset_title}
          </p>
          <div className="grid gap-3 sm:grid-cols-4">
            <div><p className="text-[12px] text-tx-3">Último periodo</p><p className="text-lg font-semibold">{withUnit(ind.latest?.value ?? null, ind.unit)}</p><p className="text-[12px] text-tx-3">{ind.latest?.period}{ind.partial_period && ' (en curso)'}</p></div>
            <div><p className="text-[12px] text-tx-3">Variación</p><Delta ind={ind} /></div>
            <div><p className="text-[12px] text-tx-3">Tendencia (últimos 12 completos)</p><p className="text-sm font-medium">{ind.trend ? `${TREND_LABEL[ind.trend]} (${ind.trend_pct! > 0 ? '+' : ''}${formatNumber(ind.trend_pct!)} % por periodo)` : 'Insuficientes periodos'}</p></div>
            <div><p className="text-[12px] text-tx-3">Meta</p>{ind.target === null ? <p className="text-sm text-tx-3">Sin meta</p> : <><p className="text-sm font-medium">{withUnit(ind.target, ind.unit)} ({ind.direction === 'up' ? 'mínimo' : 'máximo'})</p><TargetBadge ind={ind} /></>}</div>
          </div>
          {recent.length >= 2 ? (
            <LineChart title={`Evolución${ind.series.length > 36 ? ' (últimos 36 periodos)' : ''}`} labels={recent.map((p) => p.period)} values={recent.map((p) => p.value)}
              unit={ind.unit} target={ind.target} anomalies={recent.map((p) => p.anomaly)} height={260} />
          ) : <p className="text-sm text-tx-3">Hace falta más de un periodo con datos para dibujar la evolución.</p>}
          <p className="text-[12.5px] text-tx-3">
            Valor atípico: se aparta del comportamiento habitual de la serie (puntaje z robusto mayor que 3,5, calculado con la mediana). Conviene revisar si es un dato real o un error de captura.
          </p>
          <details className="rounded-xl border border-line px-3.5 py-2.5">
            <summary className="cursor-pointer text-[13px] font-medium text-tx-2">Ver la tabla de valores</summary>
            <div className="mt-3 max-h-64 overflow-auto">
              <table className="w-full text-[13px]">
                <thead className="text-left text-tx-3"><tr><th className="py-1 font-medium">Periodo</th><th className="text-right font-medium">Valor</th><th className="pl-4 font-medium">Observación</th></tr></thead>
                <tbody className="divide-y divide-line-2">
                  {[...ind.series].reverse().map((p) => (
                    <tr key={p.period}><td className="py-1.5">{p.period}</td><td className="num text-right">{withUnit(p.value, ind.unit)}</td>
                      <td className="pl-4 text-tx-3">{p.anomaly ? `Atípico (z = ${formatNumber(p.zscore ?? 0)})` : ''}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          {ind.can_edit && (
            <form onSubmit={save} className="flex flex-col gap-3 border-t border-line-2 pt-4">
              <FormError message={error} />
              <div className="grid gap-3 sm:grid-cols-3">
                <Field id="ind-name" label="Nombre" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
                <Field id="ind-target" label="Meta (opcional)" type="number" step="any" value={target} onChange={(e) => setTarget(e.target.value)} />
                <Select id="ind-dir" label="La meta es un" value={direction} onChange={(v) => setDirection(v as 'up' | 'down')}
                  options={[{ value: 'up', label: 'Mínimo (más es mejor)' }, { value: 'down', label: 'Máximo (menos es mejor)' }]} />
                <Field id="ind-unit" label="Unidad (opcional)" maxLength={20} value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="COP, %, unidades" />
                <Select id="ind-gran" label="Periodo" value={granularity} onChange={(v) => setGranularity(v as Granularity)}
                  options={(Object.keys(GRANULARITY_LABEL) as Granularity[]).map((k) => ({ value: k, label: GRANULARITY_LABEL[k] }))} />
                <label className="flex items-center gap-2.5 self-end pb-3 text-sm">
                  <input type="checkbox" className="size-4 accent-[var(--coral)]" checked={shared} onChange={(e) => setShared(e.target.checked)} />
                  Compartido
                </label>
              </div>
              <div className="flex justify-between gap-2">
                <Button type="button" variant="ghost" className="text-coral-ink" onClick={remove}>Eliminar</Button>
                <Button type="submit" loading={busy} disabled={!name.trim()}>Guardar</Button>
              </div>
            </form>
          )}
        </div>
      )}
    </Dialog>
  )
}

function NewIndicatorDialog({ open, onClose, datasets, onCreated }: { open: boolean; onClose: () => void; datasets: Dataset[]; onCreated: () => void }) {
  const toast = useToast()
  const usable = datasets.filter((d) => d.columns.some((c) => c.type === 'date'))
  const [dsId, setDsId] = useState('')
  const ds = usable.find((d) => d.id === dsId) ?? usable[0] ?? null
  const [name, setName] = useState('')
  const [agg, setAgg] = useState<Agg>('sum')
  const [valueCol, setValueCol] = useState('')
  const [dateCol, setDateCol] = useState('')
  const [granularity, setGranularity] = useState<Granularity>('month')
  const [target, setTarget] = useState('')
  const [direction, setDirection] = useState<'up' | 'down'>('up')
  const [unit, setUnit] = useState('')
  const [shared, setShared] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const numCols = ds?.columns.filter((c) => c.type === 'number') ?? []
  const dateCols = ds?.columns.filter((c) => c.type === 'date') ?? []
  const valueOptions = agg === 'count' ? [] : agg === 'count_distinct' ? ds?.columns ?? [] : numCols
  const effValue = valueOptions.find((c) => c.key === valueCol)?.key ?? valueOptions[0]?.key ?? ''
  const effDate = dateCols.find((c) => c.key === dateCol)?.key ?? dateCols[0]?.key ?? ''
  const aggs = (Object.keys(AGG_LABEL) as Agg[]).filter((a) => a === 'count' || a === 'count_distinct' || numCols.length > 0)

  return (
    <Dialog open={open} onClose={() => { setError(null); onClose() }} title="Nuevo indicador">
      {usable.length === 0 ? (
        <p className="text-sm text-tx-3">Un indicador necesita datos con una columna de fecha, para ordenar los periodos. Suba un conjunto que la tenga.</p>
      ) : ds && (
        <form className="flex flex-col gap-3" onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError(null)
          try {
            await api('/api/analytics/indicators', {
              method: 'POST',
              body: {
                dataset_id: ds.id, name: name.trim(), agg, value_column: agg === 'count' ? null : effValue, date_column: effDate, granularity,
                target: target.trim() === '' ? null : Number(target), direction, unit: unit.trim() || null, shared,
              },
            })
            toast('success', 'Indicador creado.')
            setName('')
            setTarget('')
            onCreated()
            onClose()
          } catch (err) {
            setError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <FormError message={error} />
          <Select id="ni-ds" label="Datos" value={ds.id} onChange={setDsId} options={usable.map((d) => ({ value: d.id, label: d.title }))} />
          <Field id="ni-name" label="Nombre" maxLength={200} required value={name} onChange={(e) => setName(e.target.value)} placeholder="Por ejemplo: Ventas mensuales" />
          <div className="grid gap-3 sm:grid-cols-2">
            <Select id="ni-agg" label="Cálculo" value={agg} onChange={(v) => setAgg(v as Agg)} options={aggs.map((a) => ({ value: a, label: AGG_LABEL[a] }))} />
            {agg === 'count'
              ? <div className="flex flex-col justify-end pb-3 text-[13px] text-tx-3">Cuenta las filas de cada periodo.</div>
              : <Select id="ni-col" label="De la columna" value={effValue} onChange={setValueCol} options={valueOptions.map((c) => ({ value: c.key, label: c.name }))} />}
            <Select id="ni-date" label="Fecha que define el periodo" value={effDate} onChange={setDateCol} options={dateCols.map((c) => ({ value: c.key, label: c.name }))} />
            <Select id="ni-gran" label="Periodo" value={granularity} onChange={(v) => setGranularity(v as Granularity)}
              options={(Object.keys(GRANULARITY_LABEL) as Granularity[]).map((k) => ({ value: k, label: GRANULARITY_LABEL[k] }))} />
            <Field id="ni-target" label="Meta (opcional)" type="number" step="any" value={target} onChange={(e) => setTarget(e.target.value)} />
            <Select id="ni-dir" label="La meta es un" value={direction} onChange={(v) => setDirection(v as 'up' | 'down')}
              options={[{ value: 'up', label: 'Mínimo (más es mejor)' }, { value: 'down', label: 'Máximo (menos es mejor)' }]} />
            <Field id="ni-unit" label="Unidad (opcional)" maxLength={20} value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="COP, %, unidades" />
            <label className="flex items-center gap-2.5 self-end pb-3 text-sm">
              <input type="checkbox" className="size-4 accent-[var(--coral)]" checked={shared} onChange={(e) => setShared(e.target.checked)} />
              Compartir con quienes ven estos datos
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={!name.trim() || !effDate || (agg !== 'count' && !effValue)}>Crear</Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}

export function IndicatorsTab({ indicators, datasets }: { indicators: ReturnType<typeof useApi<Indicator[]>>; datasets: Dataset[] }) {
  const [creating, setCreating] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const list = indicators.data ?? []
  const open = list.find((i) => i.id === openId) ?? null
  return (
    <>
      <Card title="Indicadores" action={<Button size="sm" onClick={() => setCreating(true)} disabled={datasets.length === 0}>Nuevo indicador</Button>}>
        {indicators.loading ? <LoadingRows rows={4} /> : indicators.error ? <ErrorState message={indicators.error} onRetry={indicators.reload} /> :
          list.length === 0 ? (
            <EmptyState title="Aún no hay indicadores">
              {datasets.length === 0
                ? 'Suba primero datos con una columna de fecha (pestaña «Datos»). Luego defina aquí qué medir cada mes, trimestre o año.'
                : 'Defina qué medir (por ejemplo, la suma de ventas por mes) y, si quiere, una meta. Las cifras se calculan con los datos reales.'}
            </EmptyState>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {list.map((ind) => <IndicatorCard key={ind.id} ind={ind} onOpen={() => setOpenId(ind.id)} />)}
            </div>
          )}
      </Card>
      <NewIndicatorDialog open={creating} onClose={() => setCreating(false)} datasets={datasets} onCreated={indicators.reload} />
      <DetailDialog ind={open} onClose={() => setOpenId(null)} onChanged={indicators.reload} />
    </>
  )
}
