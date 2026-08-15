// Central entry point for the API layer. Import `api` from here anywhere
// you need a raw axios call that doesn't already have a dedicated service.
import apiClient, { tokenStore, onUnauthorized } from './apiClient'

export const api = apiClient
export { tokenStore, onUnauthorized }
export default apiClient
