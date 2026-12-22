import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows } from '../components/ui'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { download } from '../services/api'
import type { AgentReport, Analysis, MeetingReportInfo } from '../types/api'
import { formatRelative } from '../utils/format'

/** One place for every report a person can produce or download. Each file is generated on the
 *  server at the moment of download, with that person's current permissions. */

function useDownload() {
  const toast = useToast()
  const [busy, setBusy] = useState<string | null>(null)
  async function get(key: string, path: string, name: string) {
    setBusy(key)
    try {
      await download(path, name)
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return { busy, get }
}

function Row({ title, meta, children }: { title: ReactNode; meta: ReactNode; children: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{title}</p>
        <p className="text-[12.5px] text-tx-3">{meta}</p>
      </div>
      <div className="flex flex-wrap gap-1">{children}</div>
    </li>
  )
}

function ListCard<T>({ title, hint, state, empty, render }: {
  title: string
  hint: string
  state: { data: T[] | null; loading: boolean; error: string | null; reload: () => void }
  empty: ReactNode
  render: (item: T) => ReactNode
}) {
  return (
    <Card title={title}>
      <p className="-mt-2 mb-2 text-[13px] text-tx-3">{hint}</p>
      {state.loading ? <LoadingRows rows={3} /> : state.error ? <ErrorState message={state.error} onRetry={state.reload} /> :
        (state.data ?? []).length === 0 ? empty : (
          <ul className="flex max-h-[420px] flex-col divide-y divide-line-2 overflow-y-auto">{(state.data ?? []).map(render)}</ul>
        )}
    </Card>
  )
}

export default function Reports() {
  const { can } = useAuth()
  const dl = useDownload()
  const analytics = can('analytics:use')
  const analyses = useApi<Analysis[]>(analytics ? '/api/analytics/analyses' : null)
  const meetingReports = useApi<MeetingReportInfo[]>(can('meetings:use') ? '/api/meetings/reports' : null)
  const agentReports = useApi<AgentReport[]>(can('agents:use') ? '/api/reports/agents' : null)

  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-[32px] font-semibold tracking-tight">Informes</h1>
        <p className="text-[15px] text-tx-3">
          Todos los informes que puede generar o descargar. Cada archivo se crea al descargarlo, con sus permisos actuales
          y la clasificación más alta de los datos que contiene.
        </p>
      </header>

      {analytics && (
        <Card title="Informes ejecutivos">
          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-2 rounded-2xl bg-soft p-4">
              <p className="font-medium">Informe ejecutivo de indicadores</p>
              <p className="flex-1 text-[13px] text-tx-3">Valor actual, variación frente al periodo anterior, metas, tendencia y valores atípicos de cada indicador que usted puede ver.</p>
              <div><Button size="sm" loading={dl.busy === 'exec'} onClick={() => dl.get('exec', '/api/analytics/reports/executive', 'informe-ejecutivo.pdf')}>Descargar PDF</Button></div>
            </div>
            <div className="flex flex-col gap-2 rounded-2xl bg-soft p-4">
              <p className="font-medium">Reporte de riesgos</p>
              <p className="flex-1 text-[13px] text-tx-3">
                Indicadores fuera de meta o con valores atípicos, riesgos registrados en reuniones y compromisos vencidos.
                Solo incluye lo confirmado por una persona.
              </p>
              <div><Button size="sm" loading={dl.busy === 'risk'} onClick={() => dl.get('risk', '/api/reports/risks', 'reporte-de-riesgos.pdf')}>Descargar PDF</Button></div>
            </div>
          </div>
          <p className="mt-3 text-[12.5px] text-tx-3">
            Las cifras se calculan directamente de los datos; estos informes no contienen interpretaciones ni recomendaciones de IA.
          </p>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {analytics && (
          <ListCard title="Análisis guardados" hint="Consultas guardadas en Análisis › Explorar, exportables con sus gráficos."
            state={analyses}
            empty={<EmptyState title="Sin análisis guardados">Guarde una consulta en <Link className="underline" to="/analisis?tab=explorar">Análisis › Explorar</Link>.</EmptyState>}
            render={(a) => (
              <Row key={a.id} title={a.name} meta={<>{a.dataset_title} · {a.created_by_name ?? '—'} · {formatRelative(a.updated_at)}</>}>
                <Button size="sm" variant="ghost" loading={dl.busy === `a-pdf-${a.id}`}
                  onClick={() => dl.get(`a-pdf-${a.id}`, `/api/analytics/analyses/${encodeURIComponent(a.id)}/export?format=pdf`, `${a.name}.pdf`)}>PDF</Button>
                <Button size="sm" variant="ghost" loading={dl.busy === `a-xlsx-${a.id}`}
                  onClick={() => dl.get(`a-xlsx-${a.id}`, `/api/analytics/analyses/${encodeURIComponent(a.id)}/export?format=xlsx`, `${a.name}.xlsx`)}>Excel</Button>
              </Row>
            )} />
        )}

        {can('meetings:use') && (
          <ListCard title="Informes de reuniones" hint="Minutas, actas e informes generados en las reuniones que usted puede ver."
            state={meetingReports}
            empty={<EmptyState title="Sin informes de reuniones">Genérelos desde la pestaña Informes de cada <Link className="underline" to="/reuniones">reunión</Link>.</EmptyState>}
            render={(r) => (
              <Row key={r.id} title={<>{r.meeting_title ?? 'Reunión'} <Badge>{r.template_title}</Badge></>}
                meta={<>{r.created_by_name ?? '—'} · {formatRelative(r.created_at)}</>}>
                {(['pdf', 'docx', 'xlsx'] as const).map((f) => (
                  <Button key={f} size="sm" variant="ghost" loading={dl.busy === `m-${f}-${r.id}`}
                    onClick={() => dl.get(`m-${f}-${r.id}`, `/api/meetings/${encodeURIComponent(r.meeting_id)}/reports/${encodeURIComponent(r.id)}/export?format=${f}`,
                      `${r.template_title}.${f}`)}>
                    {f === 'pdf' ? 'PDF' : f === 'docx' ? 'Word' : 'Excel'}
                  </Button>
                ))}
              </Row>
            )} />
        )}

        {can('agents:use') && (
          <ListCard title="Preparados por sus agentes" hint="Informes en PDF que sus agentes prepararon; se regeneran con sus permisos actuales."
            state={agentReports}
            empty={<EmptyState title="Sin informes de agentes">Pida un informe al agente de análisis en <Link className="underline" to="/agentes">Agentes</Link>.</EmptyState>}
            render={(r) => (
              <Row key={r.step_id} title={r.title} meta={<>{r.agent} · {formatRelative(r.created_at)}</>}>
                <Button size="sm" variant="ghost" loading={dl.busy === `g-${r.step_id}`} disabled={!analytics}
                  title={analytics ? undefined : 'Requiere permiso de análisis'}
                  onClick={() => dl.get(`g-${r.step_id}`, `/api/agents/executions/${encodeURIComponent(r.execution_id)}/steps/${r.step_id}/report`, `${r.title}.pdf`)}>PDF</Button>
              </Row>
            )} />
        )}

        <Card title="Conversaciones con el asistente">
          <p className="text-[13px] text-tx-3">
            Cada conversación se puede exportar a Markdown, Word o PDF desde el <Link className="underline" to="/asistente">Asistente</Link>,
            con sus fuentes citadas y la clasificación de los documentos usados.
          </p>
        </Card>
      </div>
    </div>
  )
}
