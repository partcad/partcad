// One object: what `prerender.py` wrote of it, fetched, and its 3D view.
import type { TabGroup } from './content.js'
import { defaultTab, tabsOf } from './content.js'
import type { Asset } from './fetch.js'
import { assetsAt, loading } from './fetch.js'
import type { Model } from './model.js'
import { createModel } from './model.js'
import type { Store } from './store.js'
import { createStore } from './store.js'
import type { Details, Row } from './types.js'

export interface ObjectState {
  status: 'loading' | 'ready' | 'failed'
  message?: string
  details?: Details
  /** The tabs there is something to show in, and the one to open on. */
  groups: TabGroup[]
  defaultTab: string
  model?: Model
}

export interface ObjectStore extends Store<ObjectState> {
  readonly asset: Asset
}

export interface ObjectOptions {
  /** The object's row in the content, such as `content.children['/std'].parts['bolt']`. */
  object: Pick<Row, 'data'>
  /** What the addresses in the content are relative to. */
  assetsUrl?: string
}

export function createObject({
  object,
  assetsUrl = '/'
}: ObjectOptions): ObjectStore {
  const asset = assetsAt(assetsUrl)
  const store = createStore<ObjectState>(
    { status: 'loading', groups: [], defaultTab: '' },
    () => {
      if (store.get().details) return () => {}
      return loading<Details>(
        asset(object.data)!,
        (details) => {
          const groups = tabsOf(details)
          store.set({
            status: 'ready',
            message: undefined,
            details,
            groups,
            defaultTab: defaultTab(groups),
            model: createModel(details, asset)
          })
        },
        (error) =>
          store.set({
            status: 'failed',
            message: `This object cannot be loaded: ${error.message}`
          })
      )
    }
  )
  return { get: store.get, subscribe: store.subscribe, asset }
}
