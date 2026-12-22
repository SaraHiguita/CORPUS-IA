import { useState } from 'react'
import { Badge, Button, Card, Dialog, EmptyState, ErrorState, Field, FormError, LoadingRows } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { AgentActivity, AgentInfo } from '../../types/api'
import { EXECUTION_STATUS_LABEL, executionTone, formatDateTime, formatNumber } from '../../utils/format'

function EditAgentDialog({ agent, onClose, onSaved }: { agent: AgentInfo | null; onClose: () => void; onSaved: (a: AgentInfo) => void }) {
  const [tools, setTools] = useState<string[]>([])
  const [limits, setLimits] = useState({ max_steps: '', max_tool_calls: '', max_tokens: '' })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)

  if (agent && loadedFor !== agent.slug) {
    setLoadedFor(agent.slug)
    setTools(agent.tools.map((t) => t.name))
    setLimits({ max_steps: String(agent.limits.max_steps), max_tool_calls: String(agent.limits.max_tool_calls),
      max_tokens: String(agent.limits.max_tokens) })
    setError(null)
  }

  async function save() {
    if (!agent) return
    setBusy(true)
    setError(null)
    try {
      onSaved(await api<AgentInfo>(`/api/agents/${agent.slug}`, { method: 'PATCH', body: {
        tools, max_steps: Number(limits.max_steps), max_tool_calls: Number(limits.max_tool_calls),
        max_tokens: Number(limits.max_tokens) } }))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const close = () => { setLoadedFor(null); onClose() }
  return (
    <Dialog open={agent !== null} onClose={close} title={agent ? `Configurar: ${agent.name}` : ''}>
      {agent && (
        <div className="flex flex-col gap-5">
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-[13px] font-medium text-tx-2">Herramientas permitidas</legend>
            {agent.ceiling_tools.map((t) => (
              <label key={t.name} className="flex items-start gap-3 text-sm">
                <input type="checkbox" className="mt-1 accent-[var(--coral)]" checked={tools.includes(t.name)}
                  onChange={(e) => setTools(e.target.checked ? [...tools, t.name] : tools.filter((x) => x !== t.name))} />
                <span>
                  <span className="block font-medium">{t.label}{t.needs_approval ? ' (requiere aprobación)' : ''}</span>
                  <span className="block text-[13px] text-tx-3">{t.description}</span>
                </span>
              </label>
            ))}
            <p className="text-[12px] text-tx-3">Solo se pueden quitar herramientas: el máximo de cada agente está fijado en el sistema.</p>
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field id="lim-steps" label={`Pasos (máx. ${agent.ceiling.max_steps})`} inputMode="numeric" value={limits.max_steps}
              onChange={(e) => setLimits({ ...limits, max_steps: e.target.value.replace(/\D/g, '') })} />
            <Field id="lim-tools" label={`Herramientas (máx. ${agent.ceiling.max_tool_calls})`} inputMode="numeric" value={limits.max_tool_calls}
              onChange={(e) => setLimits({ ...limits, max_tool_calls: e.target.value.replace(/\D/g, '') })} />
            <Field id="lim-tokens" label={`Tokens (máx. ${formatNumber(agent.ceiling.max_tokens)})`} inputMode="numeric" value={limits.max_tokens}
              onChange={(e) => setLimits({ ...limits, max_tokens: e.target.value.replace(/\D/g, '') })} />
          </div>
          <FormError message={error} />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={close}>Cancelar</Button>
            <Button loading={busy} onClick={save}>Guardar</Button>
          </div>
        </div>
      )}
    </Dialog>
  )
}

export function AgentsAdminTab() {
  const toast = useToast()
  const agents = useApi<AgentInfo[]>('/api/agents')
  const activity = useApi<AgentActivity[]>('/api/agents/activity')
  const [editing, setEditing] = useState<AgentInfo | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  function replace(a: AgentInfo) {
    agents.setData((agents.data ?? []).map((x) => (x.slug === a.slug ? a : x)))
  }

  async function toggle(a: AgentInfo) {
    setBusy(a.slug)
    try {
      replace(await api<AgentInfo>(`/api/agents/${a.slug}`, { method: 'PATCH', body: { enabled: !a.enabled } }))
      toast('success', a.enabled ? `${a.name} desactivado.` : `${a.name} activado.`)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card title="Agentes de la organización">
        <p className="mb-4 text-sm text-tx-2">
          Cada agente actúa con los permisos de quien le encarga la tarea. Aquí puede desactivarlo, quitarle herramientas o bajar
          sus límites; no es posible darle más de lo que el sistema le permite.
        </p>
        {agents.loading ? <LoadingRows rows={5} /> : agents.error ? <ErrorState message={agents.error} onRetry={agents.reload} /> : (
          <ul className="divide-y divide-line-2">
            {(agents.data ?? []).map((a) => (
              <li key={a.slug} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium">{a.name}</p>
                  <p className="text-[13px] text-tx-3">
                    {a.available ? `${a.tools.length} de ${a.ceiling_tools.length} herramientas · ${a.limits.max_steps} pasos · ${a.limits.max_tool_calls} usos · ${formatNumber(a.limits.max_tokens)} tokens`
                      : a.unavailable_reason}
                  </p>
                </div>
                <span className="flex items-center gap-2">
                  {!a.available ? <Badge>Próximamente</Badge> : (
                    <>
                      <Badge tone={a.enabled ? 'good' : 'warn'}>{a.enabled ? 'Activo' : 'Desactivado'}</Badge>
                      <Button size="sm" variant="secondary" onClick={() => setEditing(a)}>Configurar</Button>
                      <Button size="sm" variant={a.enabled ? 'danger' : 'secondary'} loading={busy === a.slug} onClick={() => toggle(a)}>
                        {a.enabled ? 'Desactivar' : 'Activar'}
                      </Button>
                    </>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Actividad reciente">
        <p className="mb-4 text-sm text-tx-2">Solo metadatos: las tareas, los datos consultados y las respuestas son privados de cada persona.</p>
        {activity.loading ? <LoadingRows /> : activity.error ? <ErrorState message={activity.error} onRetry={activity.reload} /> :
          (activity.data ?? []).length === 0 ? <EmptyState title="Sin actividad de agentes" /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-sm">
                <thead className="text-left text-[12px] text-tx-3">
                  <tr><th className="py-2 font-medium">Fecha</th><th className="font-medium">Persona</th><th className="font-medium">Agente</th>
                    <th className="font-medium">Estado</th><th className="text-right font-medium">Pasos</th><th className="text-right font-medium">Herramientas</th>
                    <th className="text-right font-medium">Tokens</th></tr>
                </thead>
                <tbody className="divide-y divide-line-2">
                  {activity.data!.map((e) => (
                    <tr key={e.id}>
                      <td className="num whitespace-nowrap py-2.5 text-tx-3">{formatDateTime(e.created_at)}</td>
                      <td>{e.user_name ?? '—'}</td>
                      <td>{e.agent_name}{e.parent_id ? <span className="text-tx-3"> (delegado)</span> : null}</td>
                      <td><Badge tone={executionTone(e.status)}>{EXECUTION_STATUS_LABEL[e.status]}</Badge></td>
                      <td className="num text-right">{e.model_turns}</td>
                      <td className="num text-right">{e.tool_calls}</td>
                      <td className="num text-right">{formatNumber(e.tokens)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      <EditAgentDialog agent={editing} onClose={() => setEditing(null)} onSaved={(a) => {
        replace(a)
        setEditing(null)
        toast('success', 'Configuración guardada.')
      }} />
    </div>
  )
}
