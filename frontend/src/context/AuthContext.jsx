import { useState, useEffect, useCallback } from 'react'
import * as authService from '../services/authService'
import { onUnauthorized } from '../api/apiClient'
import { AuthContext } from './auth-context'

export function AuthProvider({ children }) {
  const [isAuthenticated, setIsAuthenticated] = useState(() => authService.isAuthenticated())
  const [role, setRole] = useState(() => authService.getRole())
  const [user, setUser] = useState(null) // real row from GET /api/auth/me — not assumed/hardcoded
  const [profileLoading, setProfileLoading] = useState(() => authService.isAuthenticated())
  const [authError, setAuthError] = useState(null)
  const [loading, setLoading] = useState(false)

  const loadProfile = useCallback(async () => {
    if (!authService.isAuthenticated()) {
      setUser(null)
      setProfileLoading(false)
      return
    }
    try {
      const profile = await authService.getProfile()
      setUser(profile)
      setRole(profile.role)
      authService.setCachedRole(profile.role)
    } catch {
      // Access token invalid/expired and refresh also failed — onUnauthorized
      // below will already be resetting auth state in that case.
      setUser(null)
    } finally {
      setProfileLoading(false)
    }
  }, [])

  useEffect(() => {
    loadProfile()
  }, [loadProfile])

  useEffect(() => {
    // Any hard-401 anywhere in the app (refresh token also expired/invalid)
    // forces a real logout.
    const unsubscribe = onUnauthorized(() => {
      setIsAuthenticated(false)
      setUser(null)
      setRole(null)
    })
    return unsubscribe
  }, [])

  const login = useCallback(async (usernameInput, password, remember = true) => {
    setLoading(true)
    setAuthError(null)
    try {
      const data = await authService.login(usernameInput, password, remember)
      setIsAuthenticated(true)
      setRole(data.role || 'user')
      await loadProfile()
      return true
    } catch (err) {
      setAuthError(err.message || 'Login failed')
      return false
    } finally {
      setLoading(false)
    }
  }, [loadProfile])

  const register = useCallback(async (usernameInput, email, password, remember = true) => {
    setLoading(true)
    setAuthError(null)
    try {
      const data = await authService.register(usernameInput, email, password, remember)
      setIsAuthenticated(true)
      setRole(data.role || 'user')
      await loadProfile()
      return true
    } catch (err) {
      setAuthError(err.message || 'Registration failed')
      return false
    } finally {
      setLoading(false)
    }
  }, [loadProfile])

  const logout = useCallback(() => {
    authService.logout()
    setIsAuthenticated(false)
    setUser(null)
    setRole(null)
  }, [])

  return (
    <AuthContext.Provider
      value={{
        isAuthenticated,
        username: user?.username || null,
        user,
        profileLoading,
        role,
        authError,
        loading,
        login,
        register,
        logout,
        refreshProfile: loadProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
