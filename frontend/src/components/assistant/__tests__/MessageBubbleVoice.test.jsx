import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import MessageBubble from '../MessageBubble'
import { speakableText } from '../../../services/voiceService'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))
const caps = vi.hoisted(() => ({ value: { localTts: true, localStt: true } }))
const synth = vi.hoisted(() => vi.fn())
vi.mock('../../../services/voiceService', async (orig) => ({
  ...(await orig()),
  getVoiceCapabilities: () => Promise.resolve(caps.value),
  synthesizeLocal: synth,
}))

const assistant = { id: 'A1', role: 'assistant', content: 'Hello **world**', status: 'complete' }

describe('MessageBubble local voice', () => {
  let played
  beforeEach(() => {
    synth.mockReset(); caps.value = { localTts: true, localStt: true }
    played = vi.fn().mockResolvedValue(undefined)
    globalThis.Audio = class { constructor(src) { this.src = src } play() { return played() } pause() {} }
    globalThis.URL.revokeObjectURL = vi.fn()
  })

  it('uses the local engine when available and a conversation is known', async () => {
    synth.mockResolvedValue('blob:abc')
    render(<MessageBubble message={assistant} conversationId="C1" />)
    const btn = await screen.findByRole('button', { name: 'Read response aloud (local voice)' })
    fireEvent.click(btn)
    await waitFor(() => expect(synth).toHaveBeenCalledWith('C1', 'Hello **world**', 1))
    await waitFor(() => expect(played).toHaveBeenCalled())
    expect(await screen.findByRole('button', { name: 'Pause reading' })).toBeInTheDocument()
  })

  it('shows the server reason when local synthesis fails, without crashing', async () => {
    synth.mockRejectedValue({ response: { data: { detail: 'Local text-to-speech is unavailable: no voice' } } })
    render(<MessageBubble message={assistant} conversationId="C1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Read response aloud (local voice)' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('no voice')
    expect(screen.getByRole('button', { name: 'Read response aloud (local voice)' })).toBeEnabled()
  })

  it('falls back to the browser voice when no local engine is installed', async () => {
    caps.value = { localTts: false, localStt: false }
    const speak = vi.fn()
    window.speechSynthesis = { speak, cancel: vi.fn(), pause: vi.fn(), resume: vi.fn() }
    window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t } }
    render(<MessageBubble message={assistant} conversationId="C1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Read response aloud' }))
    expect(speak).toHaveBeenCalledTimes(1)
    expect(synth).not.toHaveBeenCalled()
  })
})

describe('speakableText', () => {
  it('drops markdown syntax and code, keeps the words, and caps length', () => {
    expect(speakableText('# Title\n**bold** and `x` [link](http://e.com)\n```js\nrm -rf /\n```')).toBe('Title bold and x link code block omitted.')
    expect(speakableText('a'.repeat(5000)).length).toBe(4000)
    expect(speakableText(null)).toBe('')
  })
})
