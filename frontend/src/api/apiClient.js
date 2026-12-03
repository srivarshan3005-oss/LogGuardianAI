import axios from 'axios'

export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api'
const TOKEN_KEY = 'logguardian_token'
const REFRESH_KEY = 'logguardian_refresh_token'
const REMEMBER_KEY = 'logguardian_remember'

// "Remember me" decides which Web Storage backs the tokens: localStorage
// survives closing the browser, sessionStorage is cleared with the tab.
// The choice itself lives in localStorage (it's not sensitive) so silent
// token refreshes later know which storage to keep writing to.
function activeStorage() {
  return localStorage.getItem(REMEMBER_KEY) === 'false' ? sessionStorage : localStorage
}

export const tokenStore = {
  get: () => activeStorage().getItem(TOKEN_KEY),
  set: (token, remember) => {
    if (remember !== undefined) localStorage.setItem(REMEMBER_KEY, String(remember))
    activeStorage().setItem(TOKEN_KEY, token)
  },
  getRefresh: () => activeStorage().getItem(REFRESH_KEY),
  setRefresh: (token) => activeStorage().setItem(REFRESH_KEY, token),
  clear: () => {
    localStorage.removeItem(TOKEN_KEY)
    sessionStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(REFRESH_KEY)
    sessionStorage.removeItem(REFRESH_KEY)
    localStorage.removeItem(REMEMBER_KEY)
  },
}

const apiClient = axios.create({
  baseURL: API_URL,
  timeout: 20000,
})

// Attach the JWT to every outgoing request, if we have one.
apiClient.interceptors.request.use((config) => {
  const token = tokenStore.get()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Listeners the AuthContext can subscribe to, so a hard logout (refresh
// token also invalid/expired) can trigger a redirect without a circular
// import between the axios client and the auth context.
const unauthorizedListeners = new Set()
export function notifyUnauthorized() {
  tokenStore.clear()
  unauthorizedListeners.forEach((fn) => fn())
}
export function onUnauthorized(listener) {
  unauthorizedListeners.add(listener)
  return () => unauthorizedListeners.delete(listener)
}

const RETRYABLE_METHODS = new Set(['get'])
const MAX_RETRIES = 2

// Coalesce concurrent refresh attempts into a single in-flight request.
let refreshPromise = null

export async function tryRefreshToken() {
  const refreshToken = tokenStore.getRefresh()
  if (!refreshToken) return false

  if (!refreshPromise) {
    refreshPromise = axios
      .post(`${API_URL}/auth/refresh`, { refresh_token: refreshToken })
      .then((res) => {
        tokenStore.set(res.data.access_token)
        tokenStore.setRefresh(res.data.refresh_token)
        return true
      })
      .catch(() => false)
      .finally(() => {
        refreshPromise = null
      })
  }
  return refreshPromise
}

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { config, response } = error

    // Expired/invalid access token: try one silent refresh-token exchange
    // before giving up and forcing a real logout.
    if (response?.status === 401 && config && !config.__isRetryAfterRefresh) {
      const refreshed = await tryRefreshToken()
      if (refreshed) {
        config.__isRetryAfterRefresh = true
        return apiClient(config)
      }
      tokenStore.clear()
      unauthorizedListeners.forEach((fn) => fn())
      return Promise.reject(normalizeError(error))
    }

    // Retry idempotent GET requests on network errors / 5xx, with backoff.
    const isNetworkOrServerError = !response || response.status >= 500
    if (config && RETRYABLE_METHODS.has(config.method) && isNetworkOrServerError) {
      config.__retryCount = config.__retryCount || 0
      if (config.__retryCount < MAX_RETRIES) {
        config.__retryCount += 1
        const delay = 400 * config.__retryCount
        await new Promise((resolve) => setTimeout(resolve, delay))
        return apiClient(config)
      }
    }

    return Promise.reject(normalizeError(error))
  }
)

function normalizeError(error) {
  const message =
    error.response?.data?.detail ||
    error.response?.data?.message ||
    error.message ||
    'Something went wrong talking to the server.'
  return { message, status: error.response?.status ?? null, raw: error }
}

export default apiClient
