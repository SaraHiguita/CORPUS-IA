import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import Markdown from '../../components/Markdown'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, PulseMark, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api, ApiError, download, readEvents, request } from '../../services/api'
import type {
  ChatMsg, ConsentScope, DocumentItem, MeetingDetail, MeetingItem, MeetingReportInfo, MeetingSegment, MeetingsStatus, Person,
  ReportTemplate, Source,
} from '../../types/api'
import {
  CONSENT_METHOD_LABEL, formatBytes, formatClock, formatDateTime, formatRelative, ITEM_KIND_LABEL, MEETING_ROLE_LABEL,
  SCOPE_LABEL,
} from '../../utils/format'
import type { MeetingCtx } from './MeetingView'
import { MeetingRecorder } from './recorder'

/** Why the AI cannot be used with this meeting (null when it can). Mirrors the server's checks; the server decides. */
export function aiBlocker(m: MeetingDetail, status: MeetingsStatus | null): string | null {
  if (!status?.ai_enabled) return 'La organización aún no autoriza el proveedor de IA (Administración › IA).'
  if (!status.ai_allowed_for_meetings) return 'La política de reuniones de la organización no permite usar la IA.'
  if (m.classification === 'restringido') return 'Las reuniones restringidas nunca se envían al proveedor de IA.'
  if (!m.consented_scopes.includes('analisis_ia')) return 'Falta el consentimiento «Analizar con IA» (pestaña Privacidad y acceso).'
  return null
}

function missingScopes(m: MeetingDetail, scopes: ConsentScope[]): ConsentScope[] {
  return scopes.filter((s) => !m.consented_scopes.includes(s))
}

/* ---------------------------------------------------------------- transcript */

const MEDIA = new Set(['audio', 'video', 'captura'])

