import { describe, it, expect } from 'vitest'
import { createSSEParser } from '../sse'

function collect(chunks) {
  const out = []
  const p = createSSEParser((e) => out.push(e))
  chunks.forEach((c) => p.feed(c))
  p.flush()
  return out
}

describe('createSSEParser', () => {
  it('parses a named event with JSON data', () => {
    expect(collect(['event: delta\ndata: {"text":"hi"}\n\n'])).toEqual([{ event: 'delta', data: { text: 'hi' } }])
  })

  it('handles chunk boundaries anywhere, even mid-line and mid-JSON', () => {
    const whole = 'event: delta\ndata: {"text":"héllo"}\n\nevent: done\ndata: {"ok":true}\n\n'
    for (let cut = 1; cut < whole.length; cut += 3) {
      const out = collect([whole.slice(0, cut), whole.slice(cut)])
      expect(out).toEqual([
        { event: 'delta', data: { text: 'héllo' } },
        { event: 'done', data: { ok: true } },
      ])
    }
  })

  it('supports CRLF line endings, including a CR/LF split across chunks', () => {
    expect(collect(['event: a\r\ndata: 1\r', '\n\r\n'])).toEqual([{ event: 'a', data: 1 }])
  })

  it('ignores comment/keep-alive lines and blank dispatches', () => {
    expect(collect([': keep-alive\n\n\n\nevent: x\ndata: {"a":1}\n\n'])).toEqual([{ event: 'x', data: { a: 1 } }])
  })

  it('joins multi-line data and leaves non-JSON as a raw string', () => {
    expect(collect(['data: line1\ndata: line2\n\n'])).toEqual([{ event: 'message', data: 'line1\nline2' }])
  })

  it('flushes a final event that has no trailing blank line', () => {
    expect(collect(['event: done\ndata: {"z":1}'])).toEqual([{ event: 'done', data: { z: 1 } }])
  })

  it('does not emit anything for an incomplete message until it is finished', () => {
    const out = []
    const p = createSSEParser((e) => out.push(e))
    p.feed('event: delta\ndata: {"text":"a"}\n')
    expect(out).toEqual([])
    p.feed('\n')
    expect(out).toHaveLength(1)
  })
})
