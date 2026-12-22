/**
 * Charts (data-viz method): one series per chart, one axis from zero, thin marks
 * (columns <= 24px with a 4px rounded data-end, 2px lines, 8px end dot with a 2px
 * surface ring), recessive hairline grid, a dashed reference line for targets that
 * ends in its name and number, selective direct labels (max and last), a hover /
 * focus tooltip on every mark, and the numbers always available in a table.
 * Colors come from --series-1 / --chart-grid / --chart-axis (light and dark steps
 * validated on the Pulso surfaces).
 */
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { formatCompact, formatNumber } from '../utils/format'

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    ro.observe(el)
    setWidth(Math.floor(el.getBoundingClientRect().width))
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

function niceStep(span: number, ticks = 4): number {
  const raw = span / ticks
  const mag = 10 ** Math.floor(Math.log10(raw))
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * mag) return m * mag
  return 10 * mag
}

/** Zero-based domain rounded out to clean ticks (0 / 2 M / 4 M …). */
function niceDomain(values: Array<number | null>, extra: number[] = []): { lo: number; hi: number; ticks: number[] } {
  const vals = [...values.filter((v): v is number => v !== null), ...extra]
  let lo = Math.min(0, ...vals)
  let hi = Math.max(0, ...vals)
  if (hi === lo) hi = lo + 1
  const step = niceStep(hi - lo)
  lo = Math.floor(lo / step) * step
  hi = Math.ceil(hi / step) * step
  const ticks: number[] = []
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Number(v.toPrecision(12)))
  return { lo, hi, ticks }
}

const M = { top: 22, right: 16, bottom: 28, left: 52 }

type Tip = { x: number; y: number; label: string; value: string } | null

function Tooltip({ tip }: { tip: Tip }) {
  if (!tip) return null
  return (
    <div role="status" className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-xl border border-line bg-surface px-3 py-2 text-[12.5px] shadow-float"
      style={{ left: tip.x, top: tip.y - 10 }}>
      <p className="text-tx-3">{tip.label}</p>
      <p className="num font-semibold text-ink">{tip.value}</p>
    </div>
  )
}

function Frame({ title, height, children, width, wref, tip }: {
  title: string; height: number; children: ReactNode; width: number; wref: React.RefObject<HTMLDivElement | null>; tip: Tip
}) {
  return (
    <figure className="m-0">
      <figcaption className="mb-1 text-[13px] font-medium text-tx-2">{title}</figcaption>
      <div ref={wref} className="relative w-full" style={{ height }}>
        {width > 0 && children}
        <Tooltip tip={tip} />
      </div>
    </figure>
  )
}

function Axes({ ticks, y, width, unit }: { ticks: number[]; y: (v: number) => number; width: number; unit?: string | null }) {
  return (
    <g aria-hidden="true">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={width - M.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? 'var(--chart-axis)' : 'var(--chart-grid)'} strokeWidth={1} />
          <text x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="num fill-tx-3 text-[11px]">
            {formatCompact(t)}{unit && t === ticks[ticks.length - 1] ? ` ${unit}` : ''}
          </text>
        </g>
      ))}
    </g>
  )
}

function XLabels({ labels, x, height, minGap = 64, edges = false }: { labels: string[]; x: (i: number) => number; height: number; minGap?: number; edges?: boolean }) {
  if (labels.length === 0) return null
  const span = labels.length > 1 ? x(1) - x(0) : minGap
  const every = Math.max(1, Math.ceil(minGap / Math.max(span, 1)))
  return (
    <g aria-hidden="true">
      {labels.map((l, i) => (i % every === 0 || i === labels.length - 1) && (i === labels.length - 1 || labels.length - 1 - i >= every) ? (
        <text key={i} x={x(i)} y={height - 8} className="fill-tx-3 text-[11px]"
          textAnchor={edges && labels.length > 1 && i === 0 ? 'start' : edges && labels.length > 1 && i === labels.length - 1 ? 'end' : 'middle'}>{l.length > 14 ? `${l.slice(0, 13)}…` : l}</text>
      ) : null)}
    </g>
  )
}

