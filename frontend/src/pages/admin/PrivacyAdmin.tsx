import { useState } from 'react'
import { Badge, Button, Card, Dialog, EmptyState, ErrorState, FormError, LoadingRows } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { PrivacyRequestItem, PrivacyStatus } from '../../types/api'
import { formatDate, formatDateTime, PRIVACY_KIND_LABEL, PRIVACY_STATUS_LABEL, privacyTone } from '../../utils/format'

function Respond({ req, onClose, onDone }: { req: PrivacyRequestItem; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  async function send(status: PrivacyStatus) {
    setBusy(status)
    setError(null)
    try {
      await api(`/api/admin/privacy-requests/${req.id}`, { method: 'PATCH', body: { status, response: text || null } })
      toast('success', status === 'en_tramite' ? 'Solicitud en trámite.' : 'Respuesta registrada; la persona la verá en Mi cuenta.')
      onDone()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <Dialog open onClose={onClose} title={PRIVACY_KIND_LABEL[req.kind]} wide>
      <div className="flex flex-col gap-4 text-sm">
        <p className="text-tx-3">{req.requester_name} · {req.requester_email} · recibida {formatDateTime(req.created_at)} · vence {formatDate(req.due_at)}</p>
        <blockquote className="whitespace-pre-wrap rounded-xl bg-soft px-4 py-3">{req.detail}</blockquote>
        {req.kind === 'eliminacion' && (
          <p className="text-[13px] text-tx-3">
            Para atender una eliminación, borre los datos con las herramientas existentes (documentos, conversaciones, reuniones, conjuntos de datos) y explique en la respuesta qué se eliminó.
            Los registros de auditoría y de seguridad se conservan por obligación de trazabilidad, y los respaldos cifrados los conservan hasta su vencimiento: indíquelo si aplica.
          </p>
        )}
        <div className="flex flex-col gap-1.5">
          <label htmlFor="pr-resp" className="text-[13px] font-medium text-tx-2">Respuesta a la persona</label>
          <textarea id="pr-resp" rows={4} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)}
            className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[15px] outline-none focus:border-ink" />
        </div>
        <FormError message={error} />
        <div className="flex flex-wrap justify-end gap-2">
          {req.status === 'recibida' && <Button variant="ghost" loading={busy === 'en_tramite'} onClick={() => send('en_tramite')}>Marcar en trámite</Button>}
          <Button variant="ghost" disabled={!text.trim()} loading={busy === 'rechazada'} onClick={() => send('rechazada')}>Rechazar con motivo</Button>
          <Button disabled={!text.trim()} loading={busy === 'resuelta'} onClick={() => send('resuelta')}>Responder y resolver</Button>
        </div>
      </div>
    </Dialog>
  )
}

export function PrivacyAdminTab() {
  const { data, loading, error, reload } = useApi<PrivacyRequestItem[]>('/api/admin/privacy-requests')
  const [open, setOpen] = useState<PrivacyRequestItem | null>(null)
  return (
    <Card title="Solicitudes de privacidad">
      <p className="mb-4 max-w-2xl text-sm text-tx-2">
        Consultas, correcciones, eliminaciones y revocaciones de los titulares. El plazo mostrado es orientativo
        (10 días hábiles para consultas y 15 para reclamos, Ley 1581): el sistema descuenta fines de semana, no festivos.
      </p>
      {loading ? <LoadingRows /> : error ? <ErrorState message={error} onRetry={reload} /> :
        (data ?? []).length === 0 ? <EmptyState title="No hay solicitudes" /> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-sm">
              <thead className="text-left text-[12px] text-tx-3">
                <tr><th className="py-2 font-medium">Persona</th><th className="font-medium">Tipo</th><th className="font-medium">Estado</th>
                  <th className="font-medium">Vence</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-line-2">
                {data!.map((r) => (
                  <tr key={r.id}>
                    <td className="py-2.5 pr-3">{r.requester_name}<span className="block text-[12px] text-tx-3">{r.requester_email}</span></td>
                    <td className="pr-3">{PRIVACY_KIND_LABEL[r.kind]}</td>
                    <td className="pr-3"><Badge tone={privacyTone(r)}>{r.overdue ? 'Vencida' : PRIVACY_STATUS_LABEL[r.status]}</Badge></td>
                    <td className="num pr-3 text-tx-3">{formatDate(r.due_at)}</td>
                    <td className="text-right">
                      {r.resolved_at ? <span className="text-[13px] text-tx-3">Respondida {formatDate(r.resolved_at)}</span>
                        : <Button size="sm" variant="ghost" onClick={() => setOpen(r)}>Atender</Button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {open && <Respond req={open} onClose={() => setOpen(null)} onDone={() => { setOpen(null); reload() }} />}
    </Card>
  )
}
