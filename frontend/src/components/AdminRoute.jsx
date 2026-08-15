import { Navigate } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import LoadingState from './LoadingState'

// Wraps ProtectedRoute-guarded routes that additionally require the admin
// role (mirrors the backend's require_admin_obj dependency — see
// app/security.py). Assumes the caller is already authenticated.
//
// `role`'s initial value comes from a plain (unsigned, not re-validated)
// localStorage cache written at login time — see authService.getRole().
// If a user's role changes server-side after login (e.g. an admin is
// demoted) without a fresh login, that cached value stays stale until
// AuthContext's loadProfile() resolves and corrects it via the real
// GET /api/auth/me row. Rendering admin-only children immediately off the
// stale cached role — before that real fetch resolves — could flash
// admin-only UI structure to a since-demoted user for a moment (no actual
// data is exposed, since every real API call is still authorized
// server-side, but the UI itself shouldn't even flash). Waiting for
// profileLoading closes that gap.
export default function AdminRoute({ children }) {
  const { role, profileLoading } = useAuth()

  if (profileLoading) {
    return <LoadingState label="Checking permissions..." />
  }

  if (role !== 'admin') {
    return <Navigate to="/dashboard" replace />
  }
  return children
}
