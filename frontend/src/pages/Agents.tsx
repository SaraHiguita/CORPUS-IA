import { useEffect, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { Badge, Button, Card, cx, Dialog, EmptyState, ErrorState, FormError, LoadingRows } from '../components/ui'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { AgentApprovalInfo, AgentInfo, AgentsStatus, ExecutionDetail, ExecutionSummary } from '../types/api'
import { EXECUTION_STATUS_LABEL, executionTone, formatDateTime, formatNumber, formatRelative } from '../utils/format'
import { ApprovalActions, ArgsView, ChildRun, Timeline } from './agents/Timeline'

const ACTIVE = new Set(['queued', 'running'])
const MAX_TASK = 4000

const TABS = [
  { key: 'agentes', label: 'Agentes' },
  { key: 'tareas', label: 'Mis tareas' },
  { key: 'aprobaciones', label: 'Aprobaciones' },
] as const
type TabKey = (typeof TABS)[number]['key']

/* ---------------------------------------------------------------- catalog */

function LaunchDialog({ agent, onClose, onLaunched }: { agent: AgentInfo | null; onClose: () => void; onLaunched: (d: ExecutionDetail) => void }) {
  const [task, setTask] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!agent) return
    setBusy(true)
    setError(null)
    try {
      onLaunched(await api<ExecutionDetail>(`/api/agents/${agent.slug}/executions`, { method: 'POST', body: { task } }))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const writes = agent?.tools.filter((t) => t.needs_approval) ?? []
  return (
    <Dialog open={agent !== null} onClose={onClose} title={agent ? `Encargar a: ${agent.name}` : ''}>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="agent-task" className="text-[13px] font-medium text-tx-2">¿Qué necesita?</label>
          <textarea id="agent-task" value={task} onChange={(e) => setTask(e.target.value.slice(0, MAX_TASK))} rows={6} required
            placeholder="Ejemplo: compara las ventas de este trimestre con el anterior por ciudad y dime dónde cayeron."
            className="rounded-xl border border-line bg-surface px-3.5 py-3 text-[15px] text-ink outline-none placeholder:text-tx-3 focus:border-ink" />
          <p className="num self-end text-[12px] text-tx-3">{formatNumber(task.length)} / {formatNumber(MAX_TASK)}</p>
        </div>
        <ul className="list-disc space-y-1 pl-5 text-[13px] text-tx-2">
          <li>Trabaja con sus permisos: solo ve los documentos y datos a los que usted tiene acceso.</li>
          {writes.length > 0
            ? <li>Antes de {writes.map((t) => t.label.toLowerCase()).join(' o ')} le pedirá su aprobación.</li>
            : <li>Solo puede consultar; no crea ni modifica nada.</li>}
          <li>Lo que consulta se envía al proveedor de IA autorizado por su organización; las claves y contraseñas se ocultan.</li>
        </ul>
        <FormError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
          <Button type="submit" loading={busy} disabled={!task.trim()}>Encargar</Button>
        </div>
      </form>
    </Dialog>
  )
}

function AgentCard({ agent, aiEnabled, onLaunch }: { agent: AgentInfo; aiEnabled: boolean; onLaunch: () => void }) {
  const reason = !agent.available ? agent.unavailable_reason ?? 'No disponible.'
    : !agent.enabled ? 'Un administrador desactivó este agente.'
      : !aiEnabled ? 'La organización aún no autoriza el proveedor de IA.' : null
  return (
    <Card className="flex flex-col">
      <div className="mb-3 flex items-start justify-between gap-3">
        <h2 className="font-display text-lg font-semibold tracking-tight">{agent.name}</h2>
        {!agent.available ? <Badge>Próximamente</Badge> : !agent.enabled ? <Badge tone="warn">Desactivado</Badge> : null}
      </div>
      <p className="mb-4 text-sm text-tx-2">{agent.objective}</p>
      {agent.tools.length > 0 && (
        <ul className="mb-4 flex flex-wrap gap-1.5" aria-label="Herramientas">
          {agent.tools.map((t) => (
            <li key={t.name} title={t.description}>
              <Badge tone={t.needs_approval ? 'warn' : 'neutral'}>{t.label}{t.needs_approval ? ' · con aprobación' : ''}</Badge>
            </li>
          ))}
        </ul>
      )}
      <p className="mb-4 mt-auto text-[12px] text-tx-3">
        Hasta {agent.limits.max_steps} pasos y {agent.limits.max_tool_calls} usos de herramientas por tarea.
      </p>
      {reason && <p className="mb-3 text-[13px] text-tx-3">{reason}</p>}
      <Button className="self-start" disabled={reason !== null} onClick={onLaunch}>Encargar tarea</Button>
    </Card>
  )
}

/* ---------------------------------------------------------------- executions */

function ExecutionView({ id, onChanged }: { id: string; onChanged: () => void }) {
  const toast = useToast()
  const { data, error, loading, reload, setData } = useApi<ExecutionDetail>(`/api/agents/executions/${id}`)
  const [cancelling, setCancelling] = useState(false)
  const active = data ? ACTIVE.has(data.status) : false

  useEffect(() => {
    if (!active) return
    const t = setInterval(() => {
      api<ExecutionDetail>(`/api/agents/executions/${id}`).then((d) => {
        setData(d)
        if (!ACTIVE.has(d.status)) onChanged()
      }).catch(() => undefined)
    }, 1500)
    return () => clearInterval(t)
  }, [active, id, setData, onChanged])

  if (loading && !data) return <Card><LoadingRows rows={5} /></Card>
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (!data) return null
  const decided = (d: ExecutionDetail) => { setData(d); onChanged() }

  return (
    <Card>
      <header className="mb-5 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[12px] font-medium uppercase tracking-wider text-tx-3">{data.agent_name}</p>
          <span className="flex items-center gap-2">
            <Badge tone={executionTone(data.status)}>{EXECUTION_STATUS_LABEL[data.status]}</Badge>
            {(data.status === 'running' || data.status === 'queued' || data.status === 'awaiting_approval') && (
              <Button size="sm" variant="secondary" loading={cancelling} onClick={async () => {
                setCancelling(true)
                try {
                  setData(await api<ExecutionDetail>(`/api/agents/executions/${id}/cancel`, { method: 'POST' }))
                  onChanged()
                } catch (e) {
                  toast('error', errorMessage(e))
                } finally {
                  setCancelling(false)
                }
              }}>Cancelar</Button>
            )}
          </span>
        </div>
        <p className="whitespace-pre-wrap text-[15px]">{data.task}</p>
        <p className="text-[12px] text-tx-3">
          {formatDateTime(data.created_at)} · {data.model_turns}/{data.limits.max_steps} pasos · {data.tool_calls}/{data.limits.max_tool_calls} herramientas
          · {formatNumber(data.tokens)} tokens{data.model ? ` · ${data.model}` : ''}
          {data.redactions > 0 ? ` · ${data.redactions} dato(s) sensible(s) ocultado(s)` : ''}
        </p>
      </header>

      {data.steps.length === 0 && active
        ? <p className="flex items-center gap-2 text-sm text-tx-3" role="status">El agente está empezando…</p>
        : <Timeline steps={data.steps} executionId={data.id} onDecided={decided} />}
      {active && data.steps.length > 0 && <p className="mt-3 text-sm text-tx-3" role="status">Trabajando…</p>}

      {data.children.length > 0 && (
        <section className="mt-6 flex flex-col gap-3">
          <h3 className="text-sm font-semibold">Subtareas delegadas</h3>
          {data.children.map((c) => <ChildRun key={c.id} child={c} parentId={data.id} onDecided={decided} />)}
        </section>
      )}
    </Card>
  )
}

function TasksTab({ selected, select, refreshKey, onChanged }: { selected: string | null; select: (id: string) => void; refreshKey: number; onChanged: () => void }) {
  const list = useApi<ExecutionSummary[]>(`/api/agents/executions?k=${refreshKey}`)
  const anyActive = (list.data ?? []).some((e) => ACTIVE.has(e.status))
  const { reload } = list
  useEffect(() => {
    if (!anyActive) return
    const t = setInterval(reload, 3000)
    return () => clearInterval(t)
  }, [anyActive, reload])

  if (list.loading && !list.data) return <Card><LoadingRows rows={4} /></Card>
  if (list.error) return <ErrorState message={list.error} onRetry={list.reload} />
  const items = list.data ?? []
  if (items.length === 0) return <EmptyState title="Aún no ha encargado tareas">Elija un agente en la pestaña «Agentes» y descríbale lo que necesita.</EmptyState>
  const current = selected ?? items[0].id

  return (
    <div className="grid gap-6 lg:grid-cols-[340px_1fr]">
      <ul className="flex flex-col gap-2" aria-label="Tareas">
        {items.map((e) => (
          <li key={e.id}>
            <button type="button" onClick={() => select(e.id)} aria-current={e.id === current ? 'true' : undefined}
              className={cx('w-full rounded-2xl border p-3.5 text-left transition',
                e.id === current ? 'border-ink bg-surface' : 'border-line bg-surface hover:bg-soft')}>
              <span className="mb-1 flex items-center justify-between gap-2">
                <span className="text-[12px] font-medium text-tx-3">{e.agent_name}</span>
                <Badge tone={executionTone(e.status)}>{EXECUTION_STATUS_LABEL[e.status]}</Badge>
              </span>
              <span className="line-clamp-2 block text-sm">{e.title}</span>
              <span className="mt-1 block text-[12px] text-tx-3">{formatRelative(e.created_at)}</span>
            </button>
          </li>
        ))}
      </ul>
      <ExecutionView key={current} id={current} onChanged={() => { list.reload(); onChanged() }} />
    </div>
  )
}

function ApprovalsTab({ refreshKey, onChanged, open }: { refreshKey: number; onChanged: () => void; open: (id: string) => void }) {
  const { data, error, loading, reload } = useApi<AgentApprovalInfo[]>(`/api/agents/approvals?k=${refreshKey}`)
  if (loading && !data) return <Card><LoadingRows rows={3} /></Card>
  if (error) return <ErrorState message={error} onRetry={reload} />
  if (!data?.length) return <EmptyState title="No hay acciones esperando su aprobación">Cuando un agente proponga guardar un análisis o crear un indicador, aparecerá aquí.</EmptyState>
  return (
    <div className="flex flex-col gap-4">
      {data.map((a) => (
        <Card key={a.id} eyebrow={a.agent_name} title={a.tool_label}
          action={<Badge tone="warn">Vence {formatRelative(a.expires_at)}</Badge>}>
          <p className="mb-3 text-sm text-tx-2">
            Tarea: <button type="button" className="text-ink underline underline-offset-2" onClick={() => open(a.execution_id)}>{a.execution_title}</button>
          </p>
          <div className="mb-4 rounded-xl border border-line p-3"><ArgsView args={a.args} /></div>
          <ApprovalActions approvalId={a.id} onDecided={() => { reload(); onChanged() }} />
        </Card>
      ))}
    </div>
  )
}

/* ---------------------------------------------------------------- page */

export default function Agents() {
  const [params, setParams] = useSearchParams()
  const tab: TabKey = TABS.find((t) => t.key === params.get('tab'))?.key ?? 'agentes'
  const selected = params.get('id')
  const status = useApi<AgentsStatus>('/api/agents/status')
  const agents = useApi<AgentInfo[]>('/api/agents')
  const [launching, setLaunching] = useState<AgentInfo | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const toast = useToast()

  const go = (key: TabKey, id?: string) => setParams(id ? { tab: key, id } : { tab: key }, { replace: true })
  const changed = () => { setRefreshKey((k) => k + 1); status.reload() }
  const pending = status.data?.pending_approvals ?? 0
  const aiEnabled = status.data?.ai_enabled ?? false

  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-[32px] font-semibold tracking-tight">Agentes</h1>
        <p className="text-[15px] text-tx-3">Agentes especializados que trabajan con sus permisos. Nada se crea ni se modifica sin su aprobación.</p>
      </header>

      {status.data && !aiEnabled && (
        <div role="status" className="rounded-2xl border border-amber bg-amber-soft/50 px-5 py-4 text-sm">
          <p className="font-medium">Los agentes aún no pueden trabajar.</p>
          <p className="text-tx-2">Necesitan el proveedor de IA y la organización todavía no lo ha autorizado. Un propietario puede hacerlo en Administración › IA.</p>
        </div>
      )}

      <nav aria-label="Secciones de agentes" className="flex gap-1 border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => go(t.key)} aria-current={tab === t.key ? 'page' : undefined}
            className={cx('-mb-px flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition',
              tab === t.key ? 'border-coral text-ink' : 'border-transparent text-tx-3 hover:text-ink')}>
            {t.label}
            {t.key === 'aprobaciones' && pending > 0 && (
              <span className="num grid min-w-5 place-items-center rounded-full bg-coral px-1.5 text-[11px] font-semibold text-white"
                aria-label={`${pending} pendientes`}>{pending}</span>
            )}
          </button>
        ))}
      </nav>

      {tab === 'agentes' && (
        agents.loading ? <LoadingRows rows={6} /> : agents.error ? <ErrorState message={agents.error} onRetry={agents.reload} /> : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {(agents.data ?? []).map((a) => <AgentCard key={a.slug} agent={a} aiEnabled={aiEnabled} onLaunch={() => setLaunching(a)} />)}
          </div>
        )
      )}
      {tab === 'tareas' && <TasksTab selected={selected} select={(id) => go('tareas', id)} refreshKey={refreshKey} onChanged={changed} />}
      {tab === 'aprobaciones' && <ApprovalsTab refreshKey={refreshKey} onChanged={changed} open={(id) => go('tareas', id)} />}

      <LaunchDialog key={launching?.slug ?? 'none'} agent={launching} onClose={() => setLaunching(null)} onLaunched={(d) => {
        setLaunching(null)
        toast('success', `${d.agent_name} recibió la tarea.`)
        changed()
        go('tareas', d.id)
      }} />
    </div>
  )
}
