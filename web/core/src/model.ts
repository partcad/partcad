// The state of one 3D view. What draws it, `stage.ts`, is loaded when it is.
import type { Asset } from './fetch.js'
import { loading } from './fetch.js'
import type { Stage, StageOptions } from './stage.js'
import type { Store } from './store.js'
import { createStore } from './store.js'
import type { ModelRow } from './tree.js'
import { rowsOf } from './tree.js'
import type { Details, Tree } from './types.js'

export type ViewName = 'Isometric' | 'X' | '-X' | 'Y' | '-Y' | 'Z' | '-Z'

/** How a 3D view begins. What a visitor changes of it afterwards is theirs. */
export interface ViewOptions {
  /** The side the camera looks from, or the direction it does, as X, Y and Z. */
  from?: ViewName | [number, number, number]
  /** From 0, which is nothing at all, to 1. */
  opacity?: number
  /** Turn the camera around it, unless the visitor's system asks for less motion. */
  animate?: boolean
  /** Draw where it connects to other things, and what those places are called. */
  ports?: boolean
  portNames?: boolean
  /** Show in a corner which way X, Y and Z are. */
  axes?: boolean
}

export interface ModelState {
  /**
   * `none`: there is no model, and `message` says why. `loading`: its tree is on
   * its way. `ready`: the tree is there. `failed`: it cannot be shown.
   */
  status: 'none' | 'loading' | 'ready' | 'failed'
  message?: string
  /** Another model was asked for, and this is still the one before it. */
  changing: boolean
  tree?: Tree
  rows?: ModelRow
  /** Whether each row is drawn, by its id, where the visitor said so. */
  ticked: Record<string, boolean>
  /** Which rows of the tree are open, by their id. */
  opened: Record<string, boolean>
  /** How many rows of a level are listed, where it is not the first page. */
  limits: Record<string, number>
  ports: boolean
  portNames: boolean
  opacity: number
  animate: boolean
  axes: boolean
  /** Where the camera looks from. A new object each time it is asked for. */
  aim: { view: NonNullable<ViewOptions['from']> }
  /** The shapes: how far they are, and how many could not be loaded. */
  drawing: {
    status: 'waiting' | 'loading' | 'ready' | 'failed'
    loaded: number
    total: number
    missing: number
    message?: string
  }
  /** What the visitor typed over the parameters, as text. */
  parameters: Record<string, string>
  /** Whether the visitor asked for the changed parameters to be applied. */
  asked: boolean
}

export interface Model extends Store<ModelState> {
  /** What it is of; what `show` was given last. */
  readonly details: Details
  readonly asset: Asset
  /**
   * Draw the model in `element`, an empty one the stage owns from here on, once
   * `status` is `ready`. Answers what takes it down. The same function every
   * time, so that it can be a `ref` or an attachment.
   */
  attach(element: HTMLElement): () => void
  /**
   * Draw another object in the place of this one. What the visitor set stays:
   * where the camera is, the opacity, and whether ports are drawn.
   */
  show(details: Details): void
  /** Draw a row of the tree, or not. */
  tick(id: string, shown: boolean): void
  /** Open or close a row of the tree. */
  open(id: string, open: boolean): void
  showMore(id: string, limit: number): void
  setPorts(shown: boolean): void
  setPortNames(shown: boolean): void
  setOpacity(opacity: number): void
  setAnimate(animate: boolean): void
  setAxes(shown: boolean): void
  look(view: NonNullable<ViewOptions['from']>): void
  setParameter(name: string, value: string): void
  /** Ask for the changed parameters, which takes the PartCAD IDE: see `asked`. */
  applyParameters(): void
  resetParameters(): void
  /** Whether any parameter differs from its default. */
  isChanged(): boolean
}

const textOf = (value: unknown) => (value === undefined ? '' : String(value))

/** The value of a parameter as text: what the visitor typed, else its default. */
export const parameterText = (model: Model, name: string): string =>
  model.get().parameters[name] ??
  textOf(model.details.parameters?.[name]?.default)

/** What there is to say of a model before its tree is fetched. */
const beginning = ({ errors }: Details, url: string | undefined) => {
  const why = errors?.geometry ?? errors?.object
  return {
    status: url ? ('loading' as const) : ('none' as const),
    message: url
      ? undefined
      : why
        ? `The model could not be rendered: ${why}`
        : 'This object was exported without its model.'
  }
}

