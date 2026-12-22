import { useRef, useState, type DragEvent } from 'react'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows, Select } from '../components/ui'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api, download } from '../services/api'
import type { Classification, Department, DocumentItem, SearchHit, Visibility } from '../types/api'
import { CLASSIFICATION_LABEL, formatBytes, formatRelative, VISIBILITY_LABEL } from '../utils/format'

const ACCEPT = '.pdf,.docx,.txt,.md,.csv'
const MAX_MB = 20

const CLASS_HELP: Record<Classification, string> = {
  publico: 'Puede compartirse fuera de la organización.',
  interno: 'Para uso interno. El asistente puede consultarlo.',
  confidencial: 'Acceso limitado. El asistente lo consulta solo si la organización lo permite.',
  restringido: 'Nunca se envía al proveedor de IA. Solo se busca y se descarga aquí.',
}

const TONE: Record<Classification, 'neutral' | 'good' | 'warn' | 'bad'> = {
  publico: 'good', interno: 'neutral', confidencial: 'warn', restringido: 'bad',
}

function PlacementFields({ classification, setClassification, visibility, setVisibility, dept, setDept, depts }: {
  classification: Classification; setClassification: (c: Classification) => void
  visibility: Visibility; setVisibility: (v: Visibility) => void
  dept: string; setDept: (d: string) => void; depts: Department[]
}) {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <Select id="doc-class" label="Clasificación" value={classification} onChange={(v) => setClassification(v as Classification)}
          options={(Object.keys(CLASSIFICATION_LABEL) as Classification[]).map((k) => ({ value: k, label: CLASSIFICATION_LABEL[k] }))} />
        <Select id="doc-vis" label="Quién puede verlo" value={visibility} onChange={(v) => setVisibility(v as Visibility)}
          options={(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((k) => ({ value: k, label: VISIBILITY_LABEL[k] }))} />
      </div>
      <p className="-mt-1 text-[13px] text-tx-3">{CLASS_HELP[classification]}</p>
      {visibility === 'department' && (
        <Select id="doc-dept" label="Departamento" value={dept} onChange={setDept}
          options={[{ value: '', label: 'Seleccione…' }, ...depts.map((d) => ({ value: d.id, label: d.name }))]} />
      )}
    </>
  )
}

function UploadCard({ depts, onUploaded }: { depts: Department[]; onUploaded: () => void }) {
  const toast = useToast()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [classification, setClassification] = useState<Classification>('interno')
  const [visibility, setVisibility] = useState<Visibility>('organization')
  const [dept, setDept] = useState('')
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function pick(f: File | undefined) {
    setError(null)
    if (!f) return
    if (f.size > MAX_MB * 1_048_576) {
      setError(`El archivo supera ${MAX_MB} MB.`)
      return
    }
    setFile(f)
    setTitle(f.name.replace(/\.[^.]+$/, ''))
  }

  async function submit() {
    if (!file) return
    setBusy(true)
    setError(null)
    const form = new FormData()
    form.append('file', file)
    form.append('title', title.trim())
    form.append('classification', classification)
    form.append('visibility', visibility)
    if (visibility === 'department') form.append('department_id', dept)
    try {
      const doc = await api<DocumentItem>('/api/documents', { method: 'POST', body: form })
      toast(doc.status === 'ready' ? 'success' : 'info', doc.status === 'ready'
        ? `«${doc.title}» está listo para consultar.`
        : `«${doc.title}» se guardó, pero no tiene texto que se pueda leer (¿es un escaneo?).`)
      setFile(null)
      setTitle('')
      if (input.current) input.current.value = ''
      onUploaded()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    pick(e.dataTransfer.files[0])
  }

  return (
    <Card title="Subir documento">
      <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={onDrop}
        className={cx('flex flex-col items-center gap-2 rounded-2xl border-2 border-dashed px-5 py-7 text-center transition',
          over ? 'border-coral bg-coral-soft/40' : 'border-line bg-soft')}>
        <p className="text-sm font-medium">{file ? file.name : 'Arrastre un archivo aquí'}</p>
        <p className="text-[13px] text-tx-3">{file ? formatBytes(file.size) : `PDF, Word (DOCX), TXT, MD o CSV · hasta ${MAX_MB} MB`}</p>
        <input ref={input} type="file" accept={ACCEPT} className="sr-only" id="doc-file" onChange={(e) => pick(e.target.files?.[0])} />
        <label htmlFor="doc-file" className="cursor-pointer rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium hover:bg-soft">
          {file ? 'Elegir otro archivo' : 'Elegir archivo'}
        </label>
      </div>
      {file && (
        <div className="mt-4 flex flex-col gap-3">
          <FormError message={error} />
          <Field id="doc-title" label="Título" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <PlacementFields {...{ classification, setClassification, visibility, setVisibility, dept, setDept, depts }} />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => { setFile(null); setError(null); if (input.current) input.current.value = '' }}>Cancelar</Button>
            <Button loading={busy} disabled={!title.trim() || (visibility === 'department' && !dept)} onClick={submit}>Subir</Button>
          </div>
          <p className="text-[12.5px] text-tx-3">
            El archivo original se guarda cifrado y no se modifica. Nada de su contenido se ejecuta: solo se extrae el texto.
          </p>
        </div>
      )}
      {!file && <div className="mt-3"><FormError message={error} /></div>}
    </Card>
  )
}