export function ColumnChart({ title, labels, values, unit, height = 240 }: {
  title: string; labels: string[]; values: Array<number | null>; unit?: string | null; height?: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [tip, setTip] = useState<Tip>(null)
  const { lo, hi, ticks } = niceDomain(values)
  const plotW = Math.max(width - M.left - M.right, 1)
  const band = plotW / Math.max(values.length, 1)
  const bw = Math.min(24, band * 0.7)
  const y = (v: number) => M.top + (hi - v) / (hi - lo) * (height - M.top - M.bottom)
  const x = (i: number) => M.left + band * i + band / 2
  const nums = values.map((v) => v ?? -Infinity)
  const maxI = nums.indexOf(Math.max(...nums))
  const last = values.length - 1
  return (
    <Frame title={title} height={height} width={width} wref={ref} tip={tip}>
      <svg width={width} height={height} role="img" aria-label={`${title}: gráfico de columnas con ${values.length} valores`}>
        <Axes ticks={ticks} y={y} width={width} unit={unit} />
        {values.map((v, i) => {
          if (v === null) return null
          const top = Math.min(y(v), y(0))
          const h = Math.max(Math.abs(y(0) - y(v)), 0.5)
          const r = Math.min(4, bw / 2, h)
          const up = v >= 0
          // 4px rounded data-end, square at the baseline.
          const d = up
            ? `M${x(i) - bw / 2},${top + h} V${top + r} Q${x(i) - bw / 2},${top} ${x(i) - bw / 2 + r},${top} H${x(i) + bw / 2 - r} Q${x(i) + bw / 2},${top} ${x(i) + bw / 2},${top + r} V${top + h} Z`
            : `M${x(i) - bw / 2},${top} V${top + h - r} Q${x(i) - bw / 2},${top + h} ${x(i) - bw / 2 + r},${top + h} H${x(i) + bw / 2 - r} Q${x(i) + bw / 2},${top + h} ${x(i) + bw / 2},${top + h - r} V${top} Z`
          const show = () => setTip({ x: x(i), y: top, label: labels[i], value: `${formatNumber(v)}${unit ? ` ${unit}` : ''}` })
          return (
            <g key={i}>
              <path d={d} fill="var(--series-1)" opacity={tip && tip.label !== labels[i] ? 0.55 : 1} />
              {(i === maxI || i === last) && (
                <text x={x(i)} y={up ? top - 6 : top + h + 14} textAnchor="middle" className="num fill-ink text-[11px] font-medium">{formatCompact(v)}</text>
              )}
              {/* Hit target: the whole band, taller than the mark. */}
              <rect x={x(i) - band / 2} y={M.top} width={band} height={height - M.top - M.bottom} fill="transparent"
                tabIndex={0} aria-label={`${labels[i]}: ${formatNumber(v)}`} onMouseEnter={show} onFocus={show}
                onMouseLeave={() => setTip(null)} onBlur={() => setTip(null)} className="outline-none" />
            </g>
          )
        })}
        <XLabels labels={labels} x={x} height={height} />
      </svg>
    </Frame>
  )
}

export function LineChart({ title, labels, values, unit, target, targetLabel = 'Meta', anomalies = [], height = 240 }: {
  title: string; labels: string[]; values: Array<number | null>; unit?: string | null; target?: number | null
  targetLabel?: string; anomalies?: boolean[]; height?: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const { lo, hi, ticks } = niceDomain(values, target != null ? [target] : [])
  const plotW = Math.max(width - M.left - M.right, 1)
  const n = values.length
  const x = (i: number) => (n > 1 ? M.left + (plotW * i) / (n - 1) : M.left + plotW / 2)
  const y = (v: number) => M.top + (hi - v) / (hi - lo) * (height - M.top - M.bottom)
  const pts = values.map((v, i) => (v === null ? null : [x(i), y(v)] as const))
  let path = ''
  pts.forEach((p, i) => { if (p) path += `${path && pts[i - 1] ? 'L' : 'M'}${p[0]},${p[1]}` })
  const lastI = values.map((v) => v !== null).lastIndexOf(true)
  const tip: Tip = hover !== null && values[hover] !== null
    ? { x: x(hover), y: y(values[hover] as number), label: labels[hover], value: `${formatNumber(values[hover] as number)}${unit ? ` ${unit}` : ''}${anomalies[hover] ? ' · valor atípico' : ''}` }
    : null
  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const box = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - box.left
    const i = n > 1 ? Math.round((px / plotW) * (n - 1)) : 0
    setHover(Math.max(0, Math.min(n - 1, i)))
  }
  function onKey(e: React.KeyboardEvent) {
    if (e.key === 'ArrowRight') setHover((h) => Math.min(n - 1, (h ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setHover((h) => Math.max(0, (h ?? n) - 1))
    else return
    e.preventDefault()
  }
  return (
    <Frame title={title} height={height} width={width} wref={ref} tip={tip}>
      <svg width={width} height={height} role="img" aria-label={`${title}: gráfico de líneas con ${n} periodos`}>
        <Axes ticks={ticks} y={y} width={width} unit={unit} />
        {target != null && (
          <g>
            <line x1={M.left} x2={width - M.right} y1={y(target)} y2={y(target)} stroke="var(--tx-3)" strokeWidth={1.5} strokeDasharray="6 4" />
            <text x={M.left + 4} y={y(target) - 6} className="num fill-tx-3 text-[11px]">{targetLabel} {formatCompact(target)}</text>
          </g>
        )}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={M.top} y2={height - M.bottom} stroke="var(--chart-axis)" strokeWidth={1} />}
        <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {anomalies.map((a, i) => a && values[i] !== null ? (
          // Anomalies: hollow ring + the word in the tooltip and the table (never color alone).
          <circle key={i} cx={x(i)} cy={y(values[i] as number)} r={5} fill="var(--surface)" stroke="var(--series-1)" strokeWidth={2} />
        ) : null)}
        {lastI >= 0 && (
          <g>
            <circle cx={x(lastI)} cy={y(values[lastI] as number)} r={6} fill="var(--surface)" />
            <circle cx={x(lastI)} cy={y(values[lastI] as number)} r={4} fill="var(--series-1)" />
            <text x={x(lastI) - 8} y={y(values[lastI] as number) - 10} textAnchor="end" className="num fill-ink text-[11px] font-semibold">{formatCompact(values[lastI] as number)}</text>
          </g>
        )}
        {hover !== null && values[hover] !== null && (
          <circle cx={x(hover)} cy={y(values[hover] as number)} r={4} fill="var(--series-1)" stroke="var(--surface)" strokeWidth={2} />
        )}
        <rect x={M.left} y={M.top} width={plotW} height={height - M.top - M.bottom} fill="transparent" tabIndex={0}
          aria-label="Use las flechas izquierda y derecha para recorrer los valores" className="outline-none"
          onMouseMove={onMove} onMouseLeave={() => setHover(null)} onKeyDown={onKey} onBlur={() => setHover(null)} />
        <XLabels labels={labels} x={x} height={height} edges />
      </svg>
    </Frame>
  )
}

/** Stat-tile sparkline: de-emphasis ink, current period in the series accent. */
export function Sparkline({ values, height = 36 }: { values: Array<number | null>; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const vals = values.slice(-12)
  const nums = vals.filter((v): v is number => v !== null)
  if (nums.length < 2) return <div ref={ref} style={{ height }} />
  const lo = Math.min(...nums)
  const hi = Math.max(...nums) === lo ? lo + 1 : Math.max(...nums)
  const x = (i: number) => 4 + ((width - 8) * i) / (vals.length - 1)
  const y = (v: number) => 4 + (hi - v) / (hi - lo) * (height - 8)
  let d = ''
  vals.forEach((v, i) => { if (v !== null) d += `${d ? 'L' : 'M'}${x(i)},${y(v)}` })
  const li = vals.length - 1
  return (
    <div ref={ref} style={{ height }} aria-hidden="true">
      {width > 0 && (
        <svg width={width} height={height}>
          <path d={d} fill="none" stroke="var(--tx-3)" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
          {vals[li] !== null && <circle cx={x(li)} cy={y(vals[li] as number)} r={3.5} fill="var(--series-1)" stroke="var(--surface)" strokeWidth={2} />}
        </svg>
      )}
    </div>
  )
}
