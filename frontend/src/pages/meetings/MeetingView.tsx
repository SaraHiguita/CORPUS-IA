import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Badge, Button, Card, cx, Dialog, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { ItemKind, MeetingCompare, MeetingDetail, MeetingItem, MeetingsStatus, Person, SectionKey } from '../../types/api'
import {
  CLASSIFICATION_LABEL, DECISION_STATE_LABEL, formatClock, formatDate, formatDateTime, formatDuration, ITEM_KIND_LABEL,
  ITEM_KIND_PLURAL, ITEM_STATUS_LABEL, MEETING_ROLE_LABEL, MEETING_STATUS_LABEL, meetingErrorLabel, meetingTone,
  MODALITY_LABEL, SECTION_LABEL,
} from '../../utils/format'
import { AskTab, PrivacyTab, ReportsPane, RoomTab, TranscriptTab } from './tabs'

const KINDS: ItemKind[] = ['decision', 'compromiso', 'tema', 'riesgo', 'pregunta']
const SECTIONS: SectionKey[] = ['objective', 'summary', 'development', 'conclusions', 'next_steps']
const SOURCE_LABEL = { manual: 'Escrito por una persona', ia: 'Propuesta de IA', ia_revisada: 'IA revisada por una persona' } as const

export type MeetingCtx = {
  m: MeetingDetail
  status: MeetingsStatus | null
  canEdit: boolean
  refresh: () => void
  setMeeting: (m: MeetingDetail) => void
  jumpTo: (startMs: number) => void
}

/* ---------------------------------------------------------------- items */

