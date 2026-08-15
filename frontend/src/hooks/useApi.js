import { useState, useEffect, useCallback, useRef } from 'react'

/**
 * useApi(fetcher, deps) — runs an async fetcher, tracks loading/error/data,
 * and exposes a `refetch` you can call manually (e.g. after an upload).
 *
 * `fetcher` should be a stable callback (wrap in useCallback at the call
 * site if it closes over changing values) that returns a promise.
 */
export function useApi(fetcher, deps = []) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const mountedRef = useRef(true)

  const run = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await fetcher()
      if (mountedRef.current) setData(result)
    } catch (err) {
      if (mountedRef.current) setError(err.message || 'Request failed')
    } finally {
      if (mountedRef.current) setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    mountedRef.current = true
    run()
    return () => {
      mountedRef.current = false
    }
  }, [run])

  return { data, setData, loading, error, refetch: run }
}
