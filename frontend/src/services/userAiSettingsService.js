import apiClient from '../api/apiClient'

// Personal "Bring Your Own AI API Key" settings — see backend
// app/routers/user_ai_settings.py. Distinct from the org-level AI
// governance settings; this is per-user and optional. The backend never
// returns the real key, only { configured, provider, masked_key }.

export async function getAiSettings() {
  const { data } = await apiClient.get('/settings/ai')
  return data
}

export async function saveAiSettings(provider, apiKey) {
  const { data } = await apiClient.put('/settings/ai', { provider, api_key: apiKey })
  return data
}

export async function deleteAiSettings() {
  await apiClient.delete('/settings/ai')
}
