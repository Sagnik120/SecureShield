import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText } from '@/services/api'

/** Runs an async loader when `deps` change. Keeps the last data while reloading. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const seq = useRef(0)
  const fnRef = useRef(fn)
  fnRef.current = fn

  const reload = useCallback(() => {
    const id = ++seq.current
    setLoading(true)
    setError('')
    return fnRef.current()
      .then((d) => {
        if (id === seq.current) setData(d)
        return d
      })
      .catch((e) => {
        if (id === seq.current) setError(errorText(e))
        return null
      })
      .finally(() => {
        if (id === seq.current) setLoading(false)
      })
  }, [])

  useEffect(() => {
    reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  return { data, error, loading, reload, setData }
}
