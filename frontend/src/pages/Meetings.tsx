import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { Badge, Button, Card, cx, EmptyState, ErrorState, LoadingRows, Select } from '../components/ui'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { Commitment, ItemStatus, MeetingPanel, MeetingReportInfo, MeetingSearchHit, MeetingsStatus, MeetingSummary, RecurringCommitment } from '../types/api'
import {
  formatDate, formatDateTime, formatDuration, formatRelative, ITEM_KIND_LABEL, ITEM_STATUS_LABEL,
  MEETING_STATUS_LABEL, meetingTone, MODALITY_LABEL,
} from '../utils/format'
import { MeetingView } from './meetings/MeetingView'
import { ExportButtons } from './meetings/tabs'
import { NewMeetingDialog } from './meetings/NewMeetingDialog'

const TABS = [
  { key: 'panel', label: 'Panel' },
  { key: 'todas', label: 'Reuniones' },
  { key: 'seguimiento', label: 'Seguimiento' },
  { key: 'informes', label: 'Informes' },
] as const
type TabKey = (typeof TABS)[number]['key']

export function MeetingRow({ m, onOpen }: { m: MeetingSummary; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen}
      className="flex w-full flex-wrap items-center justify-between gap-2 rounded-2xl border border-line bg-surface px-4 py-3 text-left transition hover:border-ink">
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[15px] font-medium">{m.title}</span>
        <span className="block text-[12.5px] text-tx-3">
          {MODALITY_LABEL[m.modality]} · {formatDateTime(m.scheduled_at ?? m.started_at ?? m.created_at)}
          {m.duration_seconds ? ` · ${formatDuration(m.duration_seconds)}` : ''}
          {m.series ? ` · ${m.series}` : ''}{m.role !== 'owner' && m.owner_name ? ` · de ${m.owner_name}` : ''}
        </span>
      </span>
      <span className="flex items-center gap-1.5">
        {m.capture_state === 'capturing' && <Badge tone="bad">● Grabando</Badge>}
        {m.ai_status === 'running' || m.ai_status === 'queued' ? <Badge tone="warn">Analizando</Badge> : null}
        <Badge tone={meetingTone(m.status)}>{MEETING_STATUS_LABEL[m.status]}</Badge>
      </span>
    </button>
  )
}

function Tile({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <Card title={<span className="flex items-center gap-2">{title}{count !== undefined && <span className="num text-tx-3">{count}</span>}</span>}>
      {children}
    </Card>
  )
}

