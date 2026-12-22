import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { Button, cx } from '../components/ui'
import { useToast } from '../context/toast'
import { errorMessage, useApi } from '../hooks/useApi'
import { download } from '../services/api'
import type { Analysis, Dataset, Indicator } from '../types/api'
import { DatasetsTab } from './analytics/DatasetsTab'
import { ExploreTab } from './analytics/ExploreTab'
import { IndicatorsTab } from './analytics/IndicatorsTab'

const TABS = [
  { key: 'indicadores', label: 'Indicadores' },
  { key: 'explorar', label: 'Explorar' },
  { key: 'datos', label: 'Datos' },
] as const
type TabKey = (typeof TABS)[number]['key']

export default function Analytics() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const tab: TabKey = (TABS.find((t) => t.key === params.get('tab'))?.key) ?? 'indicadores'
  const datasets = useApi<Dataset[]>('/api/analytics/datasets')
  const analyses = useApi<Analysis[]>('/api/analytics/analyses')
  const indicators = useApi<Indicator[]>('/api/analytics/indicators')
  const [datasetId, setDatasetId] = useState(params.get('ds') ?? '')
  const [openAnalysis, setOpenAnalysis] = useState<Analysis | null>(null)
  const [reporting, setReporting] = useState(false)

  const go = (key: TabKey, extra: Record<string, string> = {}) => setParams({ tab: key, ...extra }, { replace: true })
  const reloadAll = () => { datasets.reload(); analyses.reload(); indicators.reload() }

  async function executive() {
    setReporting(true)
    try {
      await download('/api/analytics/reports/executive', 'informe-ejecutivo.pdf')
    } catch (e) {
      toast('error', errorMessage(e))
    } finally {
      setReporting(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[32px] font-semibold tracking-tight">Análisis</h1>
          <p className="text-[15px] text-tx-3">Indicadores, consultas e informes calculados con los datos de su organización, con los permisos de cada conjunto.</p>
        </div>
        <Button variant="secondary" loading={reporting} disabled={!indicators.data?.length} onClick={executive}
          title={indicators.data?.length ? undefined : 'Cree al menos un indicador'}>
          Informe ejecutivo (PDF)
        </Button>
      </header>

      <nav aria-label="Secciones de análisis" className="flex gap-1 border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => go(t.key)} aria-current={tab === t.key ? 'page' : undefined}
            className={cx('-mb-px border-b-2 px-4 py-2.5 text-sm font-medium transition',
              tab === t.key ? 'border-coral text-ink' : 'border-transparent text-tx-3 hover:text-ink')}>
            {t.label}
          </button>
        ))}
      </nav>

      {tab === 'indicadores' && <IndicatorsTab indicators={indicators} datasets={datasets.data ?? []} />}
      {tab === 'explorar' && (
        <ExploreTab datasets={datasets.data ?? []} datasetId={datasetId} setDatasetId={setDatasetId} analyses={analyses}
          openAnalysis={openAnalysis} onOpen={(a) => { setDatasetId(a.dataset_id); setOpenAnalysis(a) }} clearOpen={() => setOpenAnalysis(null)} />
      )}
      {tab === 'datos' && (
        <DatasetsTab datasets={datasets} onChanged={reloadAll}
          onExplore={(id) => { setOpenAnalysis(null); setDatasetId(id); go('explorar') }} />
      )}
    </div>
  )
}
