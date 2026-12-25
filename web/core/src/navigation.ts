/**
 * Where a repository keeps the address it shows.
 *
 * An address is a path with its query: `<basePath>/part/std:bolt?tab=design/3d`.
 */
export interface Navigation {
  readonly location: string
  navigate(to: string, options: { replace: boolean }): void
  /** What a link to `to` says, for a visitor who opens it in a new tab. */
  href?(to: string): string
  /** Left out where the owner calls `Repository.follow()` instead. */
  subscribe?(listener: () => void): () => void
}

export type NavigationKind = 'hash' | 'history' | 'memory'

const listenTo = (event: string, listeners: Set<() => void>) => {
  const tell = () => listeners.forEach((listener) => listener())
  return (listener: () => void) => {
    if (listeners.size === 0) window.addEventListener(event, tell)
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
      if (listeners.size === 0) window.removeEventListener(event, tell)
    }
  }
}

/** After the `#`: for a static host, which has one file to serve. */
export function hashNavigation(): Navigation {
  const listeners = new Set<() => void>()
  const href = (to: string) => `#${to}`
  return {
    get location() {
      return window.location.hash.slice(1)
    },
    href,
    navigate(to, { replace }) {
      // Assigning it is what tells everybody else on the page as well.
      if (!replace) window.location.hash = to
      else window.history.replaceState(window.history.state, '', href(to))
      listeners.forEach((listener) => listener())
    },
    subscribe: listenTo('hashchange', listeners)
  }
}

/** The path itself: for a host that serves the page at every address below `basePath`. */
export function historyNavigation(): Navigation {
  const listeners = new Set<() => void>()
  return {
    get location() {
      return window.location.pathname + window.location.search
    },
    navigate(to, { replace }) {
      if (replace) window.history.replaceState(window.history.state, '', to)
      else window.history.pushState(null, '', to)
      listeners.forEach((listener) => listener())
    },
    subscribe: listenTo('popstate', listeners)
  }
}

/** Nowhere: the address bar is left alone, and there is nothing to share a link to. */
export function memoryNavigation(initial = ''): Navigation {
  const listeners = new Set<() => void>()
  let location = initial
  return {
    get location() {
      return location
    },
    href: () => '#',
    navigate(to) {
      location = to
      listeners.forEach((listener) => listener())
    },
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    }
  }
}