/** The 3D view of the object `details` describes, `asset` making the addresses of its files. */
export function createModel(
  details: Details,
  asset: Asset,
  {
    from = 'Isometric',
    opacity = 1,
    animate = false,
    ports = false,
    portNames = false,
    axes = true
  }: ViewOptions = {}
): Model {
  const load = () => {
    const url = asset(details.model)
    if (!url) return () => {}
    return loading<Tree>(
      url,
      (tree) => {
        const rows = rowsOf(tree.root)
        // An interface is its ports: its own are drawn from the start.
        const own =
          details.kind === 'interface'
            ? rows.children.filter((row) => row.port)
            : []
        store.set({
          status: 'ready',
          message: undefined,
          tree,
          rows,
          // Where it is drawn, that ends when it is.
          changing: store.get().changing && attached > 0,
          ticked: Object.fromEntries(own.map((row) => [row.id, true]))
        })
      },
      (error) =>
        store.set({
          status: 'failed',
          message: `The model cannot be loaded: ${error.message}`,
          changing: false,
          tree: undefined,
          rows: undefined
        })
    )
  }

  let watched = false
  let attached = 0
  // A page that turns it by itself asks no visitor, who may have said so to the system.
  let still = !animate
  let stopLoading = () => {}
  const store = createStore<ModelState>(
    {
      ...beginning(details, asset(details.model)),
      changing: false,
      ticked: {},
      opened: {},
      limits: {},
      ports,
      portNames,
      opacity,
      animate,
      axes,
      aim: { view: from },
      drawing: { status: 'waiting', loaded: 0, total: 0, missing: 0 },
      parameters: {},
      asked: false
    },
    () => {
      watched = true
      const { tree, changing } = store.get()
      if (!tree || changing) stopLoading = load()
      return () => {
        watched = false
        stopLoading()
      }
    }
  )

  const show = (next: Details) => {
    if (next.model === details.model && next.object === details.object) return
    stopLoading()
    details = next
    const { status, message } = beginning(next, asset(next.model))
    const { tree } = store.get()
    const drawn = status === 'loading' && tree !== undefined
    store.set({
      // The one before it stays until this one is there, so that nothing flashes.
      ...(drawn ? {} : { status, message, tree: undefined, rows: undefined }),
      changing: drawn,
      ticked: {},
      opened: {},
      limits: {},
      parameters: {},
      asked: false
    })
    if (watched) stopLoading = load()
  }

  const attach = (element: HTMLElement) => {
    const { tree, rows } = store.get()
    if (!tree || !rows) return () => {}
    attached++
    if (!still) {
      still = true
      const calm = '(prefers-reduced-motion: reduce)'
      if (globalThis.matchMedia?.(calm).matches) store.set({ animate: false })
    }
    const abort = new AbortController()
    let stage: Stage | undefined
    let ended = () => {}
    let replacing: AbortController | undefined

    const optionsOf = (
      tree: Tree,
      rows: ModelRow,
      signal: AbortSignal,
      onProgress: StageOptions['onProgress']
    ): StageOptions => ({
      tree,
      rows,
      geometryUrl: asset(details.geometry) ?? '',
      signal,
      onProgress
    })
    const total = Object.values(tree.sizes).reduce((sum, each) => sum + each, 0)
    let loaded = 0
    store.set({ drawing: { status: 'loading', loaded, total, missing: 0 } })

    const failed = (error: Error, signal: AbortSignal) => {
      if (signal.aborted) return
      console.error('PartCAD: the model cannot be drawn', error)
      store.set({
        status: 'failed',
        message: 'This browser cannot draw the model in 3D.'
      })
    }

    /** Follow the model: what is drawn of it, and which it is. */
    const follow = (stage: Stage, drawn: Tree) => {
      const update = () => {
        const { tree, rows } = store.get()
        if (!tree || !rows) return
        if (tree === drawn) {
          if (!replacing) stage.update(store.get())
          return
        }
        drawn = tree
        replacing?.abort()
        const turn = (replacing = new AbortController())
        stage
          .replace(optionsOf(tree, rows, turn.signal, () => {}))
          .then(() => {
            if (turn.signal.aborted) return
            replacing = undefined
            stage.update(store.get())
            const { drawing } = store.get()
            store.set({
              changing: false,
              drawing: { ...drawing, missing: stage.missing }
            })
          })
          .catch((error: Error) => failed(error, turn.signal))
      }
      update()
      return store.subscribe(update)
    }

    const draw = async () => {
      // three.js is most of what this package weighs, and most pages draw
      // nothing in 3D.
      const { createStage } = await import('./stage.js')
      if (abort.signal.aborted) return
      stage = await createStage(
        element,
        optionsOf(tree, rows, abort.signal, (bytes) => {
          loaded += bytes
          if (abort.signal.aborted) return
          store.set({
            drawing: { status: 'loading', loaded, total, missing: 0 }
          })
        })
      )
      if (abort.signal.aborted) return stage.dispose()
      const { missing } = stage
      ended = follow(stage, tree)
      store.set({
        // Unless it was changed meanwhile, and that one is on its way.
        ...(store.get().tree === tree ? { changing: false } : {}),
        drawing: { status: 'ready', loaded, total, missing }
      })
    }
    draw().catch((error: Error) => failed(error, abort.signal))
    return () => {
      attached--
      abort.abort()
      replacing?.abort()
      ended()
      stage?.dispose()
    }
  }

  const isChanged = () =>
    Object.entries(store.get().parameters).some(
      ([name, value]) => value !== textOf(details.parameters?.[name]?.default)
    )

  return {
    get: store.get,
    subscribe: store.subscribe,
    get details() {
      return details
    },
    asset,
    attach,
    show,
    tick: (id, shown) =>
      store.set({ ticked: { ...store.get().ticked, [id]: shown } }),
    open: (id, open) =>
      store.set({ opened: { ...store.get().opened, [id]: open } }),
    showMore: (id, limit) =>
      store.set({ limits: { ...store.get().limits, [id]: limit } }),
    setPorts: (ports) => store.set({ ports }),
    setPortNames: (portNames) => store.set({ portNames }),
    setOpacity: (opacity) => store.set({ opacity }),
    setAnimate: (animate) => store.set({ animate }),
    setAxes: (axes) => store.set({ axes }),
    look: (view) => store.set({ aim: { view } }),
    setParameter(name, value) {
      store.set({ parameters: { ...store.get().parameters, [name]: value } })
      if (!isChanged()) store.set({ asked: false })
    },
    applyParameters: () => store.set({ asked: isChanged() }),
    resetParameters: () => store.set({ parameters: {}, asked: false }),
    isChanged
  }
}
