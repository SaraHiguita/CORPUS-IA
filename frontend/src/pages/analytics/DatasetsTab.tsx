import { useRef, useState, type DragEvent } from 'react'
import { CLASS_TONE, PlacementFields } from '../../components/Placement'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows } from '../../components/ui'
import { useAuth } from '../../context/auth'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api, download } from '../../services/api'
import type { Classification, Dataset, DatasetColumn, Department, Visibility } from '../../types/api'
import { CLASSIFICATION_LABEL, COLUMN_TYPE_LABEL, formatBytes, formatNumber, formatRelative, VISIBILITY_LABEL } from '../../utils/format'

const MAX_MB = 20

const DATA_HELP: Record<Classification, string> = {
  publico: 'Puede compartirse fuera de la organización.',
  interno: 'Para uso interno de la organización.',
  confidencial: 'Acceso limitado: los informes llevan la marca «Confidencial».',
  restringido: 'Máxima reserva: los informes llevan la marca «Restringido».',
}

const TYPE_TONE = { number: 'good', date: 'warn', text: 'neutral' } as const

export function ColumnChips({ columns }: { columns: DatasetColumn[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Columnas">
      {columns.map((c) => (
        <li key={c.key} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-soft px-2.5 py-0.5 text-[12px]">
          <span className="font-medium text-ink">{c.name}</span>
          <Badge tone={TYPE_TONE[c.type]}>{COLUMN_TYPE_LABEL[c.type]}</Badge>
        </li>
      ))}
    </ul>
  )
}

function UploadCard({ depts, onUploaded }: { depts: Department[]; onUploaded: (d: Dataset) => void }) {
  const toast = useToast()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [classification, setClassification] = useState<Classification>('interno')
  const [visibility, setVisibility] = useState<Visibility>('organization')
  const [dept, setDept] = useState('')
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function pick(f: File | undefined) {
    setError(null)
    if (!f) return
    if (f.size > MAX_MB * 1_048_576) return setError(`El archivo supera ${MAX_MB} MB.`)
    setFile(f)
    setTitle(f.name.replace(/\.[^.]+$/, ''))
  }

  function reset() {
    setFile(null)
    setTitle('')
    setDescription('')
    setError(null)
    if (input.current) input.current.value = ''
  }

  async function submit() {
    if (!file) return
    setBusy(true)
    setError(null)
    const form = new FormData()
    form.append('file', file)
    form.append('title', title.trim())
    if (description.trim()) form.append('description', description.trim())
    form.append('classification', classification)
    form.append('visibility', visibility)
    if (visibility === 'department') form.append('department_id', dept)
    try {
      const ds = await api<Dataset>('/api/analytics/datasets', { method: 'POST', body: form })
      toast('success', `«${ds.title}»: ${formatNumber(ds.row_count)} filas y ${ds.columns.length} columnas listas para analizar.`)
      reset()
      onUploaded(ds)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Subir datos">
      <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={(e: DragEvent) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]) }}
        className={cx('flex flex-col items-center gap-2 rounded-2xl border-2 border-dashed px-5 py-7 text-center transition',
          over ? 'border-coral bg-coral-soft/40' : 'border-line bg-soft')}>
        <p className="text-sm font-medium">{file ? file.name : 'Arrastre una tabla aquí'}</p>
        <p className="text-[13px] text-tx-3">{file ? formatBytes(file.size) : `CSV o Excel (.xlsx) · primera fila con los encabezados · hasta ${MAX_MB} MB`}</p>
        <input ref={input} type="file" accept=".csv,.xlsx" className="sr-only" id="ds-file" onChange={(e) => pick(e.target.files?.[0])} />
        <label htmlFor="ds-file" className="cursor-pointer rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium hover:bg-soft">
          {file ? 'Elegir otro archivo' : 'Elegir archivo'}
        </label>
      </div>
      {file ? (
        <div className="mt-4 flex flex-col gap-3">
          <FormError message={error} />
          <Field id="ds-title" label="Nombre" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <Field id="ds-desc" label="Descripción (opcional)" maxLength={1000} value={description}
            onChange={(e) => setDescription(e.target.value)} placeholder="Qué contiene y de dónde sale" />
          <PlacementFields idPrefix="ds" help={DATA_HELP} {...{ classification, setClassification, visibility, setVisibility, dept, setDept, depts }} />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={reset}>Cancelar</Button>
            <Button loading={busy} disabled={!title.trim() || (visibility === 'department' && !dept)} onClick={submit}>Subir</Button>
          </div>
          <p className="text-[12.5px] text-tx-3">
            Se detecta el tipo de cada columna (número, fecha o texto). Las fórmulas de Excel no se ejecutan y los libros con macros se rechazan. El archivo original se guarda cifrado.
          </p>
        </div>
      ) : <div className="mt-3"><FormError message={error} /></div>}
    </Card>
  )
}

