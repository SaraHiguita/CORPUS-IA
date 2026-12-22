import { Select } from './ui'
import type { Classification, Department, Visibility } from '../types/api'
import { CLASSIFICATION_LABEL, VISIBILITY_LABEL } from '../utils/format'

export const CLASS_TONE: Record<Classification, 'neutral' | 'good' | 'warn' | 'bad'> = {
  publico: 'good', interno: 'neutral', confidencial: 'warn', restringido: 'bad',
}

/** Classification + visibility (+ department) fields shared by documents and datasets. */
export function PlacementFields({ idPrefix, help, classification, setClassification, visibility, setVisibility, dept, setDept, depts }: {
  idPrefix: string; help: Record<Classification, string>
  classification: Classification; setClassification: (c: Classification) => void
  visibility: Visibility; setVisibility: (v: Visibility) => void
  dept: string; setDept: (d: string) => void; depts: Department[]
}) {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <Select id={`${idPrefix}-class`} label="Clasificación" value={classification} onChange={(v) => setClassification(v as Classification)}
          options={(Object.keys(CLASSIFICATION_LABEL) as Classification[]).map((k) => ({ value: k, label: CLASSIFICATION_LABEL[k] }))} />
        <Select id={`${idPrefix}-vis`} label="Quién puede verlo" value={visibility} onChange={(v) => setVisibility(v as Visibility)}
          options={(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((k) => ({ value: k, label: VISIBILITY_LABEL[k] }))} />
      </div>
      <p className="-mt-1 text-[13px] text-tx-3">{help[classification]}</p>
      {visibility === 'department' && (
        <Select id={`${idPrefix}-dept`} label="Departamento" value={dept} onChange={setDept}
          options={[{ value: '', label: 'Seleccione…' }, ...depts.map((d) => ({ value: d.id, label: d.name }))]} />
      )}
    </>
  )
}
