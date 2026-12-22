import { useState } from 'react'
import Markdown from '../../components/Markdown'
import { Badge, Button, cx } from '../../components/ui'
import { useToast } from '../../context/toast'
import { errorMessage } from '../../hooks/useApi'
import { api, download } from '../../services/api'
import type { AgentStepInfo, ChildExecution, ExecutionDetail } from '../../types/api'
import { EXECUTION_STATUS_LABEL, executionTone, formatDateTime, formatNumber } from '../../utils/format'

function label(key: string): string {
  const s = key.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** Shows exactly the arguments the platform validated (what will run, or what ran). */
export function ArgsView({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args)
  if (entries.length === 0) return <p className="text-[13px] text-tx-3">Sin argumentos.</p>
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-tx-3">{label(k)}</dt>
          <dd className="min-w-0 break-words">
            {v !== null && typeof v === 'object' ? (
              <pre className="max-h-48 overflow-auto rounded-lg bg-soft px-2.5 py-1.5 font-mono text-[12px] leading-relaxed">
                {JSON.stringify(v, null, 2)}
              </pre>
            ) : typeof v === 'boolean' ? (v ? 'Sí' : 'No') : v === null ? '—' : String(v)}
          </dd>
        </div>
      ))}
    </dl>
  )
}

const STEP_STATUS: Record<AgentStepInfo['status'], { text: string; tone: 'neutral' | 'good' | 'warn' | 'bad' }> = {
  ok: { text: 'Hecho', tone: 'good' },
  error: { text: 'Error', tone: 'warn' },
  denied: { text: 'Denegado', tone: 'bad' },
  pending: { text: 'Pendiente', tone: 'warn' },
  approved: { text: 'Aprobado', tone: 'good' },
  rejected: { text: 'Rechazado', tone: 'neutral' },
  expired: { text: 'Vencido', tone: 'neutral' },
}

function Dot({ kind, status }: { kind: AgentStepInfo['kind']; status: AgentStepInfo['status'] }) {
  const color = status === 'denied' ? 'bg-coral' : status === 'pending' ? 'bg-amber' : kind === 'final' ? 'bg-green'
    : kind === 'error' ? 'bg-coral' : 'bg-tx-3'
  return <span aria-hidden="true" className={cx('mt-1.5 size-2.5 shrink-0 rounded-full ring-4 ring-surface', color)} />
}