function PanelTab({ open, refreshKey }: { open: (id: string) => void; refreshKey: number }) {
  const { data, error, loading, reload } = useApi<MeetingPanel>(`/api/meetings/panel?k=${refreshKey}`)
  const busy = (data?.processing.length ?? 0) > 0
  useEffect(() => {
    if (!busy) return
    const t = setInterval(reload, 4000)
    return () => clearInterval(t)
  }, [busy, reload])

  if (loading && !data) return <LoadingRows rows={6} />
  if (error) return <ErrorState message={error} onRetry={reload} />
  const p = data!
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Tile title="Recientes" count={p.recent.length}>
        {p.recent.length === 0 ? <p className="text-sm text-tx-3">Aún no hay reuniones. Cree la primera con «Nueva reunión».</p> : (
          <div className="flex flex-col gap-2">{p.recent.slice(0, 6).map((m) => <MeetingRow key={m.id} m={m} onOpen={() => open(m.id)} />)}</div>
        )}
      </Tile>
      <Tile title="Próximas" count={p.upcoming.length}>
        {p.upcoming.length === 0 ? <p className="text-sm text-tx-3">No hay reuniones programadas.</p> : (
          <div className="flex flex-col gap-2">{p.upcoming.map((m) => <MeetingRow key={m.id} m={m} onOpen={() => open(m.id)} />)}</div>
        )}
      </Tile>
      <Tile title="Compromisos por vencer" count={p.due_soon.length}>
        {p.due_soon.length === 0 ? <p className="text-sm text-tx-3">Nada vence en los próximos 7 días.</p> : (
          <ul className="divide-y divide-line-2">
            {p.due_soon.map((c) => (
              <li key={c.id} className="flex items-start justify-between gap-3 py-2.5">
                <button type="button" className="min-w-0 text-left" onClick={() => open(c.meeting_id)}>
                  <span className="block text-sm">{c.text}</span>
                  <span className="block text-[12.5px] text-tx-3">{c.responsible ?? 'Sin responsable'} · {c.meeting_title}</span>
                </button>
                <Badge tone={c.overdue ? 'bad' : 'warn'}>{c.overdue ? 'Vencido' : formatDate(c.due_date)}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Tile>
      <Tile title="Pendientes de procesamiento" count={p.processing.length}>
        {p.processing.length === 0 ? <p className="text-sm text-tx-3">No hay grabaciones ni análisis en curso.</p> : (
          <ul className="divide-y divide-line-2">
            {p.processing.map((j) => (
              <li key={j.job.id} className="flex items-center justify-between gap-3 py-2.5">
                <button type="button" className="truncate text-left text-sm" onClick={() => open(j.meeting_id)}>{j.meeting_title}</button>
                <span className="num text-[12.5px] text-tx-3">
                  {j.job.kind === 'analizar' ? 'Analizando' : 'Transcribiendo'} · {j.job.status === 'queued' ? 'en cola' : `${j.job.progress} %`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Tile>
      <Tile title="Propuestas por confirmar">
        <p className="text-sm text-tx-2">
          {p.to_confirm === 0 ? 'No hay propuestas de la IA esperando revisión.'
            : `Hay ${p.to_confirm} ${p.to_confirm === 1 ? 'propuesta' : 'propuestas'} de la IA (decisiones, compromisos, temas o riesgos) esperando que una persona las confirme o descarte. Hasta entonces no aparecen como hechos en los informes.`}
        </p>
      </Tile>
      <Tile title="Informes recientes" count={p.reports.length}>
        {p.reports.length === 0 ? <p className="text-sm text-tx-3">Aún no hay informes.</p> : (
          <ul className="divide-y divide-line-2">
            {p.reports.map((r) => (
              <li key={r.id} className="flex items-center justify-between gap-3 py-2.5">
                <button type="button" className="min-w-0 text-left" onClick={() => open(r.meeting_id)}>
                  <span className="block truncate text-sm">{r.template_title}</span>
                  <span className="block truncate text-[12.5px] text-tx-3">{r.meeting_title} · {formatRelative(r.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Tile>
    </div>
  )
}

function ListTab({ open, refreshKey }: { open: (id: string) => void; refreshKey: number }) {
  const list = useApi<MeetingSummary[]>(`/api/meetings?k=${refreshKey}`)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<MeetingSearchHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function search(e: FormEvent) {
    e.preventDefault()
    if (q.trim().length < 2) { setHits(null); return }
    setSearching(true)
    setError(null)
    try {
      setHits(await api<MeetingSearchHit[]>(`/api/meetings/search?q=${encodeURIComponent(q.trim())}`))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSearching(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={search} className="flex gap-2" role="search">
        <label htmlFor="mt-search" className="sr-only">Buscar acuerdos anteriores</label>
        <input id="mt-search" value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) setHits(null) }} maxLength={200}
          placeholder="Buscar decisiones, compromisos y temas de reuniones anteriores…"
          className="h-11 flex-1 rounded-xl border border-line bg-surface px-3.5 text-[15px] outline-none placeholder:text-tx-3 focus:border-ink" />
        <Button type="submit" variant="secondary" loading={searching}>Buscar</Button>
      </form>
      {error && <ErrorState message={error} />}
      {hits && (
        <Card title={`Resultados para «${q.trim()}»`}>
          {hits.length === 0 ? <p className="text-sm text-tx-3">No se encontró nada en las reuniones a las que usted tiene acceso.</p> : (
            <ul className="divide-y divide-line-2">
              {hits.map((h) => (
                <li key={h.item_id}>
                  <button type="button" onClick={() => open(h.meeting_id)} className="flex w-full items-start justify-between gap-3 py-2.5 text-left">
                    <span>
                      <span className="block text-sm">{h.text}</span>
                      <span className="block text-[12.5px] text-tx-3">{h.meeting_title} · {formatDate(h.date)}</span>
                    </span>
                    <span className="flex gap-1.5">
                      <Badge>{ITEM_KIND_LABEL[h.kind]}</Badge>
                      {h.review === 'propuesto' && <Badge tone="warn">Sin confirmar</Badge>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      {list.loading && !list.data ? <LoadingRows rows={5} /> : list.error ? <ErrorState message={list.error} onRetry={list.reload} /> :
        (list.data ?? []).length === 0 ? <EmptyState title="Aún no hay reuniones">Cree una con «Nueva reunión»: presencial, grabación o transcripción importada.</EmptyState> : (
          <div className="flex flex-col gap-2">{list.data!.map((m) => <MeetingRow key={m.id} m={m} onOpen={() => open(m.id)} />)}</div>
        )}
    </div>
  )
}

function FollowUpTab({ open }: { open: (id: string) => void }) {
  const toast = useToast()
  const [status, setStatus] = useState('abierto')
  const [mine, setMine] = useState(false)
  const [proposals, setProposals] = useState(false)
  const path = `/api/meetings/commitments?${status ? `status=${status}&` : ''}mine=${mine}&proposals=${proposals}`
  const list = useApi<Commitment[]>(path)
  const recurring = useApi<RecurringCommitment[]>('/api/meetings/recurring')

  async function change(c: Commitment, next: ItemStatus) {
    try {
      const updated = await api<Commitment>(`/api/meetings/${c.meeting_id}/items/${c.id}`, { method: 'PATCH', body: { status: next } })
      list.setData((list.data ?? []).map((x) => (x.id === c.id ? { ...x, ...updated } : x)))
      toast('success', 'Estado actualizado.')
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card title="Compromisos">
        <div className="mb-4 flex flex-wrap items-end gap-4">
          <Select id="fu-status" label="Estado" className="w-52" value={status} onChange={setStatus}
            options={[{ value: 'abierto', label: 'Abiertos' }, { value: 'vencido', label: 'Vencidos' }, { value: 'pendiente', label: 'Pendientes' },
              { value: 'en_curso', label: 'En curso' }, { value: 'completado', label: 'Completados' }, { value: 'cancelado', label: 'Cancelados' },
              { value: '', label: 'Todos' }]} />
          <label className="flex h-11 items-center gap-2 text-sm">
            <input type="checkbox" className="accent-[var(--coral)]" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Solo los míos
          </label>
          <label className="flex h-11 items-center gap-2 text-sm">
            <input type="checkbox" className="accent-[var(--coral)]" checked={proposals} onChange={(e) => setProposals(e.target.checked)} /> Incluir propuestas sin confirmar
          </label>
        </div>
        {list.loading && !list.data ? <LoadingRows rows={4} /> : list.error ? <ErrorState message={list.error} onRetry={list.reload} /> :
          (list.data ?? []).length === 0 ? <EmptyState title="No hay compromisos con este filtro" /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead className="text-left text-[12px] text-tx-3">
                  <tr><th className="py-2 font-medium">Compromiso</th><th className="font-medium">Responsable</th><th className="font-medium">Fecha</th>
                    <th className="font-medium">Estado</th><th className="font-medium">Reunión de origen</th><th className="font-medium">Evidencia</th></tr>
                </thead>
                <tbody className="divide-y divide-line-2">
                  {list.data!.map((c) => (
                    <tr key={c.id} className="align-top">
                      <td className="max-w-[280px] py-2.5 pr-3">
                        {c.text}
                        {c.review === 'propuesto' && <span className="ml-1.5"><Badge tone="warn">Propuesta IA</Badge></span>}
                      </td>
                      <td className="pr-3">{c.responsible ?? <span className="text-tx-3">Sin responsable</span>}</td>
                      <td className={cx('num whitespace-nowrap pr-3', c.overdue && 'font-medium text-coral-ink')}>
                        {formatDate(c.due_date)}{c.overdue ? ' · vencido' : ''}
                      </td>
                      <td className="pr-3">
                        {c.can_edit && c.review === 'confirmado' ? (
                          <select aria-label={`Estado de «${c.text}»`} value={c.status ?? 'pendiente'} onChange={(e) => change(c, e.target.value as ItemStatus)}
                            className="h-8 rounded-lg border border-line bg-surface px-2 text-[13px]">
                            {Object.entries(ITEM_STATUS_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                          </select>
                        ) : <Badge>{ITEM_STATUS_LABEL[c.status ?? 'pendiente']}</Badge>}
                      </td>
                      <td className="pr-3">
                        <button type="button" className="text-left underline underline-offset-2" onClick={() => open(c.meeting_id)}>{c.meeting_title}</button>
                        <span className="block text-[12px] text-tx-3">{formatDate(c.meeting_date)}</span>
                      </td>
                      <td className="max-w-[240px] text-[12.5px] text-tx-2">{c.evidence_quote ? `«${c.evidence_quote}»` : <span className="text-tx-3">Registrado a mano</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>
      <Card title="Compromisos recurrentes">
        <p className="mb-3 text-sm text-tx-2">Compromisos parecidos que se repiten en varias reuniones de una misma serie: suelen indicar algo que no se está cerrando.</p>
        {recurring.loading ? <LoadingRows /> : recurring.error ? <ErrorState message={recurring.error} onRetry={recurring.reload} /> :
          (recurring.data ?? []).length === 0 ? <p className="text-sm text-tx-3">No se detectaron compromisos recurrentes.</p> : (
            <ul className="divide-y divide-line-2">
              {recurring.data!.map((r, i) => (
                <li key={i} className="flex items-start justify-between gap-3 py-2.5 text-sm">
                  <span>{r.text}<span className="block text-[12.5px] text-tx-3">Serie «{r.series}»</span></span>
                  <span className="num whitespace-nowrap text-[12.5px] text-tx-3">{r.meetings} reuniones · {r.open} abiertos</span>
                </li>
              ))}
            </ul>
          )}
      </Card>
    </div>
  )
}

function ReportsTab({ open }: { open: (id: string) => void }) {
  const { data, error, loading, reload } = useApi<MeetingReportInfo[]>('/api/meetings/reports')
  if (loading && !data) return <LoadingRows rows={4} />
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (!data?.length) return <EmptyState title="Aún no hay informes">Genere uno desde la pestaña «Informes» de cualquier reunión.</EmptyState>
  return (
    <Card title="Centro de informes">
      <ul className="divide-y divide-line-2">
        {data.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <button type="button" className="min-w-0 text-left" onClick={() => open(r.meeting_id)}>
              <span className="block text-sm font-medium">{r.template_title}</span>
              <span className="block text-[12.5px] text-tx-3">{r.meeting_title} · {formatDateTime(r.created_at)}{r.created_by_name ? ` · ${r.created_by_name}` : ''}</span>
            </button>
            <ExportButtons report={r} />
          </li>
        ))}
      </ul>
    </Card>
  )
}

export default function Meetings() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const id = params.get('id')
  const tab: TabKey = TABS.find((t) => t.key === params.get('tab'))?.key ?? 'panel'
  const status = useApi<MeetingsStatus>('/api/meetings/status')
  const connectTo = params.get('conectar')
  const initialProvider = connectTo === 'teams' || connectTo === 'meet' || connectTo === 'zoom' ? connectTo : null
  const [creating, setCreating] = useState(!!initialProvider)
  const [refreshKey, setRefreshKey] = useState(0)

  const open = (meetingId: string) => setParams({ id: meetingId })
  const go = (key: TabKey) => setParams({ tab: key }, { replace: true })

  if (id) {
    return <MeetingView key={id} id={id} status={status.data} onBack={() => { setRefreshKey((k) => k + 1); setParams({ tab }) }} />
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[32px] font-semibold tracking-tight">Reuniones</h1>
          <p className="text-[15px] text-tx-3">Transcripción, decisiones, compromisos e informes. Cada reunión es privada: solo la ven su responsable y las personas con quienes la comparte.</p>
        </div>
        <Button onClick={() => setCreating(true)}>Nueva reunión</Button>
      </header>

      {status.data && !status.data.stt_installed && (
        <div role="status" className="rounded-2xl border border-amber bg-amber-soft/50 px-5 py-4 text-sm">
          <p className="font-medium">La transcripción de audio aún no está instalada en el servidor.</p>
          <p className="text-tx-2">Puede importar transcripciones. Para transcribir grabaciones y reuniones presenciales, un administrador debe instalar el motor local (Administración › Reuniones).</p>
        </div>
      )}
      {status.error && <ErrorState message={status.error} onRetry={status.reload} />}

      <nav aria-label="Secciones de reuniones" className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => go(t.key)} aria-current={tab === t.key ? 'page' : undefined}
            className={cx('-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition',
              tab === t.key ? 'border-coral text-ink' : 'border-transparent text-tx-3 hover:text-ink')}>
            {t.label}
          </button>
        ))}
      </nav>

      {tab === 'panel' && <PanelTab open={open} refreshKey={refreshKey} />}
      {tab === 'todas' && <ListTab open={open} refreshKey={refreshKey} />}
      {tab === 'seguimiento' && <FollowUpTab open={open} />}
      {tab === 'informes' && <ReportsTab open={open} />}

      <NewMeetingDialog open={creating} status={status.data} initialProvider={initialProvider}
        onClose={() => { setCreating(false); if (initialProvider) setParams({ tab }, { replace: true }) }} onCreated={(newId, warning) => {
        setCreating(false)
        if (warning) toast('error', warning)
        else toast('success', 'Reunión creada.')
        open(newId)
      }} />
    </div>
  )
}

