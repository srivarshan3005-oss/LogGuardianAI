import apiClient from '../api/apiClient'

// Local (offline) voice engines are optional. Capabilities are looked up once per page load; any failure means
// "not available" and the UI falls back to the browser's own speech features.
let capsPromise = null

export function getVoiceCapabilities() {
  if (!capsPromise) {
    capsPromise = apiClient.get('/multimodal/capabilities').then(({ data }) => ({
      localTts: !!data?.local_text_to_speech?.available,
      localStt: !!data?.local_speech_to_text?.available,
    })).catch(() => ({ localTts: false, localStt: false }))
  }
  return capsPromise
}

export function resetVoiceCapabilitiesForTests() { capsPromise = null }

// Markdown markers read badly aloud; keep the words.
export function speakableText(markdown, max = 4000) {
  return String(markdown || '')
    .replace(/```[\s\S]*?```/g, ' code block omitted. ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*_#>~|]+/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, max)
}

/** Synthesises with the local Piper engine and returns an object URL for an <audio> element. */
export async function synthesizeLocal(conversationId, text, speed = 1) {
  const form = new FormData()
  form.append('conversation_id', conversationId)
  form.append('text', speakableText(text))
  form.append('speed', String(speed))
  form.append('engine', 'local')
  const { data } = await apiClient.post('/multimodal/speech', form, { timeout: 120000 })
  const audio = await apiClient.get(data.url.replace(/^\/api/, ''), { responseType: 'blob' })
  return URL.createObjectURL(audio.data)
}
