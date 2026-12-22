import { useNavigate } from 'react-router'
import PasswordForm from '../components/PasswordForm'
import { useAuth } from '../context/auth'
import { useToast } from '../context/toast'
import { AuthShell } from './Login'

/** Shown when the account has a temporary password: the API blocks everything else until it is changed. */
export default function ForcePasswordChange() {
  const { me, reload, logout } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  return (
    <AuthShell>
      <div className="flex flex-col gap-5">
        <div>
          <h2 className="font-display text-[28px] font-semibold tracking-tight">Cree su contraseña</h2>
          <p className="mt-1.5 text-[15px] text-tx-3">
            {me?.full_name ? `${me.full_name}, su` : 'Su'} cuenta tiene una contraseña temporal. Debe reemplazarla
            antes de continuar.
          </p>
        </div>
        <PasswordForm
          submitLabel="Guardar y continuar"
          onDone={async () => {
            toast('success', 'Contraseña actualizada.')
            await reload()
            navigate('/', { replace: true })
          }}
        />
        <button
          type="button"
          className="self-start text-[13px] text-tx-3 hover:text-ink"
          onClick={async () => {
            await logout().catch(() => undefined)
            navigate('/login', { replace: true })
          }}
        >
          Cerrar sesión
        </button>
      </div>
    </AuthShell>
  )
}
