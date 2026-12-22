import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import Markdown from '../components/Markdown'
import { Badge, Button, cx, Dialog, ErrorState, Field, LoadingRows, PulseMark } from '../components/ui'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api, ApiError, download, readEvents, request } from '../services/api'
import type { ChatMsg, ChatStatus, Conversation, ConversationDetail, DocumentItem, KnowledgeBase, Source } from '../types/api'
import { CLASSIFICATION_LABEL, formatRelative } from '../utils/format'

const SUGGESTIONS = [
  'Explícame qué puedes hacer con los documentos de la empresa y qué no.',
  'Resume en cinco puntos la política o el procedimiento sobre ',
  'Redacta un correo claro y breve para informar al equipo que ',
]

let localSeq = 0
const localId = () => `local-${++localSeq}`

function SourcesPanel({ msg, highlight }: { msg: ChatMsg | null; highlight: number | null }) {
  const sources = msg?.sources ?? []
  return (
    <aside className="hidden flex-col gap-3 xl:flex">
      <div className="rounded-[18px] border border-line bg-surface p-4">
        <h2 className="mb-2 text-[12.5px] font-semibold text-tx-3">De dónde sale</h2>
        {sources.length === 0 ? (
          <p className="text-[13px] text-tx-3">
            {msg ? 'Esta respuesta no usó documentos de la organización.' : 'Aquí verá los documentos que respalden cada respuesta.'}
          </p>
        ) : (
          <ul className="flex flex-col">
            {sources.map((s) => {
              const quotes = msg?.citations.filter((c) => c.n === s.n) ?? []
              return (
                <li key={s.n} id={`src-${s.n}`}
                  className={cx('border-t border-line-2 py-2.5 first:border-t-0', highlight === s.n && 'rounded-xl bg-coral-soft/60 px-2')}>
                  <div className="flex items-start gap-2.5">
                    <span className={cx('mt-0.5 grid size-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold',
                      s.cited ? 'bg-coral text-white' : 'bg-soft text-tx-3')}>{s.n}</span>
                    <div className="min-w-0">
                      <p className="truncate text-[13px] font-medium">{s.title}</p>
                      <p className="text-[12px] text-tx-3">
                        {s.page ? `Página ${s.page}` : 'Fragmento'} · {s.cited ? 'citado' : 'consultado, no citado'}
                      </p>
                      {quotes.slice(0, 2).map((q, i) => (
                        <blockquote key={i} className="mt-1.5 border-l-2 border-coral pl-2 text-[12.5px] text-tx-2">
                          «{q.cited_text}»
                        </blockquote>
                      ))}
                    </div>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </div>
      <div className="rounded-[18px] border border-line bg-surface p-4 text-[12.5px] text-tx-3">
        <p className="mb-1 font-semibold text-tx-2">Cómo se protege su información</p>
        Solo se consultan documentos que usted puede ver; los restringidos nunca salen de la plataforma y las
        contraseñas, claves y números de tarjeta se ocultan antes de enviar. Sus conversaciones se guardan cifradas y
        solo usted puede verlas.
      </div>
    </aside>
  )
}

function MessageView({ m, onCite }: { m: ChatMsg; onCite: (n: number) => void }) {
  if (m.role === 'user') {
    return (
      <div className="flex flex-col items-end gap-1">
        {(m.attachments?.length || m.knowledge_base) ? (
          <div className="flex max-w-[78%] flex-wrap justify-end gap-1.5">
            {m.knowledge_base && <Badge>Base: {m.knowledge_base}</Badge>}
            {m.attachments?.map((a) => <Badge key={a.id}>📎 {a.title}</Badge>)}
          </div>
        ) : null}
        <div className="max-w-[78%] whitespace-pre-wrap rounded-[20px_20px_6px_20px] bg-inverse px-4 py-2.5 text-[14.5px] text-inverse-tx">
          {m.text}
        </div>
        {m.redactions > 0 && (
          <span className="text-[12px] text-tx-3">
            Se ocultaron {m.redactions} {m.redactions === 1 ? 'dato sensible' : 'datos sensibles'} antes de enviar.
          </span>
        )}
      </div>
    )
  }
  const streaming = m.status === 'streaming'
  return (
    <div className="max-w-[92%]">
      <div className="mb-1.5 flex items-center gap-2 text-[13px] font-semibold">
        <PulseMark live={streaming} size={14} /> Corpus
        {m.status === 'refused' && <Badge tone="warn">Sin respuesta</Badge>}
        {m.status === 'error' && <Badge tone="bad">Error</Badge>}
      </div>
      {streaming && !m.text ? (
        <p className="text-[14.5px] text-tx-3">{m.sources.length ? `Leyendo ${m.sources.length} fragmentos de documentos…` : 'Pensando…'}</p>
      ) : m.status === 'error' ? (
        <p className="text-[14.5px] text-coral-ink">{m.text}</p>
      ) : (
        <div className="text-[14.5px]">
          <Markdown text={m.text} onCite={onCite} />
          {streaming && <span className="ml-0.5 inline-block h-[18px] w-[3px] animate-pulse rounded-sm bg-coral align-[-3px]" />}
        </div>
      )}
      {!streaming && m.sources.some((s) => s.cited) && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {m.sources.filter((s) => s.cited).map((s) => (
            <button key={s.n} type="button" onClick={() => onCite(s.n)}
              className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-[12px] text-tx-2 hover:text-ink">
              <span className="font-semibold text-coral-ink">{s.n}</span>
              <span className="max-w-[220px] truncate">{s.title}{s.page ? ` · p. ${s.page}` : ''}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default function Assistant() {
  const { can } = useAuth()
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const activeId = params.get('c')
  const status = useApi<ChatStatus>('/api/chat/status')
  const convs = useApi<Conversation[]>('/api/chat/conversations')
  const bases = useApi<KnowledgeBase[]>('/api/knowledge-bases')
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [loadingConv, setLoadingConv] = useState(false)
  const [convError, setConvError] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [scope, setScope] = useState('all') // 'all' | 'none' | 'kb:<id>'
  const [attached, setAttached] = useState<Array<{ id: string; title: string }>>([])
  const [attachOpen, setAttachOpen] = useState(false)
  const [streaming, setStreaming] = useState(false)
  const [focusMsg, setFocusMsg] = useState<ChatMsg | null>(null)
  const [highlight, setHighlight] = useState<number | null>(null)
  const [showList, setShowList] = useState(false)
  const [renaming, setRenaming] = useState<Conversation | null>(null)
  const [newTitle, setNewTitle] = useState('')
  const abortRef = useRef<AbortController | null>(null)
  const skipLoadRef = useRef<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // Load the selected conversation (skipped right after we created it while streaming)
  useEffect(() => {
    if (!activeId) {
      setMessages([])
      setFocusMsg(null)
      return
    }
    if (skipLoadRef.current === activeId) {
      skipLoadRef.current = null // only skip the reload triggered by our own navigation
      return
    }
    let alive = true
    setLoadingConv(true)
    setConvError(null)
    api<ConversationDetail>(`/api/chat/conversations/${encodeURIComponent(activeId)}`)
      .then((d) => {
        if (!alive) return
        setMessages(d.messages)
        setFocusMsg([...d.messages].reverse().find((m) => m.role === 'assistant') ?? null)
      })
      .catch((e) => alive && setConvError(errorMessage(e)))
      .finally(() => alive && setLoadingConv(false))
    return () => {
      alive = false
    }
  }, [activeId])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  const patchLast = useCallback((fn: (m: ChatMsg) => ChatMsg) => {
    setMessages((all) => {
      const copy = [...all]
      copy[copy.length - 1] = fn(copy[copy.length - 1])
      return copy
    })
  }, [])

  async function send(text: string) {
    const content = text.trim()
    if (!content || streaming) return
    const now = new Date().toISOString()
    const kbId = scope.startsWith('kb:') ? scope.slice(3) : null
    const userMsg: ChatMsg = { id: localId(), role: 'user', status: 'complete', created_at: now, text: content, sources: [], citations: [], redactions: 0,
      attachments: attached, knowledge_base: kbId ? bases.data?.find((b) => b.id === kbId)?.name ?? null : null }
    const pending: ChatMsg = { id: localId(), role: 'assistant', status: 'streaming', created_at: now, text: '', sources: [], citations: [], redactions: 0 }
    setMessages((all) => [...all, userMsg, pending])
    setDraft('')
    setAttached([])
    setStreaming(true)
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      const res = await request('/api/chat/messages', {
        method: 'POST', signal: ctrl.signal, accept: 'text/event-stream',
        body: { content, use_documents: scope !== 'none', attachments: attached.map((a) => a.id),
          ...(kbId && attached.length === 0 ? { knowledge_base_id: kbId } : {}), ...(activeId ? { conversation_id: activeId } : {}) },
      })
      await readEvents(res, (event, data) => {
        const d = data as Record<string, unknown>
        if (event === 'meta') {
          const sources = d.sources as Source[]
          const redactions = d.redactions as number
          setMessages((all) => all.map((m) => (m.id === userMsg.id ? { ...m, redactions } : m.id === pending.id ? { ...m, sources } : m)))
          if (d.created) {
            const id = d.conversation_id as string
            skipLoadRef.current = id
            setParams({ c: id }, { replace: true })
            convs.reload()
          }
        } else if (event === 'delta') {
          patchLast((m) => ({ ...m, text: m.text + (d.text as string) }))
        } else if (event === 'reset') {
          patchLast((m) => ({ ...m, text: '' }))
        } else if (event === 'done') {
          const final = d as unknown as ChatMsg
          patchLast(() => final)
          setFocusMsg(final)
        } else if (event === 'error') {
          patchLast((m) => ({ ...m, status: 'error', text: d.message as string }))
        }
      })
      convs.reload()
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') {
        patchLast((m) => ({ ...m, status: m.text ? 'complete' : 'error', text: m.text ? `${m.text}\n\n*(Respuesta detenida)*` : 'Respuesta detenida.' }))
      } else {
        patchLast((m) => ({ ...m, status: 'error', text: errorMessage(e) }))
        if (e instanceof ApiError && e.code === 'ai_disabled') status.reload()
      }
    } finally {
      setStreaming(false)
      abortRef.current = null
      inputRef.current?.focus()
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send(draft)
    }
  }

  function cite(msg: ChatMsg, n: number) {
    setFocusMsg(msg)
    setHighlight(n)
    setTimeout(() => document.getElementById(`src-${n}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50)
  }

  async function remove(c: Conversation) {
    try {
      await api(`/api/chat/conversations/${encodeURIComponent(c.id)}`, { method: 'DELETE' })
      toast('success', 'Conversación eliminada.')
      if (c.id === activeId) setParams({})
      convs.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  if (status.loading) return <LoadingRows rows={4} />
  if (status.error) return <ErrorState message={status.error} onRetry={status.reload} />
  const st = status.data!

  if (!st.enabled) {
    return (
      <div className="mx-auto max-w-xl rounded-[24px] border border-line bg-surface p-8 text-center">
        <div className="flex justify-center"><PulseMark size={28} /></div>
        <h1 className="mt-4 font-display text-2xl font-semibold tracking-tight">El asistente aún no está habilitado</h1>
        <p className="mt-2 text-[15px] text-tx-2">
          Para usarlo, un propietario de la organización debe autorizar el envío de información a {st.provider} y
          definir qué documentos puede consultar.
        </p>
        {can('ai:configure') ? (
          <Link to="/admin?tab=ia" className="mt-5 inline-flex h-10 items-center rounded-full bg-inverse px-5 text-sm font-medium text-inverse-tx">
            Revisar y autorizar
          </Link>
        ) : (
          <p className="mt-4 text-[13px] text-tx-3">Pida a un propietario que lo habilite desde Administración › IA.</p>
        )}
      </div>
    )
  }

  const list = convs.data ?? []
  return (
    <div className="grid gap-5 pb-36 lg:grid-cols-[250px_1fr] xl:grid-cols-[250px_1fr_320px]">
      {/* Conversations */}
      <nav aria-label="Conversaciones" className={cx('flex-col gap-2 lg:flex', showList ? 'flex' : 'hidden')}>
        <Button variant="secondary" onClick={() => { setParams({}); setShowList(false); inputRef.current?.focus() }}>
          Nueva conversación
        </Button>
        {convs.loading ? <LoadingRows rows={3} /> : list.length === 0 ? (
          <p className="px-2 py-3 text-[13px] text-tx-3">Aún no tiene conversaciones.</p>
        ) : (
          <ul className="flex max-h-[calc(100dvh-260px)] flex-col gap-0.5 overflow-y-auto">
            {list.map((c) => (
              <li key={c.id} className={cx('group flex items-center rounded-xl', c.id === activeId ? 'bg-surface shadow-sm' : 'hover:bg-surface/60')}>
                <button type="button" onClick={() => { setParams({ c: c.id }); setShowList(false) }}
                  className="min-w-0 flex-1 px-3 py-2 text-left">
                  <span className="block truncate text-[13.5px] font-medium">{c.title}</span>
                  <span className="block text-[12px] text-tx-3">{formatRelative(c.updated_at)}</span>
                </button>
                <button type="button" aria-label={`Renombrar «${c.title}»`} title="Renombrar"
                  onClick={() => { setRenaming(c); setNewTitle(c.title) }}
                  className="hidden size-7 place-items-center rounded-full text-tx-3 hover:bg-soft hover:text-ink group-hover:grid group-focus-within:grid">✎</button>
                <button type="button" aria-label={`Eliminar «${c.title}»`} title="Eliminar"
                  onClick={() => { if (window.confirm('¿Eliminar esta conversación? No se puede deshacer.')) void remove(c) }}
                  className="mr-1 hidden size-7 place-items-center rounded-full text-tx-3 hover:bg-coral-soft hover:text-coral-ink group-hover:grid group-focus-within:grid">✕</button>
              </li>
            ))}
          </ul>
        )}
      </nav>

      {/* Stream */}
      <section aria-label="Conversación" className="flex min-w-0 flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" className="lg:hidden" onClick={() => setShowList((s) => !s)}>
            {showList ? 'Ocultar conversaciones' : 'Conversaciones'}
          </Button>
          {activeId && messages.length > 0 && !streaming && (
            <ExportMenu id={activeId} title={list.find((c) => c.id === activeId)?.title ?? 'conversacion'} />
          )}
        </div>
        {convError ? <ErrorState message={convError} /> : loadingConv ? <LoadingRows rows={4} /> : messages.length === 0 ? (
          <div className="py-10">
            <PulseMark size={26} />
            <h1 className="mt-4 font-display text-[30px] font-semibold leading-tight tracking-tight">¿En qué le ayudo hoy?</h1>
            <p className="mt-2 max-w-lg text-[15px] text-tx-2">
              {st.searchable_documents > 0 && st.allow_documents
                ? `Puedo responder con base en ${st.searchable_documents} ${st.searchable_documents === 1 ? 'documento' : 'documentos'} a los que usted tiene acceso, y citar de dónde sale cada dato.`
                : 'Todavía no hay documentos con texto para consultar. Puede subirlos en Documentos.'}
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <button key={s} type="button" onClick={() => { setDraft(s); inputRef.current?.focus() }}
                  className="rounded-full border border-line bg-surface px-3.5 py-1.5 text-left text-[13px] text-tx-2 hover:text-ink">
                  {s.endsWith(' ') ? `${s}…` : s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-5">
            {messages.map((m) => <MessageView key={m.id} m={m} onCite={(n) => cite(m, n)} />)}
          </div>
        )}
        <div ref={endRef} />
      </section>

      <SourcesPanel msg={focusMsg} highlight={highlight} />

      {/* Dock */}
      <div className="fixed inset-x-0 bottom-4 z-20 px-4">
        {attached.length > 0 && (
          <div className="mx-auto mb-1.5 flex max-w-[780px] flex-wrap gap-1.5" aria-label="Documentos adjuntos">
            {attached.map((a) => (
              <span key={a.id} className="inline-flex items-center gap-1 rounded-full border border-line bg-surface px-2.5 py-1 text-[12px] shadow-sm">
                📎 <span className="max-w-[200px] truncate">{a.title}</span>
                <button type="button" aria-label={`Quitar ${a.title}`} onClick={() => setAttached((x) => x.filter((y) => y.id !== a.id))}
                  className="ml-0.5 text-tx-3 hover:text-coral-ink">✕</button>
              </span>
            ))}
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); void send(draft) }}
          className="mx-auto flex max-w-[780px] items-end gap-2 rounded-[22px] border border-line bg-surface p-2.5 pl-2.5 shadow-float">
          {st.allow_documents && (
            <button type="button" onClick={() => setAttachOpen(true)} disabled={attached.length >= 5}
              aria-label="Adjuntar documentos" title="Adjuntar documentos (máximo 5)"
              className="mb-0.5 grid size-9 shrink-0 place-items-center rounded-full text-tx-2 hover:bg-soft hover:text-ink disabled:opacity-40">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M21 12.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9" /></svg>
            </button>
          )}
          <label htmlFor="composer" className="sr-only">Mensaje para el asistente</label>
          <textarea id="composer" ref={inputRef} rows={1} value={draft} maxLength={20000}
            onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey}
            placeholder="Pregunte o pida algo…"
            className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent py-2 text-[15px] outline-none placeholder:text-tx-3"
            style={{ height: `${Math.min(160, 40 + Math.max(0, draft.split('\n').length - 1) * 22)}px` }} />
          {st.allow_documents && attached.length === 0 && (
            <>
              <label htmlFor="scope" className="sr-only">Fuentes del asistente</label>
              <select id="scope" value={scope} onChange={(e) => setScope(e.target.value)}
                title="Qué documentos puede consultar el asistente"
                className={cx('mb-1.5 hidden max-w-[190px] rounded-full border px-2.5 py-1 text-[12px] sm:block',
                  scope === 'none' ? 'border-line bg-surface text-tx-3' : 'border-coral bg-coral-soft text-coral-ink')}>
                <option value="all">Con documentos</option>
                {(bases.data ?? []).filter((b) => b.documents > 0).map((b) => <option key={b.id} value={`kb:${b.id}`}>Base: {b.name}</option>)}
                <option value="none">Sin documentos</option>
              </select>
            </>
          )}
          {attached.length > 0 && <span className="mb-2 hidden whitespace-nowrap text-[12px] text-coral-ink sm:block">Solo adjuntos</span>}
          {streaming ? (
            <button type="button" onClick={() => abortRef.current?.abort()} aria-label="Detener respuesta"
              className="grid size-10 shrink-0 place-items-center rounded-full bg-coral text-white">■</button>
          ) : (
            <button type="submit" disabled={!draft.trim()} aria-label="Enviar"
              className="grid size-10 shrink-0 place-items-center rounded-full bg-inverse text-inverse-tx disabled:opacity-40">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
            </button>
          )}
        </form>
        <p className="mx-auto mt-1.5 max-w-[780px] text-center text-[11.5px] text-tx-3">
          {st.provider} puede equivocarse: verifique los datos importantes en las fuentes citadas.
        </p>
      </div>

      <AttachDialog open={attachOpen} onClose={() => setAttachOpen(false)} already={attached}
        onAttach={(docs) => { setAttached((x) => [...x, ...docs].slice(0, 5)); setAttachOpen(false) }} />

      <Dialog open={!!renaming} onClose={() => setRenaming(null)} title="Renombrar conversación">
        <form className="flex flex-col gap-4" onSubmit={async (e) => {
          e.preventDefault()
          if (!renaming) return
          try {
            await api(`/api/chat/conversations/${encodeURIComponent(renaming.id)}`, { method: 'PATCH', body: { title: newTitle } })
            setRenaming(null)
            convs.reload()
          } catch (err) {
            toast('error', errorMessage(err))
          }
        }}>
          <Field id="conv-title" label="Título" maxLength={120} value={newTitle} onChange={(e) => setNewTitle(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setRenaming(null)}>Cancelar</Button>
            <Button type="submit" disabled={!newTitle.trim()}>Guardar</Button>
          </div>
        </form>
      </Dialog>
    </div>
  )
}

function ExportMenu({ id, title }: { id: string; title: string }) {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  const formats: Array<[string, string]> = [['md', 'Markdown'], ['docx', 'Word'], ['pdf', 'PDF']]
  return (
    <div className="ml-auto flex items-center gap-1 text-[13px] text-tx-3" role="group" aria-label="Exportar conversación">
      <span className="mr-1">Exportar:</span>
      {formats.map(([f, label]) => (
        <Button key={f} size="sm" variant="ghost" loading={busy === f} onClick={async () => {
          setBusy(f)
          try {
            await download(`/api/chat/conversations/${encodeURIComponent(id)}/export?format=${f}`, `${title.slice(0, 60)}.${f}`)
          } catch (e) {
            toast('error', errorMessage(e))
          } finally {
            setBusy(null)
          }
        }}>{label}</Button>
      ))}
    </div>
  )
}

function AttachDialog({ open, onClose, already, onAttach }: {
  open: boolean
  onClose: () => void
  already: Array<{ id: string; title: string }>
  onAttach: (docs: Array<{ id: string; title: string }>) => void
}) {
  const { me } = useAuth()
  const toast = useToast()
  const [docs, setDocs] = useState<DocumentItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  const [uploading, setUploading] = useState(false)
  const room = 5 - already.length

  useEffect(() => {
    if (!open) return
    let alive = true
    api<DocumentItem[]>('/api/documents')
      .then((d) => { if (alive) { setDocs(d); setError(null) } })
      .catch((e) => alive && setError(errorMessage(e)))
    return () => { alive = false }
  }, [open])

  function close() {
    setPicked([])
    setFilter('')
    onClose()
  }

  async function uploadPrivate(file: File) {
    const form = new FormData()
    form.append('file', file)
    form.append('visibility', 'private')
    form.append('classification', me?.organization.default_classification ?? 'interno')
    setUploading(true)
    try {
      const doc = await api<DocumentItem>('/api/documents', { method: 'POST', body: form })
      if (doc.status !== 'ready') toast('info', 'El archivo se guardó, pero no tiene texto que el asistente pueda leer.')
      else {
        setPicked([])
        setFilter('')
        onAttach([{ id: doc.id, title: doc.title }])
      }
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setUploading(false)
    }
  }

  const taken = new Set(already.map((a) => a.id))
  const q = filter.trim().toLowerCase()
  const list = (docs ?? []).filter((d) => d.status === 'ready' && !taken.has(d.id) && (!q || d.title.toLowerCase().includes(q)))
  return (
    <Dialog open={open} onClose={close} title="Adjuntar documentos">
      <div className="flex flex-col gap-4">
        <p className="text-[13px] text-tx-3">
          El asistente responderá solo con los documentos adjuntos. Los restringidos (o por encima del límite que fijó la
          organización) no se pueden enviar. Puede adjuntar {room} más.
        </p>
        <Field id="attach-filter" label="Buscar por título" value={filter} onChange={(e) => setFilter(e.target.value)} />
        {error ? <ErrorState message={error} /> : !docs ? <LoadingRows rows={3} /> : list.length === 0 ? (
          <p className="text-[13px] text-tx-3">No hay documentos con texto que coincidan.</p>
        ) : (
          <ul className="flex max-h-64 flex-col overflow-y-auto rounded-xl border border-line">
            {list.slice(0, 100).map((d) => {
              const on = picked.includes(d.id)
              return (
                <li key={d.id} className="border-t border-line first:border-t-0">
                  <label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-soft">
                    <input type="checkbox" checked={on} disabled={!on && picked.length >= room}
                      onChange={() => setPicked((p) => (on ? p.filter((x) => x !== d.id) : [...p, d.id]))} />
                    <span className="min-w-0 flex-1 truncate text-[14px]">{d.title}</span>
                    <span className="text-[12px] text-tx-3">{CLASSIFICATION_LABEL[d.classification]}</span>
                  </label>
                </li>
              )
            })}
          </ul>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className={cx('inline-flex h-8 cursor-pointer items-center rounded-full border border-line px-3.5 text-[13px] font-medium hover:bg-soft',
            uploading && 'pointer-events-none opacity-50')}>
            {uploading ? 'Subiendo…' : 'Subir un archivo privado'}
            <input type="file" className="sr-only" accept=".pdf,.docx,.txt,.md,.csv"
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) void uploadPrivate(f) }} />
          </label>
          <div className="flex gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="button" disabled={picked.length === 0}
              onClick={() => {
                const chosen = (docs ?? []).filter((d) => picked.includes(d.id)).map((d) => ({ id: d.id, title: d.title }))
                setPicked([])
                setFilter('')
                onAttach(chosen)
              }}>
              Adjuntar{picked.length > 0 ? ` (${picked.length})` : ''}
            </Button>
          </div>
        </div>
      </div>
    </Dialog>
  )
}
