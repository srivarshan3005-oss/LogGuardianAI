import apiClient, { tokenStore } from '../api/apiClient'

const ROLE_KEY = 'logguardian_role'

/**
 * Backend expects OAuth2PasswordRequestForm — form-urlencoded body,
 * not JSON — so this builds it manually rather than passing an object.
 */
export async function login(username, password, remember = true) {
  const body = new URLSearchParams()
  body.set('username', username)
  body.set('password', password)

  const { data } = await apiClient.post('/auth/login', body, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  })
  tokenStore.set(data.access_token, remember)
  tokenStore.setRefresh(data.refresh_token)
  localStorage.setItem(ROLE_KEY, data.role || 'user')
  return data
}

/**
 * Creates a real account and logs the user straight in — the backend
 * returns the same token shape as /login.
 */
export async function register(username, email, password, remember = true) {
  const { data } = await apiClient.post('/auth/register', { username, email, password })
  tokenStore.set(data.access_token, remember)
  tokenStore.setRefresh(data.refresh_token)
  localStorage.setItem(ROLE_KEY, data.role || 'user')
  return data
}

export function logout() {
  tokenStore.clear()
  localStorage.removeItem(ROLE_KEY)
}

export function isAuthenticated() {
  return Boolean(tokenStore.get())
}

export function getRole() {
  return localStorage.getItem(ROLE_KEY) || 'user'
}

/** Keeps the cached role (used only as AdminRoute's synchronous initial
 * guess before the real profile loads — never the actual security
 * boundary) in sync with the real backend role whenever it's fetched. */
export function setCachedRole(role) {
  localStorage.setItem(ROLE_KEY, role || 'user')
}

/** Fetches the logged-in user's real profile row from the database. */
export async function getProfile() {
  const { data } = await apiClient.get('/auth/me')
  return data
}

/** Updates display name and/or email — persisted to the database. */
export async function updateProfile({ displayName, email }) {
  const { data } = await apiClient.patch('/auth/me', {
    display_name: displayName,
    email,
  })
  return data
}

/** Uploads an avatar image (already converted to a base64 data URL). */
export async function uploadAvatar(avatarDataUrl) {
  const { data } = await apiClient.post('/auth/avatar', { avatar_data: avatarDataUrl })
  return data
}

/** Requires the current password server-side — a real check, not a client toggle. */
export async function changePassword(currentPassword, newPassword) {
  const { data } = await apiClient.post('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  })
  return data
}

/** Kicks off a real (DB-backed) reset-token flow. Email sending is mocked — see backend. */
export async function forgotPassword(email) {
  const { data } = await apiClient.post('/auth/forgot-password', { email })
  return data
}

export async function resetPassword(token, newPassword) {
  const { data } = await apiClient.post('/auth/reset-password', { token, new_password: newPassword })
  return data
}

export default {
  login, register, logout, isAuthenticated, getRole, setCachedRole,
  getProfile, updateProfile, uploadAvatar, changePassword, forgotPassword, resetPassword,
}
