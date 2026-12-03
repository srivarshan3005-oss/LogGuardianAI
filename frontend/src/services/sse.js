// Incremental Server-Sent-Events parser. Feed it decoded text chunks as they
// arrive (chunk boundaries can fall anywhere, even mid-line); it calls
// onEvent({ event, data }) once per complete message. `data` is JSON-parsed when
// possible, otherwise left as the raw string.
export function createSSEParser(onEvent) {
  let buffer = ''
  let event = null
  let dataLines = []

  function dispatch() {
    if (dataLines.length === 0) {
      event = null
      return
    }
    const raw = dataLines.join('\n')
    let data = raw
    try {
      data = JSON.parse(raw)
    } catch {
      // keep raw string
    }
    onEvent({ event: event || 'message', data })
    event = null
    dataLines = []
  }

  function processLine(line) {
    if (line === '') return dispatch()
    if (line.startsWith(':')) return // comment / keep-alive
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).replace(/^ /, ''))
    }
  }

  return {
    feed(text) {
      buffer += text
      let idx
      while ((idx = buffer.search(/\r\n|\n|\r/)) !== -1) {
        const line = buffer.slice(0, idx)
        const sepLen = buffer.startsWith('\r\n', idx) ? 2 : 1
        // A lone trailing "\r" may be the first half of "\r\n" — wait for more input.
        if (buffer[idx] === '\r' && idx + 1 === buffer.length) break
        buffer = buffer.slice(idx + sepLen)
        processLine(line)
      }
    },
    flush() {
      if (buffer.length) processLine(buffer.replace(/\r$/, ''))
      buffer = ''
      dispatch()
    },
  }
}
