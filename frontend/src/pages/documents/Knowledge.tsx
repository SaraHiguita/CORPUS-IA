import { useEffect, useState } from 'react'
import { Badge, Button, Card, Dialog, EmptyState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { CompareResult, DocumentItem, KnowledgeBase } from '../../types/api'

/** Knowledge bases: named collections that narrow search and the assistant. They never grant access. */
export function KnowledgeCard({ bases, canManage, onChanged }: { bases: KnowledgeBase[] | null; canManage: boolean; onChanged: () => void }) {
  const toast = useToast()
  const [editing, setEditing] = useState<KnowledgeBase | 'new' | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function open(kb: KnowledgeBase | 'new') {
    setEditing(kb)
    setName(kb === 'new' ? '' : kb.name)
    setDescription(kb === 'new' ? '' : kb.description)
    setError(null)
  }

  async function save() {
    if (!editing) return
    setBusy(true)
    setError(null)
    try {
      if (editing === 'new') await api('/api/knowledge-bases', { method: 'POST', body: { name, description } })
      else await api(`/api/knowledge-bases/${encodeURIComponent(editing.id)}`, { method: 'PATCH', body: { name, description } })
      toast('success', editing === 'new' ? 'Base de conocimiento creada.' : 'Base de conocimiento actualizada.')
      setEditing(null)
      onChanged()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove(kb: KnowledgeBase) {
    if (!window.confirm(`¿Eliminar la base «${kb.name}»? Los documentos no se borran; solo dejan de estar agrupados.`)) return
    try {
      await api(`/api/knowledge-bases/${encodeURIComponent(kb.id)}`, { method: 'DELETE' })
      toast('success', 'Base de conocimiento eliminada.')
      onChanged()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  return (
    <Card title="Bases de conocimiento" action={canManage && <Button size="sm" variant="secondary" onClick={() => open('new')}>Nueva base</Button>}>
      <p className="mb-3 text-[13px] text-tx-3">
        Agrupan documentos por tema para buscar o preguntar solo en ellos. No dan acceso: cada persona ve únicamente
        los documentos de la base que ya podía ver.
      </p>
      {bases === null ? <LoadingRows rows={2} /> : bases.length === 0 ? (
        <p className="text-sm text-tx-3">{canManage ? 'Aún no hay bases. Cree una y agregue documentos desde la tabla.' : 'La organización aún no ha creado bases de conocimiento.'}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line-2">
          {bases.map((kb) => (
            <li key={kb.id} className="flex items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{kb.name}</p>
                {kb.description && <p className="truncate text-[12.5px] text-tx-3">{kb.description}</p>}
              </div>
              <Badge>{kb.documents} {kb.documents === 1 ? 'documento' : 'documentos'}</Badge>
              {canManage && (
                <span className="flex">
                  <Button size="sm" variant="ghost" onClick={() => open(kb)}>Editar</Button>
                  <Button size="sm" variant="ghost" className="text-coral-ink" onClick={() => remove(kb)}>Eliminar</Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <Dialog open={!!editing} onClose={() => setEditing(null)} title={editing === 'new' ? 'Nueva base de conocimiento' : 'Editar base de conocimiento'}>
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <FormError message={error} />
          <Field id="kb-name" label="Nombre" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <Field id="kb-desc" label="Descripción (opcional)" maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setEditing(null)}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={!name.trim()}>Guardar</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  )
}

/** Adds or removes one document from the bases (documents:manage). */
export function MembershipDialog({ doc, bases, onClose, onChanged }: {
  doc: DocumentItem | null; bases: KnowledgeBase[]; onClose: () => void; onChanged: () => void
}) {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  const [inBases, setInBases] = useState<string[]>([])
  useEffect(() => { setInBases(doc?.knowledge_bases ?? []) }, [doc])

  async function toggle(kb: KnowledgeBase) {
    if (!doc) return
    const member = inBases.includes(kb.id)
    setBusy(kb.id)
    try {
      if (member) await api(`/api/knowledge-bases/${encodeURIComponent(kb.id)}/documents/${encodeURIComponent(doc.id)}`, { method: 'DELETE' })
      else await api(`/api/knowledge-bases/${encodeURIComponent(kb.id)}/documents`, { method: 'POST', body: { document_id: doc.id } })
      setInBases((x) => (member ? x.filter((y) => y !== kb.id) : [...x, kb.id]))
      onChanged()
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Dialog open={!!doc} onClose={onClose} title={doc ? `Bases de «${doc.title}»` : 'Bases'}>
      {bases.length === 0 ? <p className="text-sm text-tx-3">Primero cree una base de conocimiento.</p> : (
        <ul className="flex flex-col divide-y divide-line-2">
          {bases.map((kb) => {
            const on = inBases.includes(kb.id)
            return (
              <li key={kb.id} className="flex items-center justify-between gap-3 py-2.5">
                <span className="text-sm">{kb.name}</span>
                <Button size="sm" variant={on ? 'secondary' : 'primary'} loading={busy === kb.id} onClick={() => toggle(kb)}>
                  {on ? 'Quitar' : 'Agregar'}
                </Button>
              </li>
            )
          })}
        </ul>
      )}
      <div className="mt-4 flex justify-end"><Button variant="ghost" onClick={onClose}>Listo</Button></div>
    </Dialog>
  )
}

/** Line-by-line comparison of the extracted text of two documents. No AI and no interpretation. */
export function CompareDialog({ open, onClose, docs, initial }: {
  open: boolean; onClose: () => void; docs: DocumentItem[]; initial: string | null
}) {
  const ready = docs.filter((d) => d.status === 'ready')
  const [a, setA] = useState('')
  const [b, setB] = useState('')
  const [result, setResult] = useState<CompareResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setA(initial ?? '')
    setB('')
    setResult(null)
    setError(null)
  }, [open, initial])

  async function run() {
    setBusy(true)
    setError(null)
    try {
      setResult(await api<CompareResult>(`/api/documents/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const options = [{ value: '', label: 'Elija un documento' }, ...ready.map((d) => ({ value: d.id, label: d.title }))]
  return (
    <Dialog open={open} onClose={onClose} title="Comparar documentos" wide>
      <div className="flex flex-col gap-4">
        <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <Select id="cmp-a" label="Versión anterior (A)" value={a} onChange={setA} options={options} />
          <Select id="cmp-b" label="Versión nueva (B)" value={b} onChange={setB} options={options} />
          <Button loading={busy} disabled={!a || !b || a === b} onClick={run}>Comparar</Button>
        </div>
        <FormError message={error} />
        {busy && !result && <LoadingRows rows={4} />}
        {result && <DiffView r={result} />}
        {!result && !busy && !error && (
          <p className="text-[13px] text-tx-3">Compara el texto extraído línea por línea. Sirve para ver qué cambió entre versiones de un contrato, una política o un manual.</p>
        )}
      </div>
    </Dialog>
  )
}

function DiffView({ r }: { r: CompareResult }) {
  const changed = r.blocks.filter((x) => x.op !== 'equal').length
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <Badge tone="good">+{r.added} {r.added === 1 ? 'línea agregada' : 'líneas agregadas'}</Badge>
        <Badge tone="bad">−{r.removed} {r.removed === 1 ? 'línea quitada' : 'líneas quitadas'}</Badge>
        <Badge>Similitud {Math.round(r.similarity * 100)} %</Badge>
        <span className="text-tx-3">{r.a.lines} líneas en A · {r.b.lines} en B</span>
      </div>
      {r.truncated && <p role="status" className="text-[13px] text-amber">Hay demasiadas diferencias: se muestran las primeras.</p>}
      {changed === 0 ? <EmptyState title="Sin diferencias">El texto de ambos documentos es igual.</EmptyState> : (
        <div className="max-h-[55dvh] overflow-y-auto rounded-xl border border-line font-mono text-[12.5px] leading-relaxed">
          {r.blocks.map((blk, i) => blk.op === 'equal' ? (
            <p key={i} className="border-y border-line-2 bg-soft px-3 py-1 text-tx-3">
              {blk.count} {blk.count === 1 ? 'línea igual' : 'líneas iguales'}
            </p>
          ) : (
            <div key={i} className="py-1">
              {blk.removed.map((line, j) => (
                <p key={`r${j}`} className="whitespace-pre-wrap bg-coral-soft/60 px-3 text-coral-ink">
                  <span aria-hidden="true">− </span><span className="sr-only">Quitado en B: </span>{line}
                </p>
              ))}
              {blk.added.map((line, j) => (
                <p key={`a${j}`} className="whitespace-pre-wrap bg-green-soft px-3 text-green">
                  <span aria-hidden="true">+ </span><span className="sr-only">Agregado en B: </span>{line}
                </p>
              ))}
            </div>
          ))}
        </div>
      )}
      <p className="text-[12px] text-tx-3">Diferencias del texto extraído; el formato (negritas, tablas, imágenes) no se compara.</p>
    </div>
  )
}
