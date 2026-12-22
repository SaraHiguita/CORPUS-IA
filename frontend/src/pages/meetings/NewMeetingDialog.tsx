import { useState, type FormEvent } from 'react'
import { Button, cx, Dialog, Field, FormError, Select } from '../../components/ui'
import { errorMessage } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { Classification, ConsentScope, MeetingDetail, MeetingsStatus, MeetingSummary, Modality } from '../../types/api'
import { CLASSIFICATION_LABEL, CONSENT_METHOD_LABEL, SCOPE_LABEL } from '../../utils/format'

type Choice = 'presencial' | 'virtual' | 'grabacion' | 'transcripcion'

const CHOICES: Array<{ key: Choice; title: string; text: string }> = [
  { key: 'presencial', title: 'Reunión presencial', text: 'Capture el audio con el micrófono de este equipo. Verá en todo momento que se está grabando y podrá pausar o detener.' },
  { key: 'virtual', title: 'Conectar reunión virtual', text: 'Teams, Google Meet o Zoom.' },
  { key: 'grabacion', title: 'Importar grabación', text: 'Audio o video (MP3, M4A, WAV, MP4, WEBM, OGG, FLAC). Se transcribe en el servidor, sin enviarlo a terceros.' },
  { key: 'transcripcion', title: 'Importar transcripción', text: 'Archivo VTT, SRT, TXT o DOCX exportado de Teams, Zoom, Meet u otra herramienta.' },
]

const ACCEPT: Record<'grabacion' | 'transcripcion', string> = {
  grabacion: '.mp3,.m4a,.wav,.mp4,.mov,.webm,.mkv,.ogg,.oga,.opus,.flac,audio/*,video/*',
  transcripcion: '.vtt,.srt,.txt,.docx',
}

function needed(choice: Choice): ConsentScope[] {
  return choice === 'transcripcion' ? ['transcripcion'] : ['grabacion', 'transcripcion']
}