function ItemDialog({ ctx, item, kind, onClose, onSaved }: {
  ctx: MeetingCtx; item: MeetingItem | null; kind: ItemKind | null; onClose: () => void; onSaved: () => void
}) {
  const people = useApi<Person[]>(kind || item ? '/api/meetings/people' : null)
  const open = kind !== null || item !== null
  const k = item?.kind ?? kind ?? 'decision'
  const [text, setText] = useState('')
  const [detail, setDetail] = useState('')
  const [state, setState] = useState('acordada')
  const [who, setWho] = useState('')
  const [whoName, setWhoName] = useState('')
  const [due, setDue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)

  const key = item?.id ?? (kind ? `new-${kind}` : null)
  if (open && loadedFor !== key) {
    setLoadedFor(key)
    setText(item?.text ?? '')
    setDetail(item?.detail ?? '')
    setState(item?.decision_state ?? 'acordada')
    setWho(item?.responsible_user_id ?? '')
    setWhoName(item && !item.responsible_user_id ? item.responsible ?? '' : '')
    setDue(item?.due_date ?? '')
    setError(null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    const body: Record<string, unknown> = { text: text.trim(), detail: detail.trim() || null }
    if (k === 'decision') body.decision_state = state
    if (k === 'compromiso') {
      body.responsible_user_id = who || null
      body.responsible_name = who ? null : whoName.trim() || null
      body.due_date = due || null
    }
    try {
      if (item) await api(`/api/meetings/${ctx.m.id}/items/${item.id}`, { method: 'PATCH', body })
      else await api(`/api/meetings/${ctx.m.id}/items`, { method: 'POST', body: { kind: k, ...body } })
      setLoadedFor(null)
      onSaved()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const close = () => { setLoadedFor(null); onClose() }
  return (
    <Dialog open={open} onClose={close} title={`${item ? 'Editar' : 'Registrar'}: ${ITEM_KIND_LABEL[k].toLowerCase()}`}>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="it-text" className="text-[13px] font-medium text-tx-2">Texto</label>
          <textarea id="it-text" required rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
            className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" />
        </div>
        {k === 'decision' && (
          <Select id="it-state" label="Estado de la decisión" value={state} onChange={setState}
            options={Object.entries(DECISION_STATE_LABEL).map(([value, label]) => ({ value, label }))} />
        )}
        {k === 'compromiso' && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Select id="it-who" label="Responsable (colega)" value={who} onChange={setWho}
              options={[{ value: '', label: 'Nadie de la organización' }, ...(people.data ?? []).map((p) => ({ value: p.id, label: p.full_name }))]} />
            {!who && <Field id="it-whoname" label="O nombre de una persona externa" maxLength={120} value={whoName} onChange={(e) => setWhoName(e.target.value)} />}
            <Field id="it-due" label="Fecha de vencimiento" type="date" value={due} onChange={(e) => setDue(e.target.value)} />
          </div>
        )}
        <div className="flex flex-col gap-1.5">
          <label htmlFor="it-detail" className="text-[13px] font-medium text-tx-2">Detalle (opcional)</label>
          <textarea id="it-detail" rows={2} maxLength={4000} value={detail} onChange={(e) => setDetail(e.target.value)}
            className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" />
        </div>
        {item?.origin === 'ia' && item.review === 'propuesto' && (
          <p className="text-[13px] text-tx-3">Guardar cambios no confirma la propuesta: confírmela después desde la lista.</p>
        )}
        <FormError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
          <Button type="submit" loading={busy} disabled={!text.trim()}>Guardar</Button>
        </div>
      </form>
    </Dialog>
  )
}

function ItemCard({ ctx, it, onEdit, onChanged }: { ctx: MeetingCtx; it: MeetingItem; onEdit: () => void; onChanged: () => void }) {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  const proposed = it.review === 'propuesto'

  async function act(label: string, fn: () => Promise<unknown>, done: string) {
    setBusy(label)
    try {
      await fn()
      toast('success', done)
      onChanged()
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const review = (decision: 'confirm' | 'discard') => act(decision, () => api(`/api/meetings/${ctx.m.id}/items/${it.id}/review`,
    { method: 'POST', body: { decision } }), decision === 'confirm' ? 'Confirmado.' : 'Descartado.')

  return (
    <li className={cx('rounded-2xl border p-3.5', proposed ? 'border-dashed border-amber bg-amber-soft/30' : 'border-line bg-surface')}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 text-[14.5px]">{it.text}</p>
        <span className="flex flex-wrap gap-1.5">
          {it.decision_state && <Badge tone={it.decision_state === 'acordada' ? 'good' : 'neutral'}>{DECISION_STATE_LABEL[it.decision_state]}</Badge>}
          {it.kind === 'compromiso' && it.review === 'confirmado' && (
            <Badge tone={it.overdue ? 'bad' : it.status === 'completado' ? 'good' : 'neutral'}>
              {it.overdue ? 'Vencido' : ITEM_STATUS_LABEL[it.status ?? 'pendiente']}
            </Badge>
          )}
          {proposed ? <Badge tone="warn">Propuesta de IA · sin confirmar</Badge> : it.origin === 'ia' ? <Badge>IA confirmada</Badge> : null}
        </span>
      </div>
      {it.kind === 'compromiso' && (
        <p className="mt-1 text-[13px] text-tx-2">
          {it.responsible ?? <span className="text-tx-3">Sin responsable asignado</span>} · {it.due_date ? `vence ${formatDate(it.due_date)}` : <span className="text-tx-3">sin fecha</span>}
        </p>
      )}
      {it.detail && <p className="mt-1 whitespace-pre-wrap text-[13px] text-tx-3">{it.detail}</p>}
      {(it.evidence_quote || it.evidence_start_ms.length > 0) && (
        <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[12.5px]">
          {it.evidence_quote && <span className="text-tx-2">Evidencia: «{it.evidence_quote}»</span>}
          {it.evidence_start_ms.map((ms) => (
            <button key={ms} type="button" onClick={() => ctx.jumpTo(ms)} className="num rounded-full border border-line px-2 py-0.5 text-tx-2 hover:text-ink"
              aria-label={`Ir al minuto ${formatClock(ms)} de la transcripción`}>{formatClock(ms)}</button>
          ))}
        </div>
      )}
      {ctx.canEdit && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {proposed && <>
            <Button size="sm" loading={busy === 'confirm'} onClick={() => review('confirm')}>Confirmar</Button>
            <Button size="sm" variant="secondary" loading={busy === 'discard'} onClick={() => review('discard')}>Descartar</Button>
          </>}
          <Button size="sm" variant="ghost" onClick={onEdit}>Editar</Button>
          <Button size="sm" variant="ghost" loading={busy === 'delete'} onClick={() => {
            if (window.confirm('¿Eliminar este elemento?')) void act('delete', () => api(`/api/meetings/${ctx.m.id}/items/${it.id}`, { method: 'DELETE' }), 'Eliminado.')
          }}>Eliminar</Button>
        </div>
      )}
    </li>
  )
}

/* ---------------------------------------------------------------- summary tab */

function SectionBlock({ ctx, k }: { ctx: MeetingCtx; k: SectionKey }) {
  const toast = useToast()
  const s = ctx.m.sections[k]
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    try {
      ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${ctx.m.id}/sections`, { method: 'PUT', body: { [k]: text } }))
      setEditing(false)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  if (!s && !ctx.canEdit) return null
  return (
    <section className="border-t border-line-2 py-4 first:border-t-0 first:pt-0">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{SECTION_LABEL[k]}</h3>
        <span className="flex items-center gap-2">
          {s && <Badge tone={s.source === 'ia' ? 'warn' : 'neutral'}>{SOURCE_LABEL[s.source]}</Badge>}
          {ctx.canEdit && !editing && <Button size="sm" variant="ghost" onClick={() => { setText(s?.text ?? ''); setEditing(true) }}>{s ? 'Editar' : 'Escribir'}</Button>}
        </span>
      </div>
      {editing ? (
        <div className="flex flex-col gap-2">
          <label htmlFor={`sec-${k}`} className="sr-only">{SECTION_LABEL[k]}</label>
          <textarea id={`sec-${k}`} rows={k === 'development' ? 8 : 4} maxLength={k === 'development' ? 40000 : 20000} value={text}
            onChange={(e) => setText(e.target.value)} className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" />
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancelar</Button>
            <Button size="sm" loading={busy} onClick={save}>Guardar</Button>
          </div>
        </div>
      ) : s ? <p className="whitespace-pre-wrap text-[14.5px] text-tx-2">{s.text}</p> : <p className="text-[13px] text-tx-3">Sin redactar.</p>}
    </section>
  )
}

function AnalysisCard({ ctx }: { ctx: MeetingCtx }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const { m, status } = ctx
  const running = m.ai_status === 'queued' || m.ai_status === 'running'
  const reason = !status?.ai_enabled ? 'La organización aún no autoriza el proveedor de IA (Administración › IA).'
    : !status.ai_allowed_for_meetings ? 'La política de reuniones no permite el análisis con IA.'
      : m.classification === 'restringido' ? 'Las reuniones restringidas nunca se envían al proveedor de IA.'
        : !m.consented_scopes.includes('analisis_ia') ? 'Falta el consentimiento «Analizar con IA» (pestaña Privacidad y acceso).'
          : m.segment_count === 0 ? 'Primero se necesita la transcripción.' : null

  async function analyze() {
    setBusy(true)
    try {
      ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${m.id}/analysis`, { method: 'POST' }))
      toast('info', 'Análisis solicitado. Las propuestas aparecerán aquí para que las revise.')
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Análisis con IA" action={ctx.canEdit && (
      <Button size="sm" loading={busy || running} disabled={reason !== null} onClick={analyze}>
        {m.ai_status === 'done' ? 'Volver a analizar' : 'Analizar'}
      </Button>
    )}>
      <p className="text-sm text-tx-2">
        Propone temas, decisiones, compromisos, riesgos y preguntas abiertas, cada uno con la frase de la transcripción que lo respalda.
        Lo que no tenga evidencia se descarta; nada se trata como hecho hasta que una persona lo confirme.
      </p>
      {running && <p className="mt-2 text-sm text-amber" role="status">Analizando la transcripción…</p>}
      {m.ai_status === 'failed' && <p className="mt-2 text-sm text-coral-ink">El último análisis falló: {meetingErrorLabel(m.ai_error)}</p>}
      {reason && ctx.canEdit && <p className="mt-2 text-[13px] text-tx-3">{reason}</p>}
    </Card>
  )
}

