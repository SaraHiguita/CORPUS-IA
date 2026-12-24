import { lazy, Suspense } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { PulseMark } from './components/ui'
import { useAuth } from './context/auth'
import AppLayout from './layouts/AppLayout'
import Login from './pages/Login'
import Register from './pages/Register'

// Each area loads on first visit (smaller first load; the login screen ships alone).
const Account = lazy(() => import('./pages/Account'))
const Admin = lazy(() => import('./pages/Admin'))
const Agents = lazy(() => import('./pages/Agents'))
const Analytics = lazy(() => import('./pages/Analytics'))
const Assistant = lazy(() => import('./pages/Assistant'))
const ConnectorCallback = lazy(() => import('./pages/ConnectorCallback'))
const Documents = lazy(() => import('./pages/Documents'))
const ForcePasswordChange = lazy(() => import('./pages/ForcePasswordChange'))
const Meetings = lazy(() => import('./pages/Meetings'))
const Reports = lazy(() => import('./pages/Reports'))
const Today = lazy(() => import('./pages/Today'))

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
  return can('org:manage') || can('users:read') || can('audit:read') || can('security:read') || can('ai:configure') || can('agents:manage') || can('meetings:manage') || can('integrations:manage') || can('privacy:manage')
    ? <Outlet /> : <Navigate to="/" replace />
}

function PasswordGate() {
  const { me, loading } = useAuth()
  if (loading) return <Splash />
  if (!me) return <Navigate to="/login" replace />
  if (!me.must_change_password) return <Navigate to="/" replace />
  return <Suspense fallback={<Splash />}><ForcePasswordChange /></Suspense>
}

export default function App() {
  const { loading } = useAuth()
  return (
    <Routes>
      <Route path="/login" element={loading ? <Splash /> : <Login />} />
      <Route path="/registro" element={loading ? <Splash /> : <Register />} />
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
          <Route path="informes" element={<Reports />} />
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