function PreviewDialog({ dataset, onClose }: { dataset: Dataset | null; onClose: () => void }) {
  const preview = useApi<{ columns: DatasetColumn[]; rows: Record<string, string | number>[] }>(
    dataset ? `/api/analytics/datasets/${encodeURIComponent(dataset.id)}/preview?limit=50` : null)
  return (
    <Dialog open={!!dataset} onClose={onClose} title={dataset ? dataset.title : ''} wide>
      {dataset && (
        <div className="flex flex-col gap-4">
          <p className="text-[13px] text-tx-3">
            {formatNumber(dataset.row_count)} filas · {dataset.original_filename}{dataset.sheet_name ? ` (hoja «${dataset.sheet_name}»)` : ''}. Se muestran las primeras 50.
          </p>
          <ColumnChips columns={dataset.columns} />
          {preview.loading ? <LoadingRows rows={6} /> : preview.error ? <ErrorState message={preview.error} onRetry={preview.reload} /> : (
            <div className="max-h-[52vh] overflow-auto rounded-xl border border-line">
              <table className="w-full text-[13px]">
                <thead className="sticky top-0 bg-soft text-left text-tx-3">
                  <tr>{dataset.columns.map((c) => <th key={c.key} className={cx('whitespace-nowrap px-3 py-2 font-medium', c.type === 'number' && 'text-right')}>{c.name}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-line-2">
                  {(preview.data?.rows ?? []).map((r, i) => (
                    <tr key={i}>
                      {dataset.columns.map((c) => {
                        const v = r[c.key]
                        return <td key={c.key} className={cx('whitespace-nowrap px-3 py-1.5', c.type === 'number' && 'num text-right')}>
                          {v === undefined ? <span className="text-tx-3">—</span> : typeof v === 'number' ? formatNumber(v) : String(v)}
                        </td>
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Dialog>
  )
}

function EditDialog({ dataset, depts, onClose, onSaved }: { dataset: Dataset | null; depts: Department[]; onClose: () => void; onSaved: () => void }) {
  const toast = useToast()
  const [loaded, setLoaded] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [classification, setClassification] = useState<Classification>('interno')
  const [visibility, setVisibility] = useState<Visibility>('organization')
  const [dept, setDept] = useState('')
  const [names, setNames] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (dataset && loaded !== dataset.id) {
    setLoaded(dataset.id)
    setTitle(dataset.title)
    setDescription(dataset.description ?? '')
    setClassification(dataset.classification)
    setVisibility(dataset.visibility)
    setDept(dataset.department_id ?? '')
    setNames(Object.fromEntries(dataset.columns.map((c) => [c.key, c.name])))
    setError(null)
  }
  const close = () => { setLoaded(null); onClose() }
  return (
    <Dialog open={!!dataset} onClose={close} title="Editar datos">
      {dataset && (
        <form className="flex flex-col gap-3" onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError(null)
          const changed = Object.fromEntries(Object.entries(names).filter(([k, v]) => v.trim() && v.trim() !== dataset.columns.find((c) => c.key === k)?.name))
          try {
            await api(`/api/analytics/datasets/${encodeURIComponent(dataset.id)}`, {
              method: 'PATCH',
              body: {
                title: title.trim(), description: description.trim(), classification, visibility,
                department_id: visibility === 'department' ? dept : null,
                ...(Object.keys(changed).length ? { column_names: changed } : {}),
              },
            })
            toast('success', 'Datos actualizados.')
            onSaved()
            close()
          } catch (err) {
            setError(errorMessage(err))
          } finally {
            setBusy(false)
          }
        }}>
          <FormError message={error} />
          <Field id="ed-ds-title" label="Nombre" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <Field id="ed-ds-desc" label="Descripción" maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} />
          <PlacementFields idPrefix="ed-ds" help={DATA_HELP} {...{ classification, setClassification, visibility, setVisibility, dept, setDept, depts }} />
          <details className="rounded-xl border border-line px-3.5 py-2.5">
            <summary className="cursor-pointer text-[13px] font-medium text-tx-2">Nombres de las columnas</summary>
            <div className="mt-3 grid max-h-64 gap-2 overflow-auto sm:grid-cols-2">
              {dataset.columns.map((c) => (
                <Field key={c.key} id={`col-${c.key}`} label={`${COLUMN_TYPE_LABEL[c.type]}`} maxLength={100} value={names[c.key] ?? ''}
                  onChange={(e) => setNames((n) => ({ ...n, [c.key]: e.target.value }))} />
              ))}
            </div>
          </details>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>Cancelar</Button>
            <Button type="submit" loading={busy} disabled={!title.trim() || (visibility === 'department' && !dept)}>Guardar</Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}

export function DatasetsTab({ datasets, onChanged, onExplore }: {
  datasets: ReturnType<typeof useApi<Dataset[]>>; onChanged: () => void; onExplore: (id: string) => void
}) {
  const { can } = useAuth()
  const toast = useToast()
  const depts = useApi<Department[]>(can('datasets:upload') ? '/api/documents/departments' : null)
  const [previewing, setPreviewing] = useState<Dataset | null>(null)
  const [editing, setEditing] = useState<Dataset | null>(null)
  const list = datasets.data ?? []

  async function remove(d: Dataset) {
    if (!window.confirm(`¿Eliminar «${d.title}»? Se borrarán sus filas y también los análisis e indicadores construidos sobre estos datos. La acción queda registrada.`)) return
    try {
      await api(`/api/analytics/datasets/${encodeURIComponent(d.id)}`, { method: 'DELETE' })
      toast('success', 'Datos eliminados.')
      onChanged()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(320px,1fr)_2fr]">
      {can('datasets:upload') && <UploadCard depts={depts.data ?? []} onUploaded={(d) => { onChanged(); onExplore(d.id) }} />}
      <Card title={`Conjuntos de datos${datasets.data ? ` (${list.length})` : ''}`} className={can('datasets:upload') ? '' : 'xl:col-span-2'}>
        {datasets.loading ? <LoadingRows rows={4} /> : datasets.error ? <ErrorState message={datasets.error} onRetry={datasets.reload} /> :
          list.length === 0 ? (
            <EmptyState title="Aún no hay datos">
              Suba una exportación de su sistema contable, de ventas o de nómina (CSV o Excel) para calcular indicadores y generar informes con cifras reales.
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-line-2">
              {list.map((d) => (
                <li key={d.id} className="flex flex-col gap-2 py-3.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 font-medium">
                      {d.title}
                      <Badge tone={CLASS_TONE[d.classification]}>{CLASSIFICATION_LABEL[d.classification]}</Badge>
                    </p>
                    <p className="text-[12.5px] text-tx-3">
                      {formatNumber(d.row_count)} filas · {d.columns.length} columnas · {d.visibility === 'department' ? d.department ?? 'Departamento' : VISIBILITY_LABEL[d.visibility]} · {d.uploaded_by_name ?? '—'} · {formatRelative(d.created_at)}
                    </p>
                    {d.description && <p className="mt-0.5 line-clamp-2 text-[13px] text-tx-2">{d.description}</p>}
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-1 sm:justify-end">
                    <Button size="sm" onClick={() => onExplore(d.id)}>Analizar</Button>
                    <Button size="sm" variant="ghost" onClick={() => setPreviewing(d)}>Ver filas</Button>
                    <Button size="sm" variant="ghost" onClick={() => download(`/api/analytics/datasets/${encodeURIComponent(d.id)}/download`, d.original_filename).catch((e) => toast('error', errorMessage(e)))}>Descargar</Button>
                    {d.can_edit && <Button size="sm" variant="ghost" onClick={() => setEditing(d)}>Editar</Button>}
                    {d.can_edit && <Button size="sm" variant="ghost" className="text-coral-ink" onClick={() => remove(d)}>Eliminar</Button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
      </Card>
      <PreviewDialog dataset={previewing} onClose={() => setPreviewing(null)} />
      <EditDialog dataset={editing} depts={depts.data ?? []} onClose={() => setEditing(null)} onSaved={onChanged} />
    </div>
  )
}
