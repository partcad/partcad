/** The JSON at `url`. Throws what is worth showing to whoever asked. */
export async function fetchJson<T>(
  url: string,
  signal: AbortSignal
): Promise<T> {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json() as Promise<T>
}

/** Fetch into a store for as long as it runs: `start` of `createStore`. */
export function loading<T>(
  url: string,
  done: (data: T) => void,
  failed: (error: Error) => void
): () => void {
  const abort = new AbortController()
  fetchJson<T>(url, abort.signal).then(
    (data) => {
      if (!abort.signal.aborted) done(data)
    },
    (error: Error) => {
      if (!abort.signal.aborted) failed(error)
    }
  )
  return () => abort.abort()
}

/** Makes the address of a file `prerender.py` wrote, served below `assetsUrl`. */
export type Asset = (path: string | undefined) => string | undefined

export const assetsAt =
  (assetsUrl: string): Asset =>
  (path) =>
    path && `${assetsUrl.replace(/\/$/, '')}/${path}`

export const directoryOf = (url: string) =>
  url.replace(/[?#].*$/, '').replace(/[^/]*$/, '') || '.'
