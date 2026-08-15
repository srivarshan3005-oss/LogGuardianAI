import { render, screen } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { describe, it, expect, vi } from 'vitest'
import AdminRoute from '../AdminRoute'

const mockUseAuth = vi.fn()
vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}))

function renderAdminRoute() {
  return render(
    <MemoryRouter initialEntries={['/audit-log']}>
      <Routes>
        <Route
          path="/audit-log"
          element={
            <AdminRoute>
              <div>Admin Only Content</div>
            </AdminRoute>
          }
        />
        <Route path="/dashboard" element={<div>Dashboard</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('AdminRoute', () => {
  it('does not render admin content while the real profile is still loading, even if the cached role is stale-admin', () => {
    // Regression test: before the fix, AdminRoute rendered off the
    // synchronous cached `role` alone, so a demoted admin's stale
    // localStorage-cached role could flash admin-only UI before
    // AuthContext's real GET /api/auth/me fetch corrected it.
    mockUseAuth.mockReturnValue({ role: 'admin', profileLoading: true })
    renderAdminRoute()
    expect(screen.queryByText('Admin Only Content')).not.toBeInTheDocument()
    expect(screen.queryByText('Dashboard')).not.toBeInTheDocument()
  })

  it('renders admin content once loading finishes and the real role is admin', () => {
    mockUseAuth.mockReturnValue({ role: 'admin', profileLoading: false })
    renderAdminRoute()
    expect(screen.getByText('Admin Only Content')).toBeInTheDocument()
  })

  it('redirects to /dashboard once loading finishes and the real role is not admin', () => {
    mockUseAuth.mockReturnValue({ role: 'user', profileLoading: false })
    renderAdminRoute()
    expect(screen.queryByText('Admin Only Content')).not.toBeInTheDocument()
    expect(screen.getByText('Dashboard')).toBeInTheDocument()
  })
})