export function NewMeetingDialog({ open, status, onClose, onCreated }: {
  open: boolean
  status: MeetingsStatus | null
  onClose: () => void
  onCreated: (id: string, warning?: string) => void
}) {
  const [choice, setChoice] = useState<Choice | null>(null)
  const [title, setTitle] = useState('')
  const [series, setSeries] = useState('')
  const [classification, setClassification] = useState<Classification>('confidencial')
  const [platform, setPlatform] = useState('')
  const [scopes, setScopes] = useState<ConsentScope[]>([])
  const [method, setMethod] = useState('verbal')
  const [confirmed, setConfirmed] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  function reset() {
    setChoice(null); setTitle(''); setSeries(''); setClassification('confidencial'); setPlatform('')
    setScopes([]); setMethod('verbal'); setConfirmed(false); setFile(null); setError(null); setBusy(null)
  }
  const close = () => { reset(); onClose() }

  function pick(c: Choice) {
    setChoice(c)
    setScopes(c === 'virtual' ? [] : needed(c))
    setError(null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!choice || choice === 'virtual') return
    setError(null)
    let created: MeetingSummary | null = null
    try {
      setBusy('Creando la reunión…')
      created = await api<MeetingSummary>('/api/meetings', {
        method: 'POST',
        body: { title: title.trim(), modality: choice as Modality, series: series.trim() || null, classification,
          platform: platform || null },
      })
      setBusy('Registrando el consentimiento…')
      await api<MeetingDetail>(`/api/meetings/${created.id}/consents`, { method: 'POST', body: { scopes, method, confirm: true } })
      if (file && (choice === 'grabacion' || choice === 'transcripcion')) {
        setBusy(choice === 'grabacion' ? 'Subiendo la grabación…' : 'Importando la transcripción…')
        const form = new FormData()
        form.append('file', file)
        await api<MeetingDetail>(`/api/meetings/${created.id}/${choice === 'grabacion' ? 'files' : 'transcript'}`, { method: 'POST', body: form })
      }
      const id = created.id
      reset()
      onCreated(id)
    } catch (err) {
      setBusy(null)
      // The meeting may already exist: open it so the person can finish from there instead of duplicating it.
      if (created) {
        const id = created.id
        reset()
        onCreated(id, `La reunión se creó, pero no se completó el último paso: ${errorMessage(err)}`)
      } else {
        setError(errorMessage(err))
      }
    }
  }

  const missing = choice && choice !== 'virtual' ? needed(choice).filter((s) => !scopes.includes(s)) : []
  const needsFile = choice === 'grabacion' || choice === 'transcripcion'
  const canSubmit = !!title.trim() && confirmed && missing.length === 0 && (!needsFile || !!file)
  const aiOk = status?.ai_allowed_for_meetings && classification !== 'restringido'

  return (
    <Dialog open={open} onClose={close} title={choice ? CHOICES.find((c) => c.key === choice)!.title : 'Nueva reunión'} wide={!choice}>
      {!choice ? (
        <div className="grid gap-3 sm:grid-cols-2">
          {CHOICES.map((c) => (
            <button key={c.key} type="button" onClick={() => pick(c.key)}
              className="flex flex-col gap-1.5 rounded-2xl border border-line bg-surface p-4 text-left transition hover:border-ink">
              <span className="font-display text-[16px] font-semibold tracking-tight">{c.title}</span>
              <span className="text-[13px] text-tx-2">{c.text}</span>
            </button>
          ))}
          {status && !status.stt_installed && (
            <p className="text-[13px] text-amber sm:col-span-2" role="status">
              El motor de transcripción local no está instalado: las grabaciones y la captura presencial quedarán guardadas pero no se transcribirán
              hasta que un administrador lo instale. Las transcripciones importadas funcionan normalmente.
            </p>
          )}
        </div>
      ) : choice === 'virtual' ? (
        <div className="flex flex-col gap-4 text-sm">
          <p>
            La conexión directa con Teams, Google Meet y Zoom todavía <strong>no está disponible</strong>: requiere integraciones oficiales con cada
            plataforma y la autorización de su organización, y se habilitará solo cuando se haya probado con esas plataformas.
            CORPUS AI nunca entra a una reunión sin autorización ni guarda contraseñas de reuniones.
          </p>
          <p>Mientras tanto, puede traer la reunión de cualquiera de estas formas:</p>
          <ul className="list-disc space-y-1 pl-5 text-tx-2">
            <li>Descargue la <strong>transcripción</strong> desde la plataforma (Teams y Zoom la exportan como VTT o DOCX; Meet, como documento) e impórtela.</li>
            <li>Descargue la <strong>grabación</strong> autorizada e impórtela para transcribirla aquí.</li>
          </ul>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => setChoice(null)}>Volver</Button>
            <Button variant="secondary" onClick={() => pick('grabacion')}>Importar grabación</Button>
            <Button onClick={() => pick('transcripcion')}>Importar transcripción</Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4">
          <Field id="nm-title" label="Título" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)}
            placeholder="Ejemplo: Comité de compras, enero" />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="nm-series" label="Serie (opcional)" maxLength={120} value={series} onChange={(e) => setSeries(e.target.value)}
              hint="Para comparar con la reunión anterior de la misma serie." />
            <Select id="nm-class" label="Clasificación" value={classification} onChange={(v) => setClassification(v as Classification)}
              options={Object.entries(CLASSIFICATION_LABEL).map(([value, label]) => ({ value, label }))} />
          </div>
          {needsFile && (
            <>
              <Select id="nm-platform" label="Origen (opcional)" value={platform} onChange={setPlatform}
                  options={[{ value: '', label: 'Sin especificar' }, { value: 'teams', label: 'Microsoft Teams' },
                    { value: 'meet', label: 'Google Meet' }, { value: 'zoom', label: 'Zoom' }, { value: 'otra', label: 'Otra' }]} />
              <div className="flex flex-col gap-1.5">
                <label htmlFor="nm-file" className="text-[13px] font-medium text-tx-2">Archivo</label>
                <input id="nm-file" type="file" accept={ACCEPT[choice]} onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="text-sm file:mr-3 file:rounded-full file:border file:border-line file:bg-surface file:px-3.5 file:py-1.5 file:text-[13px]" />
                <p className="text-[12px] text-tx-3">
                  {choice === 'grabacion' ? `Hasta 250 MB y ${status?.max_duration_minutes ?? 180} minutos. El original se conserva sin modificar.` : 'Hasta 5 MB. El archivo original se conserva sin modificar.'}
                </p>
              </div>
            </>
          )}

          <fieldset className="flex flex-col gap-2.5 rounded-2xl border border-line p-4">
            <legend className="px-1 text-[13px] font-semibold">Consentimiento de los participantes</legend>
            <p className="text-[13px] text-tx-2">
              Indique para qué fueron informados y dieron su consentimiento quienes participan. Queda registrado a su nombre y no se puede modificar.
            </p>
            {(['grabacion', 'transcripcion', 'analisis_ia'] as ConsentScope[]).map((s) => {
              const disabled = s === 'analisis_ia' && !aiOk
              return (
                <label key={s} className={cx('flex items-start gap-2.5 text-sm', disabled && 'opacity-60')}>
                  <input type="checkbox" className="mt-1 accent-[var(--coral)]" disabled={disabled} checked={scopes.includes(s)}
                    onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />
                  <span>
                    {SCOPE_LABEL[s]}
                    {needed(choice).includes(s) && <span className="text-tx-3"> (necesario)</span>}
                    {s === 'analisis_ia' && <span className="block text-[12px] text-tx-3">
                      {disabled ? 'No disponible: la organización no autorizó la IA para reuniones o la reunión es restringida.'
                        : 'Opcional. Permite enviar la transcripción (sin contraseñas ni claves) al proveedor de IA autorizado.'}</span>}
                  </span>
                </label>
              )
            })}
            <Select id="nm-method" label="¿Cómo se obtuvo?" value={method} onChange={setMethod}
              options={Object.entries(CONSENT_METHOD_LABEL).map(([value, label]) => ({ value, label }))} />
            <label className="flex items-start gap-2.5 text-sm">
              <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
              <span>Confirmo que los participantes fueron informados y aceptaron lo indicado.</span>
            </label>
          </fieldset>

          <FormError message={error} />
          <div className="flex items-center justify-end gap-2">
            {busy && <span className="mr-auto text-[13px] text-tx-3" role="status">{busy}</span>}
            <Button type="button" variant="ghost" onClick={() => setChoice(null)} disabled={!!busy}>Volver</Button>
            <Button type="submit" loading={!!busy} disabled={!canSubmit}>
              {choice === 'presencial' ? 'Crear y preparar la sala' : 'Crear e importar'}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}