function ImportPanel({ ctx }: { ctx: MeetingCtx }) {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  const { m } = ctx

  async function send(kind: 'files' | 'transcript', file: File | undefined) {
    if (!file) return
    setBusy(kind)
    try {
      const form = new FormData()
      form.append('file', file)
      ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${m.id}/${kind}`, { method: 'POST', body: form }))
      toast('success', kind === 'files' ? 'Grabación recibida. La transcripción se hace en el servidor.' : 'Transcripción importada.')
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const noRec = missingScopes(m, ['grabacion', 'transcripcion'])
  const noTr = missingScopes(m, ['transcripcion'])
  return (
    <Card title="Aún no hay transcripción">
      <div className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2 rounded-2xl border border-line p-4">
          <p className="font-medium">Importar transcripción</p>
          <p className="text-[13px] text-tx-3">VTT, SRT, TXT o DOCX exportado de Teams, Zoom, Meet u otra herramienta. Hasta 5 MB.</p>
          {noTr.length > 0 ? <p className="text-[13px] text-amber">Falta el consentimiento: {noTr.map((s) => SCOPE_LABEL[s]).join(', ')}.</p> : (
            <label className={cx('inline-flex h-9 w-fit cursor-pointer items-center rounded-full bg-inverse px-4 text-[13px] font-medium text-inverse-tx', busy && 'pointer-events-none opacity-50')}>
              {busy === 'transcript' ? 'Importando…' : 'Elegir archivo'}
              <input type="file" className="sr-only" accept=".vtt,.srt,.txt,.docx" disabled={!!busy}
                onChange={(e) => { void send('transcript', e.target.files?.[0]); e.target.value = '' }} />
            </label>
          )}
        </div>
        {m.modality !== 'presencial' && (
          <div className="flex flex-col gap-2 rounded-2xl border border-line p-4">
            <p className="font-medium">Subir grabación</p>
            <p className="text-[13px] text-tx-3">Audio o video, hasta 250 MB. Se transcribe en el servidor; el original se conserva sin cambios.</p>
            {noRec.length > 0 ? <p className="text-[13px] text-amber">Falta el consentimiento: {noRec.map((s) => SCOPE_LABEL[s]).join(', ')}.</p> : (
              <label className={cx('inline-flex h-9 w-fit cursor-pointer items-center rounded-full bg-inverse px-4 text-[13px] font-medium text-inverse-tx', busy && 'pointer-events-none opacity-50')}>
                {busy === 'files' ? 'Subiendo…' : 'Elegir archivo'}
                <input type="file" className="sr-only" disabled={!!busy}
                  accept=".mp3,.m4a,.wav,.mp4,.mov,.webm,.mkv,.ogg,.oga,.opus,.flac,audio/*,video/*"
                  onChange={(e) => { void send('files', e.target.files?.[0]); e.target.value = '' }} />
              </label>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}

function Player({ ctx, onReady }: { ctx: MeetingCtx; onReady: (el: HTMLMediaElement | null) => void }) {
  const toast = useToast()
  const files = ctx.m.files.filter((f) => MEDIA.has(f.kind) && !f.purged_at && f.size_bytes > 0)
  const [url, setUrl] = useState<string | null>(null)
  const [isVideo, setIsVideo] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])

  if (!files.length) return null
  const f = files[0]

  async function load() {
    setBusy(true)
    try {
      const res = await request(`/api/meetings/${ctx.m.id}/files/${f.id}`, { accept: '*/*' })
      setIsVideo(f.kind === 'video')
      setUrl(URL.createObjectURL(await res.blob()))
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Grabación">
      {url ? (
        isVideo
          ? <video ref={onReady} src={url} controls className="w-full rounded-xl bg-black" />
          : <audio ref={onReady} src={url} controls className="w-full" />
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13px] text-tx-3">{f.name} · {formatBytes(f.size_bytes)}{f.duration_ms ? ` · ${formatClock(f.duration_ms)}` : ''}. La reproducción queda registrada en la auditoría.</p>
          <Button size="sm" variant="secondary" loading={busy} onClick={load}>Reproducir</Button>
        </div>
      )}
    </Card>
  )
}

export function TranscriptTab({ ctx, jump, onJumped }: { ctx: MeetingCtx; jump: number | null; onJumped: () => void }) {
  const toast = useToast()
  const { m } = ctx
  const segs = useApi<MeetingSegment[]>(`/api/meetings/${m.id}/segments?n=${m.segment_count}`)
  const [filter, setFilter] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [highlight, setHighlight] = useState<number | null>(null)
  const media = useRef<HTMLMediaElement | null>(null)
  const onReady = useCallback((el: HTMLMediaElement | null) => { media.current = el }, [])

  const list = useMemo(() => segs.data ?? [], [segs.data])
  const speakers = useMemo(() => [...new Set(list.map((s) => s.speaker))], [list])
  const shown = filter.trim() ? list.filter((s) => `${s.speaker} ${s.text}`.toLowerCase().includes(filter.trim().toLowerCase())) : list

  useEffect(() => {
    if (jump === null || !list.length) return
    const target = [...list].reverse().find((s) => s.start_ms <= jump) ?? list[0]
    setHighlight(target.id)
    setFilter('')
    setTimeout(() => document.getElementById(`seg-${target.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60)
    onJumped()
  }, [jump, list, onJumped])

  function seek(ms: number) {
    if (media.current) {
      media.current.currentTime = ms / 1000
      void media.current.play().catch(() => undefined)
    }
  }

  async function saveEdit(s: MeetingSegment) {
    try {
      await api(`/api/meetings/${m.id}/segments/${s.id}`, { method: 'PATCH', body: { text: draft } })
      setEditing(null)
      segs.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  async function rename(e: FormEvent) {
    e.preventDefault()
    if (!renaming) return
    try {
      await api(`/api/meetings/${m.id}/speakers`, { method: 'POST', body: { old: renaming, new: newName.trim() } })
      setRenaming(null)
      segs.reload()
      ctx.refresh()
    } catch (err) {
      toast('error', errorMessage(err))
    }
  }

  const transcriptFile = m.files.find((f) => f.kind === 'transcripcion' && !f.purged_at)
  const hasJob = m.jobs.some((j) => j.kind !== 'analizar' && (j.status === 'queued' || j.status === 'running'))
  const canRetry = ctx.canEdit && m.status === 'error' && m.files.some((f) => (f.kind === 'audio' || f.kind === 'video') && !f.purged_at)

  return (
    <div className="flex flex-col gap-6">
      {m.transcript_purged_at && (
        <p role="status" className="rounded-2xl border border-line bg-soft px-5 py-3 text-sm text-tx-2">
          La transcripción se eliminó el {formatDateTime(m.transcript_purged_at)} al cumplirse el plazo de conservación de la organización.
        </p>
      )}
      {canRetry && (
        <Button className="self-start" variant="secondary" onClick={async () => {
          try { ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${m.id}/retry`, { method: 'POST' })) } catch (e) { toast('error', errorMessage(e)) }
        }}>Reintentar la transcripción</Button>
      )}
      {m.segment_count === 0 && !hasJob && !m.transcript_purged_at && ctx.canEdit && m.capture_state === 'none' && <ImportPanel ctx={ctx} />}
      <Player ctx={ctx} onReady={onReady} />

      {(segs.loading && !segs.data) ? <LoadingRows rows={6} /> : segs.error ? <ErrorState message={segs.error} onRetry={segs.reload} /> : list.length > 0 && (
        <Card title="Transcripción" action={transcriptFile && (
          <Button size="sm" variant="ghost" onClick={async () => {
            try {
              const res = await request(`/api/meetings/${m.id}/files/${transcriptFile.id}?download=true`, { accept: '*/*' })
              const url = URL.createObjectURL(await res.blob())
              const a = document.createElement('a')
              a.href = url
              a.download = transcriptFile.name
              a.click()
              setTimeout(() => URL.revokeObjectURL(url), 1000)
            } catch (e) { toast('error', errorMessage(e)) }
          }}>Descargar original</Button>
        )}>
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <Field id="tr-filter" label="Buscar en la transcripción" className="min-w-[240px] flex-1" value={filter} onChange={(e) => setFilter(e.target.value)} />
            {ctx.canEdit && speakers.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pb-1.5">
                <span className="text-[13px] text-tx-3">Renombrar hablante:</span>
                {speakers.map((s) => (
                  <button key={s} type="button" onClick={() => { setRenaming(s); setNewName(s === 'Hablante no identificado' ? '' : s) }}
                    className="rounded-full border border-line px-2.5 py-0.5 text-[12.5px] text-tx-2 hover:text-ink">{s}</button>
                ))}
              </div>
            )}
          </div>
          <p className="mb-3 text-[12.5px] text-tx-3">
            Los hablantes no se identifican por la voz: «Hablante no identificado» se puede corregir a mano. Las correcciones conservan el texto original.
          </p>
          <ol className="flex flex-col">
            {shown.map((s) => (
              <li key={s.id} id={`seg-${s.id}`}
                className={cx('grid grid-cols-[56px_1fr] gap-3 border-t border-line-2 py-2.5 first:border-t-0', highlight === s.id && 'rounded-xl bg-coral-soft/50 px-2')}>
                <button type="button" onClick={() => seek(s.start_ms)} className="num self-start pt-0.5 text-left text-[12.5px] text-tx-3 hover:text-ink"
                  aria-label={`Ir a ${formatClock(s.start_ms)}`}>{formatClock(s.start_ms)}</button>
                <div className="min-w-0">
                  <p className="text-[12.5px] font-semibold text-tx-2">{s.speaker}{s.edited && <span className="ml-2 font-normal text-tx-3">(corregido)</span>}</p>
                  {editing === s.id ? (
                    <div className="mt-1 flex flex-col gap-2">
                      <label htmlFor={`seg-edit-${s.id}`} className="sr-only">Texto corregido</label>
                      <textarea id={`seg-edit-${s.id}`} rows={3} maxLength={4000} value={draft} onChange={(e) => setDraft(e.target.value)}
                        className="rounded-xl border border-line bg-surface px-3 py-2 text-[14.5px] outline-none focus:border-ink" />
                      <div className="flex gap-2">
                        <Button size="sm" onClick={() => saveEdit(s)} disabled={!draft.trim()}>Guardar</Button>
                        <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancelar</Button>
                      </div>
                    </div>
                  ) : (
                    <p className="text-[14.5px]">
                      {s.text}
                      {ctx.canEdit && <button type="button" className="ml-2 text-[12px] text-tx-3 underline-offset-2 hover:text-ink hover:underline"
                        onClick={() => { setEditing(s.id); setDraft(s.text) }}>Corregir</button>}
                    </p>
                  )}
                  {s.edited && s.original && (
                    <details className="mt-1 text-[12.5px] text-tx-3">
                      <summary className="cursor-pointer">Ver texto original</summary>
                      <p className="mt-1">{s.original}</p>
                    </details>
                  )}
                </div>
              </li>
            ))}
          </ol>
          {shown.length === 0 && <p className="text-sm text-tx-3">Nada coincide con la búsqueda.</p>}
        </Card>
      )}
      {list.length === 0 && !segs.loading && !ctx.canEdit && !hasJob && <EmptyState title="Esta reunión aún no tiene transcripción" />}

      <Dialog open={renaming !== null} onClose={() => setRenaming(null)} title="Renombrar hablante">
        <form onSubmit={rename} className="flex flex-col gap-4">
          <p className="text-sm text-tx-2">Cambia «{renaming}» en toda la transcripción. Hágalo solo si sabe con certeza quién habló.</p>
          <Field id="sp-new" label="Nombre" required maxLength={80} value={newName} onChange={(e) => setNewName(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setRenaming(null)}>Cancelar</Button>
            <Button type="submit" disabled={!newName.trim() || newName.trim() === renaming}>Renombrar</Button>
          </div>
        </form>
      </Dialog>
    </div>
  )
}

/* ---------------------------------------------------------------- live room */

export function RoomTab({ ctx, itemsKey }: { ctx: MeetingCtx; itemsKey: number }) {
  const toast = useToast()
  const { m } = ctx
  const recorder = useRef<MeetingRecorder | null>(null)
  const [local, setLocal] = useState(false) // this browser is capturing
  const [level, setLevel] = useState(0)
  const [busy, setBusy] = useState<string | null>(null)
  const [sent, setSent] = useState(0)
  const [elapsed, setElapsed] = useState(0)
  const [quickKind, setQuickKind] = useState('decision')
  const [quickText, setQuickText] = useState('')
  const [itemsTick, setItemsTick] = useState(0)
  const segs = useApi<MeetingSegment[]>(`/api/meetings/${m.id}/segments?n=${m.segment_count}&s=${sent}`)
  const items = useApi<MeetingItem[]>(`/api/meetings/${m.id}/items?k=${itemsKey}-${itemsTick}`)
  const capture = m.files.find((f) => f.kind === 'captura')
  const missing = missingScopes(m, ['grabacion', 'transcripcion'])
  const { refresh } = ctx

  useEffect(() => () => { recorder.current?.abandon() }, [])
  useEffect(() => {
    if (!local) return
    const started = Date.now() - elapsed * 1000
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500)
    return () => clearInterval(t)
  }, [local]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (m.capture_state !== 'capturing' && m.status !== 'procesando') return
    const t = setInterval(refresh, 6000) // live transcript: new chunks are transcribed as they arrive
    return () => clearInterval(t)
  }, [m.capture_state, m.status, refresh])

  async function control(action: 'start' | 'pause' | 'stop') {
    return api<MeetingDetail>(`/api/meetings/${m.id}/capture`, { method: 'POST', body: { action } })
  }

  async function start() {
    setBusy('start')
    try {
      const d = await control('start')
      const file = d.files.find((f) => f.kind === 'captura')
      const rec = new MeetingRecorder(m.id, file?.chunk_count ?? 0, {
        onLevel: setLevel,
        onUploaded: () => setSent((n) => n + 1),
        onError: (msg) => toast('error', msg),
      })
      try {
        await rec.start()
      } catch (e) {
        await control('pause').catch(() => undefined) // the server must not show "recording" if the microphone never opened
        throw e instanceof DOMException
          ? new Error(e.name === 'NotAllowedError' ? 'El navegador no dio permiso para usar el micrófono.' : 'No se pudo abrir el micrófono.')
          : e
      }
      recorder.current = rec
      setElapsed(Math.floor((file?.duration_ms ?? 0) / 1000))
      setLocal(true)
      ctx.setMeeting(d)
    } catch (e) {
      toast('error', e instanceof ApiError || e instanceof Error ? e.message : errorMessage(e))
      refresh()
    } finally {
      setBusy(null)
    }
  }

  async function finish(action: 'pause' | 'stop') {
    if (action === 'stop' && !window.confirm('¿Terminar la captura? Después no se puede reanudar.')) return
    setBusy(action)
    try {
      if (recorder.current) {
        await recorder.current.release() // the last chunk is delivered before the state changes
        recorder.current = null
      }
      setLocal(false)
      ctx.setMeeting(await control(action))
      if (action === 'stop') toast('success', 'Captura terminada. La transcripción se completa en el servidor.')
    } catch (e) {
      toast('error', errorMessage(e))
      refresh()
    } finally {
      setBusy(null)
    }
  }

  async function quickAdd(e: FormEvent) {
    e.preventDefault()
    try {
      await api(`/api/meetings/${m.id}/items`, { method: 'POST', body: { kind: quickKind, text: quickText.trim() } })
      setQuickText('')
      setItemsTick((t) => t + 1)
    } catch (err) {
      toast('error', errorMessage(err))
    }
  }

  const state = m.capture_state
  const recording = state === 'capturing' && local
  const orphan = state === 'capturing' && !local // open on the server but not in this browser (page reloaded or closed)
  const last = (segs.data ?? []).slice(-25)
  const confirmed = (items.data ?? []).filter((i) => i.review !== 'descartado')

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
      <div className="flex flex-col gap-6">
        <Card>
          <div className="flex flex-col gap-4">
            <div className={cx('flex flex-wrap items-center gap-4 rounded-2xl px-5 py-4',
              recording ? 'bg-coral text-white' : state === 'paused' || orphan ? 'bg-amber-soft text-amber' : 'bg-soft text-tx-2')} role="status" aria-live="polite">
              <span className={cx('size-3.5 rounded-full', recording ? 'animate-pulse bg-white' : 'bg-current opacity-60')} aria-hidden="true" />
              <span className="font-display text-lg font-semibold">
                {recording ? 'Grabando: el micrófono de este equipo está activo'
                  : orphan ? 'La captura quedó abierta, pero este equipo no está grabando'
                    : state === 'paused' ? 'En pausa: no se está grabando'
                      : state === 'stopped' ? 'Captura terminada' : 'Sin grabar'}
              </span>
              {(recording || state === 'paused') && <span className="num ml-auto text-lg">{formatClock(elapsed * 1000)}</span>}
            </div>
            {recording && (
              <div className="h-2 overflow-hidden rounded-full bg-soft" aria-label="Nivel del micrófono" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
                <div className="h-full rounded-full bg-coral transition-[width] duration-100" style={{ width: `${Math.round(level * 100)}%` }} />
              </div>
            )}
            {!ctx.canEdit ? <p className="text-sm text-tx-3">Solo el responsable o quienes pueden editar controlan la captura.</p>
              : missing.length > 0 ? <p className="text-sm text-amber">Antes de grabar, registre el consentimiento para: {missing.map((s) => SCOPE_LABEL[s]).join(', ')} (pestaña Privacidad y acceso).</p>
                : state === 'stopped' ? <p className="text-sm text-tx-3">La captura terminó{capture?.duration_ms ? ` tras ${formatClock(capture.duration_ms)}` : ''}. Revise la transcripción y el resumen.</p>
                  : (
                    <div className="flex flex-wrap gap-2">
                      {!recording && <Button loading={busy === 'start'} disabled={!!busy} onClick={start}>
                        {state === 'none' ? 'Iniciar captura' : orphan ? 'Continuar en este equipo' : 'Reanudar'}
                      </Button>}
                      {(recording || orphan) && <Button variant="secondary" loading={busy === 'pause'} disabled={!!busy} onClick={() => finish('pause')}>Pausar</Button>}
                      {state !== 'none' && <Button variant="danger" loading={busy === 'stop'} disabled={!!busy} onClick={() => finish('stop')}>Detener</Button>}
                    </div>
                  )}
            <p className="text-[12.5px] text-tx-3">
              Avise a los asistentes antes de iniciar. El audio se envía a su servidor cada 15 segundos, cifrado, y se transcribe allí sin pasar por terceros.
              {!m.keep_recordings && ' Su organización no conserva grabaciones: el audio se descarta después de transcribirlo.'}
              {ctx.status && !ctx.status.stt_installed && ' Atención: el motor de transcripción no está instalado; el audio se guarda pero no se transcribirá hasta instalarlo.'}
            </p>
          </div>
        </Card>
        <Card title="Transcripción en vivo">
          {last.length === 0 ? <p className="text-sm text-tx-3">{state === 'none' ? 'Aparecerá aquí cuando empiece la captura.' : 'Esperando el primer fragmento transcrito…'}</p> : (
            <ol className="flex flex-col gap-2">
              {last.map((s) => (
                <li key={s.id} className="grid grid-cols-[52px_1fr] gap-3 text-[14.5px]">
                  <span className="num pt-0.5 text-[12.5px] text-tx-3">{formatClock(s.start_ms)}</span>
                  <span>{s.text}</span>
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>
      <Card title="Durante la reunión">
        {ctx.canEdit && (
          <form onSubmit={quickAdd} className="mb-4 flex flex-col gap-2">
            <Select id="qa-kind" label="Registrar" value={quickKind} onChange={setQuickKind}
              options={['decision', 'compromiso', 'tema', 'riesgo', 'pregunta'].map((k) => ({ value: k, label: ITEM_KIND_LABEL[k as keyof typeof ITEM_KIND_LABEL] }))} />
            <label htmlFor="qa-text" className="sr-only">Texto</label>
            <textarea id="qa-text" rows={2} maxLength={2000} value={quickText} onChange={(e) => setQuickText(e.target.value)} placeholder="Escriba lo que se acordó…"
              className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[14.5px] outline-none placeholder:text-tx-3 focus:border-ink" />
            <Button type="submit" size="sm" className="self-end" disabled={!quickText.trim()}>Añadir</Button>
          </form>
        )}
        {confirmed.length === 0 ? <p className="text-[13px] text-tx-3">Temas, decisiones y compromisos registrados aparecerán aquí.</p> : (
          <ul className="flex flex-col gap-2 text-sm">
            {confirmed.map((i) => (
              <li key={i.id} className="rounded-xl border border-line px-3 py-2">
                <span className="text-[12px] font-medium text-tx-3">{ITEM_KIND_LABEL[i.kind]}{i.review === 'propuesto' ? ' · propuesta IA' : ''}</span>
                <span className="block">{i.text}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- reports */

export function ExportButtons({ report }: { report: MeetingReportInfo }) {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  async function get(format: 'pdf' | 'docx' | 'xlsx') {
    setBusy(format)
    try {
      const base = (report.meeting_title ?? 'reunion').replace(/[^\p{L}\p{N} _-]/gu, '').trim().slice(0, 60) || 'reunion'
      await download(`/api/meetings/${report.meeting_id}/reports/${report.id}/export?format=${format}`, `${base} - ${report.template_title}.${format}`)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <span className="flex gap-1.5">
      {(['pdf', 'docx', 'xlsx'] as const).map((f) => (
        <Button key={f} size="sm" variant="secondary" loading={busy === f} onClick={() => get(f)}>{f.toUpperCase()}</Button>
      ))}
    </span>
  )
}


const TEMPLATES: Array<{ key: ReportTemplate; title: string; text: string }> = [
  { key: 'minuta', title: 'Minuta', text: 'Resumen, decisiones y compromisos, en una página.' },
  { key: 'ejecutivo', title: 'Informe ejecutivo', text: 'Lo esencial para quien no asistió.' },
  { key: 'detallado', title: 'Informe detallado', text: 'Todas las secciones, incluidas las propuestas de IA marcadas como tales.' },
  { key: 'acta', title: 'Acta formal', text: 'Participantes, consentimiento, desarrollo y acuerdos.' },
  { key: 'compromisos', title: 'Informe de compromisos', text: 'Responsables, fechas y estado.' },
  { key: 'decisiones', title: 'Seguimiento de decisiones', text: 'Decisiones acordadas, propuestas y pendientes.' },
  { key: 'riesgos', title: 'Informe de riesgos', text: 'Riesgos y preguntas abiertas.' },
  { key: 'direccion', title: 'Resumen para dirección', text: 'Breve: decisiones, riesgos y compromisos clave.' },
  { key: 'departamento', title: 'Resumen por departamento', text: 'Compromisos agrupados por el departamento del responsable.' },
]

export function ReportsPane({ ctx }: { ctx: MeetingCtx }) {
  const toast = useToast()
  const list = useApi<MeetingReportInfo[]>(`/api/meetings/${ctx.m.id}/reports`)
  const [template, setTemplate] = useState<ReportTemplate>('minuta')
  const [busy, setBusy] = useState(false)

  async function generate() {
    setBusy(true)
    try {
      const r = await api<MeetingReportInfo>(`/api/meetings/${ctx.m.id}/reports`, { method: 'POST', body: { template } })
      list.setData([r, ...(list.data ?? [])])
      toast('success', 'Informe generado.')
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove(r: MeetingReportInfo) {
    if (!window.confirm('¿Eliminar este informe?')) return
    try {
      await api(`/api/meetings/${ctx.m.id}/reports/${r.id}`, { method: 'DELETE' })
      list.setData((list.data ?? []).filter((x) => x.id !== r.id))
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_1fr]">
      {ctx.canEdit && (
        <Card title="Generar informe">
          <fieldset className="grid gap-2 sm:grid-cols-2">
            <legend className="sr-only">Formato</legend>
            {TEMPLATES.map((t) => (
              <label key={t.key} className={cx('flex cursor-pointer flex-col gap-0.5 rounded-xl border px-3.5 py-2.5', template === t.key ? 'border-ink' : 'border-line hover:bg-soft')}>
                <span className="flex items-center gap-2 text-sm font-medium">
                  <input type="radio" name="tpl" className="accent-[var(--coral)]" checked={template === t.key} onChange={() => setTemplate(t.key)} />{t.title}
                </span>
                <span className="text-[12.5px] text-tx-3">{t.text}</span>
              </label>
            ))}
          </fieldset>
          <p className="mt-3 text-[12.5px] text-tx-3">
            El informe es una foto del momento en que se genera. Solo presenta como hechos lo confirmado por una persona; las interpretaciones de la IA van marcadas.
            Usa la plantilla corporativa de su organización.
          </p>
          <Button className="mt-4" loading={busy} onClick={generate}>Generar</Button>
        </Card>
      )}
      <Card title="Informes de esta reunión">
        {list.loading && !list.data ? <LoadingRows /> : list.error ? <ErrorState message={list.error} onRetry={list.reload} /> :
          (list.data ?? []).length === 0 ? <p className="text-sm text-tx-3">Aún no hay informes.</p> : (
            <ul className="divide-y divide-line-2">
              {list.data!.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                  <span>
                    <span className="block text-sm font-medium">{r.template_title}</span>
                    <span className="block text-[12.5px] text-tx-3">{formatDateTime(r.created_at)}{r.created_by_name ? ` · ${r.created_by_name}` : ''}</span>
                  </span>
                  <span className="flex items-center gap-1.5">
                    <ExportButtons report={{ ...r, meeting_title: r.meeting_title ?? ctx.m.title }} />
                    {ctx.canEdit && <Button size="sm" variant="ghost" onClick={() => remove(r)} aria-label={`Eliminar ${r.template_title}`}>✕</Button>}
                  </span>
                </li>
              ))}
            </ul>
          )}
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- contextual chat */

let seq = 0
const localId = () => `mlocal-${++seq}`

export function AskTab({ ctx }: { ctx: MeetingCtx }) {
  const toast = useToast()
  const { m } = ctx
  const history = useApi<{ messages: ChatMsg[] }>(`/api/meetings/${m.id}/chat`)
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [draft, setDraft] = useState('')
  const [streaming, setStreaming] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const blocker = aiBlocker(m, ctx.status) ?? (m.segment_count === 0 && Object.keys(m.sections).length === 0 ? 'Primero se necesita la transcripción o un resumen.' : null)

  useEffect(() => { if (history.data) setMessages(history.data.messages) }, [history.data])
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages])
  useEffect(() => () => abort.current?.abort(), [])

  const patchLast = (fn: (x: ChatMsg) => ChatMsg) => setMessages((all) => [...all.slice(0, -1), fn(all[all.length - 1])])

  async function send(e: FormEvent) {
    e.preventDefault()
    const content = draft.trim()
    if (!content || streaming) return
    const now = new Date().toISOString()
    const user: ChatMsg = { id: localId(), role: 'user', status: 'complete', created_at: now, text: content, sources: [], citations: [], redactions: 0 }
    const pending: ChatMsg = { id: localId(), role: 'assistant', status: 'streaming', created_at: now, text: '', sources: [], citations: [], redactions: 0 }
    setMessages((all) => [...all, user, pending])
    setDraft('')
    setStreaming(true)
    const ctrl = new AbortController()
    abort.current = ctrl
    try {
      const res = await request(`/api/meetings/${m.id}/chat`, { method: 'POST', signal: ctrl.signal, accept: 'text/event-stream', body: { content } })
      await readEvents(res, (event, data) => {
        const d = data as Record<string, unknown>
        if (event === 'meta') {
          const sources = d.sources as Source[]
          const redactions = d.redactions as number
          setMessages((all) => all.map((x) => (x.id === user.id ? { ...x, redactions } : x.id === pending.id ? { ...x, sources } : x)))
        } else if (event === 'delta') patchLast((x) => ({ ...x, text: x.text + (d.text as string) }))
        else if (event === 'reset') patchLast((x) => ({ ...x, text: '' }))
        else if (event === 'done') patchLast(() => d as unknown as ChatMsg)
        else if (event === 'error') patchLast((x) => ({ ...x, status: 'error', text: d.message as string }))
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') patchLast((x) => ({ ...x, status: x.text ? 'complete' : 'error', text: x.text || 'Respuesta detenida.' }))
      else patchLast((x) => ({ ...x, status: 'error', text: errorMessage(err) }))
    } finally {
      setStreaming(false)
      abort.current = null
    }
  }

  async function clear() {
    if (!window.confirm('¿Borrar esta conversación sobre la reunión?')) return
    try {
      await api(`/api/meetings/${m.id}/chat`, { method: 'DELETE' })
      setMessages([])
    } catch (err) {
      toast('error', errorMessage(err))
    }
  }

  if (history.loading && !history.data) return <LoadingRows rows={4} />
  if (history.error) return <ErrorState message={history.error} onRetry={history.reload} />
  return (
    <Card title="Preguntar sobre esta reunión" action={messages.length > 0 && <Button size="sm" variant="ghost" onClick={clear} disabled={streaming}>Borrar conversación</Button>}>
      <p className="mb-4 text-[13px] text-tx-3">
        Responde solo con lo que consta en esta reunión (transcripción, resúmenes y elementos registrados), la reunión anterior de la serie y los documentos vinculados,
        indicando el minuto. Lo que no esté registrado, lo dirá. La conversación es privada.
      </p>
      {messages.length === 0 ? (
        <p className="py-6 text-center text-sm text-tx-3">Por ejemplo: «¿Qué se decidió sobre el presupuesto y quién quedó a cargo?»</p>
      ) : (
        <div className="mb-4 flex flex-col gap-4">
          {messages.map((x) => x.role === 'user' ? (
            <div key={x.id} className="flex flex-col items-end gap-1">
              <div className="max-w-[80%] whitespace-pre-wrap rounded-[18px_18px_6px_18px] bg-inverse px-4 py-2 text-[14.5px] text-inverse-tx">{x.text}</div>
              {x.redactions > 0 && <span className="text-[12px] text-tx-3">Se ocultaron {x.redactions} dato(s) sensible(s) antes de enviar.</span>}
            </div>
          ) : (
            <div key={x.id} className="max-w-[92%]">
              <div className="mb-1 flex items-center gap-2 text-[13px] font-semibold">
                <PulseMark live={x.status === 'streaming'} size={14} /> Corpus
                {x.status === 'error' && <Badge tone="bad">Error</Badge>}
                {x.status === 'refused' && <Badge tone="warn">Sin respuesta</Badge>}
              </div>
              {x.status === 'streaming' && !x.text ? <p className="text-sm text-tx-3">Leyendo la reunión…</p>
                : x.status === 'error' ? <p className="text-sm text-coral-ink">{x.text}</p>
                  : <div className="text-[14.5px]"><Markdown text={x.text} /></div>}
              {x.status !== 'streaming' && x.sources.some((s) => s.cited) && (
                <p className="mt-1.5 text-[12px] text-tx-3">Fuentes: {x.sources.filter((s) => s.cited).map((s) => s.title).join(' · ')}</p>
              )}
            </div>
          ))}
          <div ref={end} />
        </div>
      )}
      {blocker ? <p className="text-sm text-tx-3">{blocker}</p> : (
        <form onSubmit={send} className="flex items-end gap-2">
          <label htmlFor="ask" className="sr-only">Pregunta sobre la reunión</label>
          <textarea id="ask" rows={2} maxLength={4000} value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form?.requestSubmit() } }}
            className="flex-1 rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" placeholder="Escriba su pregunta…" />
          {streaming ? <Button type="button" variant="danger" onClick={() => abort.current?.abort()}>Detener</Button>
            : <Button type="submit" disabled={!draft.trim()}>Preguntar</Button>}
        </form>
      )}
    </Card>
  )
}

/* ---------------------------------------------------------------- privacy and access */

export function PrivacyTab({ ctx, onDeleted }: { ctx: MeetingCtx; onDeleted: () => void }) {
  const toast = useToast()
  const { m } = ctx
  const people = useApi<Person[]>(ctx.canEdit ? '/api/meetings/people' : null)
  const docs = useApi<DocumentItem[]>(ctx.canEdit ? '/api/documents' : null)
  const [scopes, setScopes] = useState<ConsentScope[]>([])
  const [method, setMethod] = useState('verbal')
  const [note, setNote] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pName, setPName] = useState('')
  const [pUser, setPUser] = useState('')
  const [pSpeaker, setPSpeaker] = useState('')
  const [shareUser, setShareUser] = useState('')
  const [shareRole, setShareRole] = useState('viewer')
  const [docId, setDocId] = useState('')

  async function run(fn: () => Promise<MeetingDetail | unknown>, done?: string) {
    try {
      const d = await fn()
      if (d && typeof d === 'object' && 'consents' in d) ctx.setMeeting(d as MeetingDetail)
      if (done) toast('success', done)
      return true
    } catch (e) {
      toast('error', errorMessage(e))
      return false
    }
  }

  async function declare(e: FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      ctx.setMeeting(await api<MeetingDetail>(`/api/meetings/${m.id}/consents`, { method: 'POST', body: { scopes, method, note: note.trim() || null, confirm: true } }))
      setScopes([]); setNote(''); setConfirm(false)
      toast('success', 'Consentimiento registrado.')
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  const speakers = [...new Set(m.participants.map((p) => p.speaker).filter(Boolean))] as string[]
  const shareable = (people.data ?? []).filter((p) => p.id !== m.owner_id && !m.access.some((a) => a.user_id === p.id))
  const linkable = (docs.data ?? []).filter((d) => !m.documents.some((x) => x.id === d.id))

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Consentimiento">
        <p className="mb-3 text-sm text-tx-2">
          Lo declarado queda registrado a nombre de quien lo declara, con fecha y versión del aviso ({ctx.status?.notice_version ?? '—'}). No se puede modificar ni borrar.
        </p>
        <div className="mb-3 flex flex-wrap gap-1.5">
          {(['grabacion', 'transcripcion', 'analisis_ia'] as ConsentScope[]).map((s) => (
            <Badge key={s} tone={m.consented_scopes.includes(s) ? 'good' : 'neutral'}>{m.consented_scopes.includes(s) ? '✓' : '—'} {SCOPE_LABEL[s]}</Badge>
          ))}
        </div>
        {m.consents.length > 0 && (
          <ul className="mb-4 divide-y divide-line-2 text-[13px]">
            {m.consents.map((c) => (
              <li key={c.id} className="py-2">
                {c.scopes.map((s) => SCOPE_LABEL[s]).join(', ')} · {CONSENT_METHOD_LABEL[c.method as keyof typeof CONSENT_METHOD_LABEL] ?? c.method}
                <span className="block text-tx-3">{c.declared_by_name ?? '—'} · {formatDateTime(c.declared_at)}{c.note ? ` · ${c.note}` : ''}</span>
              </li>
            ))}
          </ul>
        )}
        {ctx.canEdit && missingScopes(m, ['grabacion', 'transcripcion', 'analisis_ia']).length > 0 && (
          <form onSubmit={declare} className="flex flex-col gap-3 border-t border-line pt-4">
            <p className="text-sm font-medium">Declarar consentimiento adicional</p>
            {missingScopes(m, ['grabacion', 'transcripcion', 'analisis_ia']).map((s) => (
              <label key={s} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-[var(--coral)]" checked={scopes.includes(s)}
                  onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />{SCOPE_LABEL[s]}
              </label>
            ))}
            <Select id="pv-method" label="¿Cómo se obtuvo?" value={method} onChange={setMethod}
              options={Object.entries(CONSENT_METHOD_LABEL).map(([value, label]) => ({ value, label }))} />
            <Field id="pv-note" label="Nota (opcional)" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
              Confirmo que los participantes fueron informados y aceptaron lo indicado.
            </label>
            <FormError message={error} />
            <Button type="submit" size="sm" className="self-end" disabled={!scopes.length || !confirm}>Registrar</Button>
          </form>
        )}
      </Card>

      <Card title="Participantes">
        {m.participants.length === 0 ? <p className="mb-3 text-sm text-tx-3">Sin participantes registrados.</p> : (
          <ul className="mb-4 divide-y divide-line-2 text-sm">
            {m.participants.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-2 py-2">
                <span>{p.name}{p.speaker && p.speaker !== p.name && <span className="text-tx-3"> · en la transcripción: «{p.speaker}»</span>}
                  {p.user_id && <span className="ml-1.5"><Badge>Colega</Badge></span>}</span>
                {ctx.canEdit && <Button size="sm" variant="ghost" aria-label={`Quitar a ${p.name}`}
                  onClick={() => run(() => api<MeetingDetail>(`/api/meetings/${m.id}/participants/${p.id}`, { method: 'DELETE' }))}>✕</Button>}
              </li>
            ))}
          </ul>
        )}
        {ctx.canEdit && (
          <form className="flex flex-col gap-3 border-t border-line pt-4" onSubmit={async (e) => {
            e.preventDefault()
            if (await run(() => api<MeetingDetail>(`/api/meetings/${m.id}/participants`, { method: 'POST',
              body: { name: pUser ? null : pName.trim() || null, user_id: pUser || null, speaker: pSpeaker || null } }))) {
              setPName(''); setPUser(''); setPSpeaker('')
            }
          }}>
            <div className="grid gap-3 sm:grid-cols-2">
              <Select id="pp-user" label="Colega" value={pUser} onChange={setPUser}
                options={[{ value: '', label: 'Persona externa' }, ...(people.data ?? []).map((p) => ({ value: p.id, label: p.full_name }))]} />
              {!pUser && <Field id="pp-name" label="Nombre" maxLength={120} value={pName} onChange={(e) => setPName(e.target.value)} />}
              {speakers.length > 0 && (
                <Select id="pp-speaker" label="Etiqueta en la transcripción" value={pSpeaker} onChange={setPSpeaker}
                  options={[{ value: '', label: 'Ninguna' }, ...speakers.map((s) => ({ value: s, label: s }))]} />
              )}
            </div>
            <Button type="submit" size="sm" variant="secondary" className="self-end" disabled={!pUser && !pName.trim()}>Añadir participante</Button>
          </form>
        )}
      </Card>

      <Card title="Quién tiene acceso">
        <p className="mb-3 text-sm text-tx-2">
          Solo usted{m.role !== 'owner' && m.owner_name ? ` (y ${m.owner_name}, responsable)` : ''} y las personas de esta lista ven la reunión. Los administradores solo ven metadatos.
        </p>
        <ul className="mb-4 divide-y divide-line-2 text-sm">
          <li className="flex items-center justify-between py-2"><span>{m.owner_name ?? 'Responsable'}</span><Badge>{MEETING_ROLE_LABEL.owner}</Badge></li>
          {m.access.map((a) => (
            <li key={a.user_id} className="flex items-center justify-between gap-2 py-2">
              <span>{a.full_name}</span>
              <span className="flex items-center gap-1.5">
                <Badge>{MEETING_ROLE_LABEL[a.role]}</Badge>
                {m.role === 'owner' && <Button size="sm" variant="ghost" aria-label={`Quitar acceso a ${a.full_name}`}
                  onClick={() => run(() => api<MeetingDetail>(`/api/meetings/${m.id}/access/${a.user_id}`, { method: 'DELETE' }), 'Acceso retirado.')}>✕</Button>}
              </span>
            </li>
          ))}
        </ul>
        {m.role === 'owner' && (
          <form className="flex flex-wrap items-end gap-3 border-t border-line pt-4" onSubmit={async (e) => {
            e.preventDefault()
            if (await run(() => api<MeetingDetail>(`/api/meetings/${m.id}/access`, { method: 'POST', body: { user_id: shareUser, role: shareRole } }), 'Reunión compartida.')) setShareUser('')
          }}>
            <Select id="sh-user" label="Compartir con" className="min-w-[200px] flex-1" value={shareUser} onChange={setShareUser}
              options={[{ value: '', label: 'Elija un colega' }, ...shareable.map((p) => ({ value: p.id, label: p.full_name }))]} />
            <Select id="sh-role" label="Permiso" value={shareRole} onChange={setShareRole}
              options={[{ value: 'viewer', label: MEETING_ROLE_LABEL.viewer }, { value: 'editor', label: MEETING_ROLE_LABEL.editor }]} />
            <Button type="submit" size="sm" disabled={!shareUser}>Compartir</Button>
          </form>
        )}
      </Card>

      <Card title="Documentos vinculados">
        <p className="mb-3 text-sm text-tx-2">Sirven de contexto para «Preguntar». Cada persona solo usa los que ella misma puede ver.</p>
        {m.documents.length === 0 ? <p className="mb-3 text-sm text-tx-3">Ninguno.</p> : (
          <ul className="mb-4 divide-y divide-line-2 text-sm">
            {m.documents.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-2 py-2">
                <span>{d.title}</span>
                {ctx.canEdit && <Button size="sm" variant="ghost" aria-label={`Desvincular ${d.title}`}
                  onClick={() => run(() => api<MeetingDetail>(`/api/meetings/${m.id}/documents/${d.id}`, { method: 'DELETE' }))}>✕</Button>}
              </li>
            ))}
          </ul>
        )}
        {ctx.canEdit && (
          <form className="flex items-end gap-3 border-t border-line pt-4" onSubmit={async (e) => {
            e.preventDefault()
            if (await run(() => api<MeetingDetail>(`/api/meetings/${m.id}/documents`, { method: 'POST', body: { document_id: docId } }))) setDocId('')
          }}>
            <Select id="dl-doc" label="Vincular documento" className="min-w-[200px] flex-1" value={docId} onChange={setDocId}
              options={[{ value: '', label: linkable.length ? 'Elija un documento' : 'No hay documentos disponibles' }, ...linkable.map((d) => ({ value: d.id, label: d.title }))]} />
            <Button type="submit" size="sm" variant="secondary" disabled={!docId}>Vincular</Button>
          </form>
        )}
      </Card>

      <Card title="Archivos y conservación" className="lg:col-span-2">
        <p className="mb-3 text-sm text-tx-2">
          Grabaciones y transcripciones se guardan cifradas. Cada tipo de dato se elimina al vencer el plazo que fijó la organización
          {m.keep_recordings ? '' : '; su organización no conserva grabaciones'}. Reproducciones y descargas quedan en la auditoría.
        </p>
        {m.files.length === 0 ? <p className="text-sm text-tx-3">Sin archivos.</p> : (
          <ul className="divide-y divide-line-2 text-sm">
            {m.files.map((f) => (
              <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>{f.name} <span className="text-tx-3">· {f.file_type.toUpperCase()} · {formatBytes(f.size_bytes)} · {formatRelative(f.created_at)}</span></span>
                {f.purged_at ? <Badge>Eliminado {formatDateTime(f.purged_at)}</Badge> : <Badge tone="good">Disponible</Badge>}
              </li>
            ))}
          </ul>
        )}
        {m.role === 'owner' && (
          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <p className="text-sm text-tx-2">Eliminar la reunión borra la grabación, la transcripción, los informes y los elementos registrados.</p>
            <Button variant="danger" onClick={async () => {
              if (!window.confirm('¿Eliminar esta reunión y todo su contenido? No se puede deshacer.')) return
              if (await run(() => api(`/api/meetings/${m.id}`, { method: 'DELETE' }), 'Reunión eliminada.')) onDeleted()
            }}>Eliminar reunión</Button>
          </div>
        )}
      </Card>
    </div>
  )
}
