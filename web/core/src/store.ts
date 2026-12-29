/**
 * A state that is replaced, never changed, and says when it was.
 *
 * What fills it -- a request, the address bar -- runs only while somebody is
 * subscribed. So a store may be made anywhere, on a server or in a render that
 * is thrown away, and there is nothing to clean up but the subscription.
 */
export interface Store<S> {
  get(): S
  /** Be told of every new state. Answers what ends it. */
  subscribe(listener: () => void): () => void
}

export interface WritableStore<S> extends Store<S> {
  set(change: Partial<S>): void
}

/**
 * Make one. `start` runs as the first subscriber arrives, and what it answers
 * as the last one leaves -- a moment later, so that a framework that takes a
 * component down and puts it up again at once does not fetch everything twice.
 */
export function createStore<S extends object>(
  initial: S,
  start?: () => () => void
): WritableStore<S> {
  let state = initial
  let stop: (() => void) | undefined
  const listeners = new Set<() => void>()
  return {
    get: () => state,
    set(change) {
      const changed = (Object.keys(change) as (keyof S)[]).some(
        (key) => !Object.is(change[key], state[key])
      )
      if (!changed) return
      state = { ...state, ...change }
      for (const listener of [...listeners]) listener()
    },
    subscribe(listener) {
      // Wrapped, so that one function subscribed twice is two subscriptions.
      const own = () => listener()
      listeners.add(own)
      if (start && !stop) stop = start()
      return () => {
        if (!listeners.delete(own)) return
        queueMicrotask(() => {
          if (listeners.size > 0) return
          stop?.()
          stop = undefined
        })
      }
    }
  }
}