function CompareCard({ ctx }: { ctx: MeetingCtx }) {
  const { data, loading, error, reload } = useApi<MeetingCompare>(`/api/meetings/${ctx.m.id}/compare`)
  if (loading) return <Card title="Comparación con la reunión anterior"><LoadingRows rows={3} /></Card>
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (!data?.other_id) return null
  const blocks = [['Temas', data.topics], ['Decisiones', data.decisions], ['Riesgos', data.risks]] as const
  return (
    <Card title="Comparación con la reunión anterior" eyebrow={`${data.other_title} · ${formatDate(data.other_date)}`}>
      <div className="grid gap-4 md:grid-cols-3">
        {blocks.map(([label, b]) => b && (
          <div key={label} className="text-sm">
            <h4 className="mb-1 font-semibold">{label}</h4>
            {b.repeated.length + b.new.length + b.not_repeated.length === 0 ? <p className="text-tx-3">Sin elementos confirmados.</p> : (
              <ul className="space-y-1 text-[13px]">
                {b.repeated.map((x) => <li key={`r${x}`}><Badge tone="warn">Se repite</Badge> {x}</li>)}
                {b.new.map((x) => <li key={`n${x}`}><Badge>Nuevo</Badge> {x}</li>)}
                {b.not_repeated.map((x) => <li key={`o${x}`} className="text-tx-3"><Badge>Ya no aparece</Badge> {x}</li>)}
              </ul>
            )}
          </div>
        ))}
      </div>
      {data.open_commitments.length > 0 && (
        <div className="mt-4 border-t border-line-2 pt-3 text-sm">
          <h4 className="mb-1 font-semibold">Compromisos que seguían abiertos</h4>
          <ul className="space-y-1 text-[13px]">
            {data.open_commitments.map((c, i) => (
              <li key={i}>{c.text} <span className="text-tx-3">· {c.responsible ?? 'sin responsable'} · {c.due_date ? formatDate(c.due_date) : 'sin fecha'}</span></li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}

function SummaryTab({ ctx, itemsKey }: { ctx: MeetingCtx; itemsKey: number }) {
  const items = useApi<MeetingItem[]>(`/api/meetings/${ctx.m.id}/items?k=${itemsKey}`)
  const [adding, setAdding] = useState<ItemKind | null>(null)
  const [editing, setEditing] = useState<MeetingItem | null>(null)
  const all = items.data ?? []
  const proposals = all.filter((i) => i.review === 'propuesto').length
  const changed = () => { items.reload(); ctx.refresh() }

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
      <div className="flex flex-col gap-6">
        {proposals > 0 && (
          <div role="status" className="rounded-2xl border border-amber bg-amber-soft/50 px-5 py-3 text-sm">
            Hay {proposals} {proposals === 1 ? 'propuesta' : 'propuestas'} de la IA sin confirmar (con borde punteado). Revise cada una con su evidencia antes de confirmarla.
          </div>
        )}
        {items.loading && !items.data ? <Card><LoadingRows rows={5} /></Card> : items.error ? <ErrorState message={items.error} onRetry={items.reload} /> :
          KINDS.map((k) => {
            const list = all.filter((i) => i.kind === k)
            if (!list.length && !ctx.canEdit) return null
            return (
              <Card key={k} title={<span>{ITEM_KIND_PLURAL[k]} <span className="num text-tx-3">{list.length}</span></span>}
                action={ctx.canEdit && <Button size="sm" variant="secondary" onClick={() => setAdding(k)}>Añadir</Button>}>
                {list.length === 0 ? <p className="text-[13px] text-tx-3">Ninguno registrado.</p> : (
                  <ul className="flex flex-col gap-2">
                    {list.map((it) => <ItemCard key={it.id} ctx={ctx} it={it} onEdit={() => setEditing(it)} onChanged={changed} />)}
                  </ul>
                )}
              </Card>
            )
          })}
      </div>
      <div className="flex flex-col gap-6">
        <AnalysisCard ctx={ctx} />
        <Card title="Resumen de la reunión">
          {SECTIONS.map((k) => <SectionBlock key={k} ctx={ctx} k={k} />)}
          {!ctx.canEdit && SECTIONS.every((k) => !ctx.m.sections[k]) && <p className="text-[13px] text-tx-3">Aún no hay un resumen.</p>}
        </Card>
        {ctx.m.previous_meeting_id && <CompareCard ctx={ctx} />}
      </div>
      <ItemDialog ctx={ctx} item={editing} kind={adding} onClose={() => { setAdding(null); setEditing(null) }}
        onSaved={() => { setAdding(null); setEditing(null); changed() }} />
    </div>
  )
}

/* ---------------------------------------------------------------- shell */

const DETAIL_TABS = [
  { key: 'resumen', label: 'Resumen' },
  { key: 'transcripcion', label: 'Transcripción' },
  { key: 'sala', label: 'Sala' },
  { key: 'informes', label: 'Informes' },
  { key: 'preguntar', label: 'Preguntar' },
  { key: 'privacidad', label: 'Privacidad y acceso' },
] as const
type DetailTab = (typeof DETAIL_TABS)[number]['key']

export function MeetingView({ id, status, onBack }: { id: string; status: MeetingsStatus | null; onBack: () => void }) {
  const { data: m, error, loading, reload, setData } = useApi<MeetingDetail>(`/api/meetings/${id}`)
  const [tab, setTab] = useState<DetailTab | null>(null)
  const [jump, setJump] = useState<number | null>(null)
  const [itemsKey, setItemsKey] = useState(0)
  const [renaming, setRenaming] = useState(false)

  const busy = !!m && (m.status === 'procesando' || m.ai_status === 'queued' || m.ai_status === 'running')
  const wasAnalyzing = m?.ai_status === 'queued' || m?.ai_status === 'running'
  useEffect(() => {
    if (!busy) return
    const t = setInterval(() => {
      api<MeetingDetail>(`/api/meetings/${id}`).then((d) => {
        setData(d)
        if (wasAnalyzing && d.ai_status !== 'queued' && d.ai_status !== 'running') setItemsKey((k) => k + 1)
      }).catch(() => undefined)
    }, 2500)
    return () => clearInterval(t)
  }, [busy, wasAnalyzing, id, setData])

  const jumpTo = useCallback((ms: number) => { setJump(ms); setTab('transcripcion') }, [])

  if (loading && !m) return <LoadingRows rows={8} />
  if (error) return (
    <div className="flex flex-col gap-4">
      <Button variant="ghost" className="self-start" onClick={onBack}>← Reuniones</Button>
      <ErrorState message={error} onRetry={reload} />
    </div>
  )
  if (!m) return null

  const canEdit = m.role === 'owner' || m.role === 'editor'
  const tabs = DETAIL_TABS.filter((t) => t.key !== 'sala' || m.modality === 'presencial')
  // The first tab is chosen once, when the meeting loads: it must not change by itself while a live capture
  // fills the transcript (leaving the room would stop the microphone).
  const current: DetailTab = tab ?? (m.modality === 'presencial' && m.capture_state !== 'stopped' && canEdit ? 'sala'
    : m.segment_count === 0 ? 'transcripcion' : 'resumen')
  if (tab === null) setTab(current)
  const ctx: MeetingCtx = { m, status, canEdit, refresh: reload, setMeeting: setData, jumpTo }
  const job = m.jobs.find((j) => j.kind === 'transcribir_archivo' && (j.status === 'queued' || j.status === 'running'))
  const failed = m.status === 'error' ? m.jobs.find((j) => j.kind !== 'analizar' && j.status !== 'done') : null

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Button variant="ghost" size="sm" className="-ml-3 mb-2" onClick={onBack}>← Reuniones</Button>
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="font-display text-[28px] font-semibold leading-tight tracking-tight">{m.title}</h1>
            <p className="mt-1 text-[14px] text-tx-3">
              {MODALITY_LABEL[m.modality]} · {formatDateTime(m.scheduled_at ?? m.started_at ?? m.created_at)}
              {m.duration_seconds ? ` · ${formatDuration(m.duration_seconds)}` : ''}{m.series ? ` · Serie «${m.series}»` : ''}
              {m.owner_name ? ` · Responsable: ${m.owner_name}` : ''}
            </p>
          </div>
          <span className="flex flex-wrap items-center gap-1.5">
            {m.capture_state === 'capturing' && <Badge tone="bad">● Grabando</Badge>}
            <Badge tone={meetingTone(m.status)}>{MEETING_STATUS_LABEL[m.status]}</Badge>
            <Badge>{CLASSIFICATION_LABEL[m.classification]}</Badge>
            <Badge>{MEETING_ROLE_LABEL[m.role]}</Badge>
            {canEdit && <Button size="sm" variant="ghost" onClick={() => setRenaming(true)}>Editar datos</Button>}
          </span>
        </header>
      </div>

      {job && (
        <div role="status" className="rounded-2xl border border-line bg-surface px-5 py-3 text-sm">
          <p className="mb-2">{job.status === 'queued' ? 'En cola para transcribir…' : `Transcribiendo en el servidor… ${job.progress} %`}</p>
          <div className="h-1.5 overflow-hidden rounded-full bg-soft" aria-hidden="true">
            <div className="h-full rounded-full bg-coral transition-all" style={{ width: `${Math.max(3, job.progress)}%` }} />
          </div>
        </div>
      )}
      {failed && (
        <div role="alert" className="rounded-2xl bg-coral-soft px-5 py-3 text-sm text-coral-ink">
          No se pudo transcribir: {meetingErrorLabel(failed.error_code)}
        </div>
      )}

      <nav aria-label="Secciones de la reunión" className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line">
        {tabs.map((t) => (
          <button key={t.key} type="button" onClick={() => setTab(t.key)} aria-current={current === t.key ? 'page' : undefined}
            className={cx('-mb-px whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition',
              current === t.key ? 'border-coral text-ink' : 'border-transparent text-tx-3 hover:text-ink')}>
            {t.label}
            {t.key === 'transcripcion' && m.segment_count > 0 && <span className="num ml-1.5 text-tx-3">{m.segment_count}</span>}
          </button>
        ))}
      </nav>

      {current === 'resumen' && <SummaryTab ctx={ctx} itemsKey={itemsKey} />}
      {current === 'transcripcion' && <TranscriptTab ctx={ctx} jump={jump} onJumped={() => setJump(null)} />}
      {/* Kept mounted while other tabs are open, so a capture in progress keeps recording. */}
      {m.modality === 'presencial' && <div hidden={current !== 'sala'}><RoomTab ctx={ctx} itemsKey={itemsKey} /></div>}
      {current === 'informes' && <ReportsPane ctx={ctx} />}
      {current === 'preguntar' && <AskTab ctx={ctx} />}
      {current === 'privacidad' && <PrivacyTab ctx={ctx} onDeleted={onBack} />}

      <EditMeetingDialog key={renaming ? 'open' : 'closed'} ctx={ctx} open={renaming} onClose={() => setRenaming(false)} />
    </div>
  )
}

function EditMeetingDialog({ ctx, open, onClose }: { ctx: MeetingCtx; open: boolean; onClose: () => void }) {
  const { m } = ctx
  const [title, setTitle] = useState(m.title)
  const [series, setSeries] = useState(m.series ?? '')
  const [classification, setClassification] = useState<string>(m.classification)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const body: Record<string, unknown> = { title: title.trim(), series: series.trim() || null }
      if (m.role === 'owner') body.classification = classification
      ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${m.id}`, { method: 'PATCH', body }))
      onClose()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title="Datos de la reunión">
      <form onSubmit={save} className="flex flex-col gap-4">
        <Field id="em-title" label="Título" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        <Field id="em-series" label="Serie" maxLength={120} value={series} onChange={(e) => setSeries(e.target.value)}
          hint="Las reuniones de una misma serie se comparan entre sí." />
        {m.role === 'owner' ? (
          <Select id="em-class" label="Clasificación" value={classification} onChange={setClassification}
            options={Object.entries(CLASSIFICATION_LABEL).map(([value, label]) => ({ value, label }))} />
        ) : <p className="text-[13px] text-tx-3">Solo el responsable puede cambiar la clasificación.</p>}
        <FormError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
          <Button type="submit" loading={busy} disabled={!title.trim()}>Guardar</Button>
        </div>
      </form>
    </Dialog>
  )
}