function EditDialog({ doc, depts, onClose, onSaved }: { doc: DocumentItem | null; depts: Department[]; onClose: () => void; onSaved: () => void }) {
  const toast = useToast()
  const [loaded, setLoaded] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [classification, setClassification] = useState<Classification>('interno')
  const [visibility, setVisibility] = useState<Visibility>('organization')
  const [dept, setDept] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (doc && loaded !== doc.id) {
    setLoaded(doc.id)
    setTitle(doc.title)
    setClassification(doc.classification)
    setVisibility(doc.visibility)
    setDept(doc.department_id ?? '')
    setError(null)
  }
  const close = () => { setLoaded(null); onClose() }
  return (
    <Dialog open={!!doc} onClose={close} title="Editar documento">
      {doc && (
        <form className="flex flex-col gap-3" onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError(null)
          try {
            await api(`/api/documents/${encodeURIComponent(doc.id)}`, {
              method: 'PATCH',
              body: { title: title.trim(), classification, visibility, department_id: visibility === 'department' ? dept : null },
            })
            toast('success', 'Documento actualizado.')
            onSaved()
            close()
          } catch (err) {
            setError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <FormError message={error} />
          <Field id="edit-title" label="Título" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <PlacementFields {...{ classification, setClassification, visibility, setVisibility, dept, setDept, depts }} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={!title.trim() || (visibility === 'department' && !dept)}>Guardar</Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}

export default function Documents() {
  const { can } = useAuth()
  const toast = useToast()
  const docs = useApi<DocumentItem[]>('/api/documents')
  const depts = useApi<Department[]>(can('documents:upload') ? '/api/documents/departments' : null)
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<SearchHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [editing, setEditing] = useState<DocumentItem | null>(null)

  async function search(e: React.FormEvent) {
    e.preventDefault()
    if (query.trim().length < 2) return
    setSearching(true)
    try {
      setHits(await api<SearchHit[]>(`/api/documents/search?q=${encodeURIComponent(query.trim())}`))
    } catch (err) {
      toast('error', errorMessage(err))
    } finally {
      setSearching(false)
    }
  }

  async function remove(d: DocumentItem) {
    if (!window.confirm(`¿Eliminar «${d.title}»? Se borrará el archivo y su texto. La acción queda registrada.`)) return
    try {
      await api(`/api/documents/${encodeURIComponent(d.id)}`, { method: 'DELETE' })
      toast('success', 'Documento eliminado.')
      docs.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  const deptList = depts.data ?? []
  const list = docs.data ?? []
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-[32px] font-semibold tracking-tight">Documentos</h1>
        <p className="text-[15px] text-tx-3">La base de conocimiento que el asistente puede consultar, con los permisos de cada documento.</p>
      </header>
      <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">
        {can('documents:upload') && <UploadCard depts={deptList} onUploaded={docs.reload} />}
        <Card title="Buscar en los documentos">
          <form onSubmit={search} className="flex gap-2">
            <input type="search" aria-label="Buscar en los documentos" value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder="Palabras clave, por ejemplo: vacaciones" maxLength={200}
              className="h-10 flex-1 rounded-full border border-line bg-soft px-4 text-sm outline-none focus:border-ink" />
            <Button type="submit" loading={searching} disabled={query.trim().length < 2}>Buscar</Button>
          </form>
          {hits !== null && (
            <div className="mt-4">
              {hits.length === 0 ? <p className="text-sm text-tx-3">Sin coincidencias en los documentos que usted puede ver.</p> : (
                <ul className="flex flex-col gap-2.5">
                  {hits.map((h, i) => (
                    <li key={i} className="rounded-2xl bg-soft p-3.5">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {h.title}{h.page && <span className="text-[12px] text-tx-3">página {h.page}</span>}
                        <Badge tone={TONE[h.classification]}>{CLASSIFICATION_LABEL[h.classification]}</Badge>
                      </p>
                      <p className="mt-1 line-clamp-3 text-[13px] text-tx-2">{h.excerpt}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </Card>
      </div>

      <Card title={`Documentos disponibles${docs.data ? ` (${list.length})` : ''}`}>
        {docs.loading ? <LoadingRows rows={4} /> : docs.error ? <ErrorState message={docs.error} onRetry={docs.reload} /> :
          list.length === 0 ? <EmptyState title="Aún no hay documentos">Suba políticas, manuales o actas para que el asistente pueda responder con base en ellos.</EmptyState> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-sm">
                <thead className="text-left text-[12px] text-tx-3">
                  <tr><th className="py-2 font-medium">Documento</th><th className="font-medium">Clasificación</th><th className="font-medium">Visible para</th><th className="font-medium">Estado</th><th className="font-medium">Subido</th><th /></tr>
                </thead>
                <tbody className="divide-y divide-line-2">
                  {list.map((d) => (
                    <tr key={d.id}>
                      <td className="py-3 pr-3">
                        <p className="font-medium">{d.title}</p>
                        <p className="text-[12.5px] text-tx-3">{d.original_filename} · {formatBytes(d.size_bytes)}{d.page_count ? ` · ${d.page_count} págs.` : ''}</p>
                      </td>
                      <td className="pr-3"><Badge tone={TONE[d.classification]}>{CLASSIFICATION_LABEL[d.classification]}</Badge></td>
                      <td className="pr-3 text-tx-2">{d.visibility === 'department' ? d.department ?? 'Departamento' : VISIBILITY_LABEL[d.visibility]}</td>
                      <td className="pr-3">
                        {d.status === 'ready' ? <Badge tone="good">Listo</Badge> : d.status === 'no_text' ? <Badge tone="warn">Sin texto</Badge> : <Badge tone="bad">Error</Badge>}
                      </td>
                      <td className="whitespace-nowrap pr-3 text-[13px] text-tx-3">{d.uploaded_by_name ?? '—'} · {formatRelative(d.created_at)}</td>
                      <td className="whitespace-nowrap text-right">
                        <Button size="sm" variant="ghost" onClick={() => download(`/api/documents/${encodeURIComponent(d.id)}/download`, d.original_filename).catch((e) => toast('error', errorMessage(e)))}>Descargar</Button>
                        {d.can_edit && <Button size="sm" variant="ghost" onClick={() => setEditing(d)}>Editar</Button>}
                        {d.can_edit && <Button size="sm" variant="ghost" className="text-coral-ink" onClick={() => remove(d)}>Eliminar</Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>
      <EditDialog doc={editing} depts={deptList} onClose={() => setEditing(null)} onSaved={docs.reload} />
    </div>
  )
}