export function ApprovalActions({ approvalId, onDecided }: { approvalId: string; onDecided: (d: ExecutionDetail) => void }) {
  const toast = useToast()
  const [busy, setBusy] = useState<'yes' | 'no' | null>(null)
  async function decide(approve: boolean) {
    setBusy(approve ? 'yes' : 'no')
    try {
      const d = await api<ExecutionDetail>(`/api/agents/approvals/${approvalId}`, { method: 'POST', body: { approve } })
      toast('success', approve ? 'Acción aprobada: el agente continúa.' : 'Acción rechazada: no se ejecutó.')
      onDecided(d)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" loading={busy === 'yes'} disabled={busy !== null} onClick={() => decide(true)}>Aprobar y ejecutar</Button>
      <Button size="sm" variant="secondary" loading={busy === 'no'} disabled={busy !== null} onClick={() => decide(false)}>Rechazar</Button>
    </div>
  )
}

function Step({ step, executionId, onDecided }: { step: AgentStepInfo; executionId: string; onDecided: (d: ExecutionDetail) => void }) {
  const toast = useToast()
  const [downloading, setDownloading] = useState(false)
  const status = STEP_STATUS[step.status]

  if (step.kind === 'final') {
    return (
      <li className="flex gap-3">
        <Dot kind={step.kind} status={step.status} />
        <div className="min-w-0 flex-1 rounded-2xl border border-line bg-surface p-4">
          <p className="mb-2 text-[12px] font-medium uppercase tracking-wider text-tx-3">Respuesta del agente</p>
          <Markdown text={step.text ?? ''} />
        </div>
      </li>
    )
  }
  if (step.kind === 'error') {
    return (
      <li className="flex gap-3">
        <Dot kind={step.kind} status={step.status} />
        <p role="alert" className="flex-1 rounded-xl bg-coral-soft px-3.5 py-2.5 text-sm text-coral-ink">{step.text}</p>
      </li>
    )
  }
  if (step.kind === 'model') {
    return (
      <li className="flex gap-3">
        <Dot kind={step.kind} status={step.status} />
        <div className="min-w-0 flex-1 text-sm">
          {step.text ? <p className="text-tx-2">{step.text}</p> : <p className="text-tx-3">Decidió usar herramientas.</p>}
        </div>
      </li>
    )
  }

  const pending = step.kind === 'approval' && step.status === 'pending'
  return (
    <li className="flex gap-3">
      <Dot kind={step.kind} status={step.status} />
      <div className={cx('min-w-0 flex-1 rounded-2xl border p-3.5', pending ? 'border-amber bg-amber-soft/40' : 'border-line bg-surface')}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm font-medium">
            {step.kind === 'approval' ? 'Pide aprobación: ' : ''}{step.tool_label ?? step.tool}
          </p>
          <span className="flex items-center gap-2">
            {step.duration_ms !== null && <span className="num text-[12px] text-tx-3">{formatNumber(step.duration_ms)} ms</span>}
            <Badge tone={status.tone}>{status.text}</Badge>
          </span>
        </div>
        {step.summary && <p className="mt-1 text-[13px] text-tx-2">{step.summary}</p>}
        {step.args && (pending ? (
          <div className="mt-3 rounded-xl border border-line bg-surface p-3"><ArgsView args={step.args} /></div>
        ) : (
          <details className="mt-2">
            <summary className="cursor-pointer text-[12px] text-tx-3 hover:text-ink">Ver argumentos</summary>
            <div className="mt-2"><ArgsView args={step.args} /></div>
          </details>
        ))}
        {pending && step.approval_id && (
          <div className="mt-3 flex flex-col gap-2">
            <p className="text-[13px] text-tx-2">Nada se ha ejecutado todavía. Si aprueba, se hará exactamente lo que ve arriba, con sus permisos.</p>
            <ApprovalActions approvalId={step.approval_id} onDecided={onDecided} />
          </div>
        )}
        {step.report_title && (
          <Button size="sm" variant="secondary" className="mt-3" loading={downloading} onClick={async () => {
            setDownloading(true)
            try {
              await download(`/api/agents/executions/${executionId}/steps/${step.id}/report`, `${step.report_title}.pdf`)
            } catch (e) {
              toast('error', errorMessage(e))
            } finally {
              setDownloading(false)
            }
          }}>Descargar «{step.report_title}» (PDF)</Button>
        )}
      </div>
    </li>
  )
}

export function Timeline({ steps, executionId, onDecided }: { steps: AgentStepInfo[]; executionId: string; onDecided: (d: ExecutionDetail) => void }) {
  return (
    <ol className="relative flex flex-col gap-3 before:absolute before:bottom-2 before:left-[4.5px] before:top-2 before:w-px before:bg-line">
      {steps.map((s) => <Step key={s.id} step={s} executionId={executionId} onDecided={onDecided} />)}
    </ol>
  )
}

export function ChildRun({ child, parentId, onDecided }: { child: ChildExecution; parentId: string; onDecided: (d: ExecutionDetail) => void }) {
  return (
    <details className="rounded-2xl border border-line bg-soft/50 p-4">
      <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">{child.agent_name}: <span className="font-normal text-tx-2">{child.title}</span></span>
        <Badge tone={executionTone(child.status)}>{EXECUTION_STATUS_LABEL[child.status]}</Badge>
      </summary>
      <div className="mt-4">
        <Timeline steps={child.steps} executionId={parentId} onDecided={onDecided} />
        <p className="mt-3 text-[12px] text-tx-3">
          {child.model_turns} paso(s) · {child.tool_calls} herramienta(s) · {formatNumber(child.tokens)} tokens · {formatDateTime(child.created_at)}
        </p>
      </div>
    </details>
  )
}
