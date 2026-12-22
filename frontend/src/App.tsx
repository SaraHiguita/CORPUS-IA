import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { PulseMark } from './components/ui'
import { useAuth } from './context/auth'
import AppLayout from './layouts/AppLayout'
import Account from './pages/Account'
import Admin from './pages/Admin'
import Agents from './pages/Agents'
import Assistant from './pages/Assistant'
import ConnectorCallback from './pages/ConnectorCallback'
import Analytics from './pages/Analytics'
import Documents from './pages/Documents'
import ForcePasswordChange from './pages/ForcePasswordChange'
import Login from './pages/Login'
import Meetings from './pages/Meetings'
import Today from './pages/Today'

function Splash() {
  return (
    <div className="grid min-h-dvh place-items-center" role="status" aria-label="Cargando">
      <PulseMark live size={32} />
    </div>
  )
}

/** Navigation guard for UX only; the API is the real access control. */
function RequireAuth() {
  const { me, loading } = useAuth()
  const location = useLocation()
  if (loading) return <Splash />
  if (!me) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  if (me.must_change_password) return <Navigate to="/crear-contrasena" replace />
  return <Outlet />
}

function RequireAdmin() {
  const { can } = useAuth()
  return can('users:read') || can('audit:read') || can('security:read') || can('ai:configure') || can('agents:manage') || can('meetings:manage') || can('integrations:manage') || can('privacy:manage')
    ? <Outlet /> : <Navigate to="/" replace />
}

function PasswordGate() {
  const { me, loading } = useAuth()
  if (loading) return <Splash />
  if (!me) return <Navigate to="/login" replace />
  if (!me.must_change_password) return <Navigate to="/" replace />
  return <ForcePasswordChange />
}

export default function App() {
  const { loading } = useAuth()
  return (
    <Routes>
      <Route path="/login" element={loading ? <Splash /> : <Login />} />
      <Route path="/crear-contrasena" element={<PasswordGate />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route index element={<Today />} />
          <Route path="asistente" element={<Assistant />} />
          <Route path="documentos" element={<Documents />} />
          <Route path="analisis" element={<Analytics />} />
          <Route path="agentes" element={<Agents />} />
          <Route path="reuniones" element={<Meetings />} />
          <Route path="integraciones/callback" element={<ConnectorCallback />} />
          <Route path="cuenta" element={<Account />} />
          <Route element={<RequireAdmin />}>
            <Route path="admin" element={<Admin />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
