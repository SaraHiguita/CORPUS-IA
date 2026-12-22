import { useState } from 'react'
import { Button, Card, ErrorState, Field, FormError, LoadingRows, Select } from '../../components/ui'
import { useAuth } from '../../context/auth'
import { useToast } from '../../context/toast'
import { errorMessage, useApi } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { Classification, OrgSettings } from '../../types/api'
import { CLASSIFICATION_LABEL, formatDateTime } from '../../utils/format'

/** Organization settings (org:manage — the owner by default). */
export function OrganizationAdminTab() {
  const toast = useToast()
  const { reload } = useAuth()
  const org = useApi<OrgSettings>('/api/admin/organization')
  const [loaded, setLoaded] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [classification, setClassification] = useState<Classification>('interno')
  const [contact, setContact] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const data = org.data
  if (data && loaded !== data.id + data.name + data.default_classification + (data.privacy_contact ?? '')) {
    setLoaded(data.id + data.name + data.default_classification + (data.privacy_contact ?? ''))
    setName(data.name)
    setClassification(data.default_classification)
    setContact(data.privacy_contact ?? '')
  }

  if (org.loading) return <LoadingRows rows={4} />
  if (org.error || !data) return <ErrorState message={org.error ?? 'No disponible.'} onRetry={org.reload} />

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await api('/api/admin/organization', {
        method: 'PATCH',
        body: { name: name.trim(), default_classification: classification, privacy_contact: contact.trim() || null },
      })
      toast('success', 'Configuración guardada.')
      org.reload()
      await reload().catch(() => null)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
      <Card title="Organización">
        <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <FormError message={error} />
          <Field id="org-name" label="Nombre" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          <Select id="org-class" label="Clasificación por defecto de los documentos nuevos" value={classification}
            onChange={(v) => setClassification(v as Classification)}
            options={(Object.keys(CLASSIFICATION_LABEL) as Classification[]).map((k) => ({ value: k, label: CLASSIFICATION_LABEL[k] }))} />
          <Field id="org-contact" type="email" label="Contacto para privacidad (responsable del tratamiento)" maxLength={320}
            value={contact} onChange={(e) => setContact(e.target.value)}
            hint="Se muestra a cada persona junto a sus derechos sobre sus datos. Déjelo vacío si aún no está definido." />
          <div className="flex justify-end">
            <Button type="submit" loading={busy} disabled={name.trim().length < 2}>Guardar</Button>
          </div>
        </form>
      </Card>
      <Card title="Datos de la cuenta">
        <dl className="grid grid-cols-[140px_1fr] gap-y-2 text-sm">
          <dt className="text-tx-3">Identificador</dt><dd className="font-mono text-[13px]">{data.slug}</dd>
          <dt className="text-tx-3">Creada</dt><dd>{formatDateTime(data.created_at)}</dd>
        </dl>
        <p className="mt-4 text-[13px] text-tx-3">
          La clasificación por defecto solo propone un valor al subir documentos; quien sube puede cambiarlo. Cada cambio
          de esta configuración queda en la auditoría.
        </p>
      </Card>
    </div>
  )
}
