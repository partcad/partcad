// A browser of packages: which page is shown, and the tree beside it.
import type { ContentIndex, Target } from './content.js'
import {
  findObject,
  FORMAT,
  indexContent,
  parseUrl,
  search
} from './content.js'
import type { Asset } from './fetch.js'
import { assetsAt, directoryOf, loading } from './fetch.js'
import type { Navigation, NavigationKind } from './navigation.js'
import {
  hashNavigation,
  historyNavigation,
  memoryNavigation
} from './navigation.js'
import type { ObjectStore } from './object.js'
import { createObject } from './object.js'
import type { Store } from './store.js'
import { createStore } from './store.js'
import type { Content, Found, FoundObject, Package } from './types.js'

export interface RepositoryOptions {
  /** The index `prerender.py` wrote. This, or `src`. */
  content?: Content
  /** The address of that index, to be fetched. */
  src?: string
  /**
   * What the addresses in the index are relative to. By default the directory
   * of `src`, and the root of the site for a `content`.
   */
  assetsUrl?: string
  /** The path everything here is below, such as `/repository`. */
  basePath?: string
  /**
   * Where the address is kept: `hash` (the default), `history`, `memory`, or a
   * router's own.
   */
  navigation?: NavigationKind | Navigation
  /** The address to begin with, for a page made on a server. */
  initialLocation?: string
}

export interface RepositoryState {
  /** `incompatible`: the content was made by another version of `prerender.py`. */
  status: 'loading' | 'ready' | 'failed' | 'incompatible'
  message?: string
  index?: ContentIndex
  location: string
  target: Target
  /** The package shown, where the address names one. */
  pkg?: Package
  /** The object shown, where the address names one, and its details. */
  object?: FoundObject
  details?: ObjectStore
  /** What is asked for with `?tab=`, whether there is one or not. */
  tab: string | null
  /** How many cards of a section are drawn, where it is not the first page. */
  limits: Record<string, number>
}

export interface ExplorerState {
  text: string
  /** What the text finds; undefined while there is none. */
  found?: Found[]
  /** Which packages the visitor opened or closed, by their address. */
  opened: Record<string, boolean>
  limits: Record<string, number>
}

/** The tree of packages, and the search over it. */
export interface Explorer extends Store<ExplorerState> {
  search(text: string): void
  open(path: string, open: boolean): void
  showMore(path: string, limit: number): void
}

export interface Repository extends Store<RepositoryState> {
  readonly base: string
  readonly assetsUrl: string
  readonly asset: Asset
  readonly explorer: Explorer
  /** What a link to an address here says. */
  href(to: string): string
  navigate(to: string, options?: { replace?: boolean }): void
  openTab(tab: string): void
  showMore(section: string, limit: number): void
  /** Take the address from a router of the page: call it whenever that changes. */
  follow(navigation: Navigation): void
}

/** The most a search answers. */
export const FOUND = 200

const SEARCH_DELAY = 80

const KINDS_OF_NAVIGATION: Record<
  NavigationKind,
  (initial?: string) => Navigation
> = {
  hash: hashNavigation,
  history: historyNavigation,
  memory: memoryNavigation
}

const LOADING = {
  status: 'loading' as const,
  location: '',
  target: { kind: 'package', path: '/' },
  tab: null
}

function createExplorer(indexNow: () => ContentIndex | undefined): Explorer {
  let timer: ReturnType<typeof setTimeout> | undefined
  const store = createStore<ExplorerState>(
    { text: '', opened: {}, limits: {} },
    () => () => clearTimeout(timer)
  )
  return {
    get: store.get,
    subscribe: store.subscribe,
    search(text) {
      store.set({ text })
      clearTimeout(timer)
      const asked = text.trim()
      if (!asked) return store.set({ found: undefined })
      // Every package is read for it, so not at every letter of a word.
      timer = setTimeout(() => {
        const index = indexNow()
        if (index) store.set({ found: search(index, asked, FOUND) })
      }, SEARCH_DELAY)
    },
    open: (path, open) =>
      store.set({ opened: { ...store.get().opened, [path]: open } }),
    showMore: (path, limit) =>
      store.set({ limits: { ...store.get().limits, [path]: limit } })
  }
}

