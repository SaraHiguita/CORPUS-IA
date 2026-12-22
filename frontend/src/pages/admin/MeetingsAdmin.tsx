import { useState } from 'react'
import { Badge, Button, Card, EmptyState, ErrorState, Field, FormError, LoadingRows } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { MeetingActivity, MeetingPolicy, MeetingsStatus } from '../../types/api'
import { CLASSIFICATION_LABEL, formatDateTime, formatDuration, MEETING_STATUS_LABEL, meetingTone, MODALITY_LABEL } from '../../utils/format'

const DAYS: Array<{ key: keyof MeetingPolicy & `${string}_days`; label: string; hint: string }> = [
  { key: 'recording_days', label: 'Grabaciones (días)', hint: 'Audio y video originales.' },
  { key: 'transcript_days', label: 'Transcripciones (días)', hint: 'Texto de lo que se dijo.' },
  { key: 'report_days', label: 'Informes (días)', hint: 'Informes generados y exportables.' },
  { key: 'action_item_days', label: 'Compromisos (días)', hint: 'Decisiones y compromisos confirmados.' },
  { key: 'derived_days', label: 'Datos derivados (días)', hint: 'Resúmenes, temas, riesgos y propuestas.' },
]

type Draft = Record<string, string | boolean>

function toDraft(p: MeetingPolicy): Draft {
  return {
    keep_recordings: p.keep_recordings, allow_ai_analysis: p.allow_ai_analysis,
    max_duration_minutes: String(p.max_duration_minutes),
    ...Object.fromEntries(DAYS.map((d) => [d.key, String(p[d.key])])),
    header: p.template.header, footer: p.template.footer, accent: p.template.accent,
  }
}

