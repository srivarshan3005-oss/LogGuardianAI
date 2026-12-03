import { useState, useEffect, useCallback, useRef } from 'react'

/** Loads data with loading/error state and a manual reload. Ignores results from superseded or unmounted requests. */
export function useAsyncResource(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const seq = useRef(0)
  const load = useCallback(() => {
    const mine = ++seq.current
    setState((s) => ({ ...s, loading: true, error: null }))
    return Promise.resolve()
      .then(loader)
      .then((data) => { if (mine === seq.current) setState({ data, error: null, loading: false }) })
      .catch((error) => { if (mine === seq.current) setState({ data: null, error, loading: false }) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(() => { load(); return () => { seq.current += 1 } }, [load])
  return { ...state, reload: load }
}

export function fmtTs(value) {
  if (value === null || value === undefined || value === '') return '—'
  const ms = typeof value === 'number' ? (value < 1e12 ? value * 1000 : value) : Date.parse(value)
  const d = new Date(ms)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString()
}