export function createRepository(options: RepositoryOptions): Repository {
  const { content, src, navigation: asked = 'hash' } = options
  const base = (options.basePath ?? '').replace(/\/$/, '')
  const assetsUrl =
    options.assetsUrl ?? (src !== undefined ? directoryOf(src) : '/')
  const asset = assetsAt(assetsUrl)
  let navigation: Navigation =
    typeof asked === 'string'
      ? KINDS_OF_NAVIGATION[asked](options.initialLocation)
      : asked

  /** What an address shows. The object already shown keeps what was loaded of it. */
  const shown = (
    index: ContentIndex | undefined,
    location: string,
    before?: RepositoryState
  ) => {
    const [pathname = '', query] = location.split('?')
    const target = parseUrl(base, pathname)
    const tab = new URLSearchParams(query).get('tab')
    const at = { location, target, tab }
    if (!index) return at
    const same =
      before?.index === index &&
      before.target.kind === target.kind &&
      before.target.path === target.path &&
      before.target.name === target.name
    if (same) return at
    const pkg =
      target.kind === 'package' ? index.byPath.get(target.path) : undefined
    const object = findObject(index, target)
    const details = object && createObject({ object, assetsUrl })
    return { ...at, pkg, object, details, limits: {} }
  }

  const read = (content: Content): Partial<RepositoryState> => {
    if (content?.format !== FORMAT) {
      return {
        status: 'incompatible',
        message: `This content was made by another version of PartCAD Web. Make it again with the prerender.py of this one.`
      }
    }
    return { status: 'ready', index: indexContent(content) }
  }

  // The address bar is read once somebody looks, and not before: a page made on
  // a server has none, and has to be taken over as it was made. Until then no
  // page is shown, rather than one that nobody asked for.
  let located =
    options.initialLocation !== undefined ||
    typeof asked !== 'string' ||
    asked === 'memory'
  const location =
    options.initialLocation ?? (located ? navigation.location : '')
  const first = content ? read(content) : {}
  const store = createStore<RepositoryState>(
    {
      status: 'loading',
      limits: {},
      ...first,
      ...(located ? shown(first.index, location) : LOADING)
    },
    () => {
      const sync = () => show(navigation.location)
      if (!located) {
        located = true
        store.set({ ...first, ...shown(first.index, navigation.location) })
      }
      const ends = [navigation.subscribe?.(sync)]
      sync()
      if (src !== undefined && !store.get().index) {
        ends.push(
          loading<Content>(
            src,
            (content) => {
              const now = read(content)
              store.set({
                ...now,
                ...shown(now.index, store.get().location)
              })
            },
            (error) =>
              store.set({
                status: 'failed',
                message: `The packages cannot be loaded: ${error.message}`
              })
          )
        )
      }
      return () => ends.forEach((end) => end?.())
    }
  )
  const show = (location: string) => {
    const state = store.get()
    if (location === state.location) return
    store.set(shown(state.index, location, state))
  }

  const repository: Repository = {
    get: store.get,
    subscribe: store.subscribe,
    base,
    assetsUrl,
    asset,
    explorer: createExplorer(() => store.get().index),
    href: (to) => navigation.href?.(to) ?? to,
    navigate: (to, { replace = false } = {}) =>
      navigation.navigate(to, { replace }),
    openTab(tab) {
      const [pathname] = store.get().location.split('?')
      // The base itself is an address too: that of the root package.
      const to = pathname || `${base}/`
      repository.navigate(`${to}?tab=${tab}`, { replace: true })
    },
    showMore: (section, limit) =>
      store.set({ limits: { ...store.get().limits, [section]: limit } }),
    follow(next) {
      navigation = next
      show(next.location)
    }
  }
  return repository
}