export function MeetingsAdminTab() {
  const toast = useToast()
  const policy = useApi<MeetingPolicy>('/api/admin/meetings/policy')
  const status = useApi<MeetingsStatus>('/api/meetings/status')
  const activity = useApi<MeetingActivity[]>('/api/admin/meetings/activity')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (policy.data && draft === null) setDraft(toDraft(policy.data))
  const set = (k: string, v: string | boolean) => setDraft((d) => ({ ...d!, [k]: v }))
  const digits = (k: string) => (e: { target: { value: string } }) => set(k, e.target.value.replace(/\D/g, '').slice(0, 4))

  async function save() {
    if (!draft) return
    setBusy(true)
    setError(null)
    try {
      const saved = await api<MeetingPolicy>('/api/admin/meetings/policy', {
        method: 'PATCH',
        body: {
          keep_recordings: draft.keep_recordings, allow_ai_analysis: draft.allow_ai_analysis,
          max_duration_minutes: Number(draft.max_duration_minutes),
          ...Object.fromEntries(DAYS.map((d) => [d.key, Number(draft[d.key])])),
          template: { header: draft.header, footer: draft.footer, accent: draft.accent },
        },
      })
      policy.setData(saved)
      setDraft(toDraft(saved))
      toast('success', 'Política de reuniones guardada.')
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: string) {
    if (!window.confirm('¿Eliminar esta reunión con su grabación, transcripción e informes? No se puede deshacer y quedará registrado en la auditoría.')) return
    try {
      await api(`/api/admin/meetings/${id}`, { method: 'DELETE' })
      toast('success', 'Reunión eliminada.')
      activity.reload()
    } catch (e) {
      toast('error', errorMessage(e))
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card title="Transcripción local">
        {status.loading ? <LoadingRows rows={2} /> : status.error ? <ErrorState message={status.error} onRetry={status.reload} /> : (
          <div className="flex flex-col gap-2 text-sm">
            <p className="flex flex-wrap items-center gap-2">
              <Badge tone={status.data!.stt_installed ? 'good' : 'warn'}>{status.data!.stt_installed ? 'Instalado' : 'No instalado'}</Badge>
              <span>Motor {status.data!.stt_engine}, modelo «{status.data!.stt_model}». El audio se transcribe en este servidor y no se envía a terceros.</span>
            </p>
            {!status.data!.stt_installed && (
              <p className="text-tx-3">Para instalarlo, en el servidor ejecute <code className="font-mono">python -m app.cli stt-download</code> desde la carpeta backend (descarga el modelo una sola vez).</p>
            )}
          </div>
        )}
      </Card>

      <Card title="Privacidad y conservación">
        {policy.loading || !draft ? <LoadingRows rows={6} /> : policy.error ? <ErrorState message={policy.error} onRetry={policy.reload} /> : (
          <div className="flex flex-col gap-5">
            <label className="flex items-start gap-3 text-sm">
              <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={draft.keep_recordings as boolean}
                onChange={(e) => set('keep_recordings', e.target.checked)} />
              <span>
                <span className="block font-medium">Conservar las grabaciones</span>
                <span className="block text-[13px] text-tx-3">Si lo desactiva, el audio se transcribe y se descarta: solo queda el texto.</span>
              </span>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={draft.allow_ai_analysis as boolean}
                onChange={(e) => set('allow_ai_analysis', e.target.checked)} />
              <span>
                <span className="block font-medium">Permitir el análisis con IA de reuniones</span>
                <span className="block text-[13px] text-tx-3">Además, cada reunión necesita el consentimiento «Analizar con IA» y una clasificación permitida; las restringidas nunca se envían.</span>
              </span>
            </label>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {DAYS.map((d) => (
                <Field key={d.key} id={`pol-${d.key}`} label={d.label} hint={d.hint} inputMode="numeric"
                  value={draft[d.key] as string} onChange={digits(d.key)} />
              ))}
              <Field id="pol-max" label="Duración máxima (minutos)" hint="Entre 5 y 600." inputMode="numeric"
                value={draft.max_duration_minutes as string} onChange={digits('max_duration_minutes')} />
            </div>
            <p className="text-[13px] text-tx-3">
              Al vencer cada plazo, el contenido se elimina automáticamente (cada hora y al iniciar el servidor) y queda registrado en la auditoría.
              Nada se conserva indefinidamente.
            </p>

            <fieldset className="flex flex-col gap-3 border-t border-line pt-5">
              <legend className="mb-2 text-sm font-semibold">Plantilla corporativa de informes</legend>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field id="pol-header" label="Encabezado" hint="Por defecto, el nombre de la organización." maxLength={120}
                  value={draft.header as string} onChange={(e) => set('header', e.target.value)} />
                <Field id="pol-footer" label="Pie de página" maxLength={200}
                  value={draft.footer as string} onChange={(e) => set('footer', e.target.value)} />
              </div>
              <div className="flex items-end gap-3">
                <Field id="pol-accent" label="Color de acento (#rrggbb)" maxLength={7} className="w-48"
                  value={draft.accent as string} onChange={(e) => set('accent', e.target.value.trim())} />
                <span aria-hidden="true" className="mb-1.5 size-8 rounded-lg border border-line"
                  style={{ background: /^#[0-9a-fA-F]{6}$/.test(draft.accent as string) ? (draft.accent as string) : 'transparent' }} />
              </div>
            </fieldset>
            <FormError message={error} />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setDraft(toDraft(policy.data!))}>Descartar cambios</Button>
              <Button loading={busy} onClick={save}>Guardar</Button>
            </div>
          </div>
        )}
      </Card>

      <Card title="Reuniones de la organización">
        <p className="mb-4 text-sm text-tx-2">
          Solo metadatos: el título, la transcripción y los informes son visibles únicamente para el responsable y las personas con quienes la comparte.
          Puede eliminar una reunión ante una solicitud de supresión, sin ver su contenido.
        </p>
        {activity.loading ? <LoadingRows /> : activity.error ? <ErrorState message={activity.error} onRetry={activity.reload} /> :
          (activity.data ?? []).length === 0 ? <EmptyState title="Aún no hay reuniones" /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead className="text-left text-[12px] text-tx-3">
                  <tr><th className="py-2 font-medium">Fecha</th><th className="font-medium">Responsable</th><th className="font-medium">Tipo</th>
                    <th className="font-medium">Estado</th><th className="font-medium">Clasificación</th><th className="text-right font-medium">Duración</th>
                    <th className="text-right font-medium">Fragmentos</th><th /></tr>
                </thead>
                <tbody className="divide-y divide-line-2">
                  {activity.data!.map((m) => (
                    <tr key={m.id}>
                      <td className="num whitespace-nowrap py-2.5 text-tx-3">{formatDateTime(m.created_at)}</td>
                      <td>{m.owner_name}</td>
                      <td>{MODALITY_LABEL[m.modality]}</td>
                      <td><Badge tone={meetingTone(m.status)}>{MEETING_STATUS_LABEL[m.status]}</Badge></td>
                      <td>{CLASSIFICATION_LABEL[m.classification]}</td>
                      <td className="num text-right">{formatDuration(m.duration_seconds)}</td>
                      <td className="num text-right">{m.segments}</td>
                      <td className="text-right">
                        <Button size="sm" variant="danger" onClick={() => remove(m.id)}>Eliminar</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>
    </div>
  )
}
