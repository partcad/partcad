import type {
  ObjectOptions,
  ObjectStore,
  Repository,
  RepositoryOptions,
  Store
} from '@partcad/core'
import { createObject, createRepository } from '@partcad/core'
import { getContext, setContext, untrack } from 'svelte'
import type { Readable } from 'svelte/store'
import { createSubscriber } from 'svelte/reactivity'

/**
 * The state of a store of '@partcad/core', as `current`: reading it in a
 * template, a `$derived` or an `$effect` follows it.
 */
export function useStore<S>(store: () => Store<S>): { readonly current: S } {
  const follow = $derived.by(() => {
    const now = store()
    return createSubscriber((update) => now.subscribe(update))
  })
  return {
    get current() {
      follow()
      return store().get()
    }
  }
}

/** The same as a store of Svelte's, for `$state` and `get()`. */
export const toReadable = <S>(store: Store<S>): Readable<S> => ({
  subscribe(run) {
    const end = store.subscribe(() => run(store.get()))
    run(store.get())
    return end
  }
})

/**
 * A repository, as `current`. It is made anew when the content or the addresses
 * change; a `navigation` that is an object, which is a router's, is followed
 * instead.
 */
export function useRepository(options: () => RepositoryOptions): {
  readonly current: Repository
} {
  const content = $derived(options().content)
  const src = $derived(options().src)
  const assetsUrl = $derived(options().assetsUrl)
  const basePath = $derived(options().basePath)
  const navigation = $derived(options().navigation)
  const kind = $derived(typeof navigation === 'object' ? 'router' : navigation)
  const repository = $derived.by(() => {
    void kind
    const from = { content, src, assetsUrl, basePath }
    return untrack(() => createRepository({ ...options(), ...from }))
  })
  $effect.pre(() => {
    if (typeof navigation === 'object') repository.follow(navigation)
  })
  return {
    get current() {
      return repository
    }
  }
}

/** One object: its details, and the model of its 3D view. */
export function useObject(options: () => ObjectOptions): {
  readonly current: ObjectStore
} {
  const data = $derived(options().object.data)
  const assetsUrl = $derived(options().assetsUrl)
  const object = $derived(createObject({ object: { data }, assetsUrl }))
  return {
    get current() {
      return object
    }
  }
}

const REPOSITORY = Symbol('partcad-repository')
const OBJECT = Symbol('partcad-object')
const CLASS_NAMES = Symbol('partcad-class-names')

type Given<T> = { readonly current: T }
type ClassNames = import('@partcad/core').ClassNames | undefined

export const giveRepository = (repository: Given<Repository>) =>
  setContext(REPOSITORY, repository)

export const giveObject = (object: Given<ObjectStore>) =>
  setContext(OBJECT, object)

export const giveClassNames = (classNames: () => ClassNames) =>
  setContext(CLASS_NAMES, classNames)

export const classNamesAround = () =>
  getContext<(() => ClassNames) | undefined>(CLASS_NAMES)

/** The repository of the `<Repository>` or `<RepositoryProvider>` around. */
export function useRepositoryContext(): Given<Repository> {
  const repository = getContext<Given<Repository> | undefined>(REPOSITORY)
  if (!repository) {
    throw new Error('PartCAD: this has to be inside a <Repository>')
  }
  return repository
}

/** The object of the `<Model>` or `<ModelProvider>` around. */
export function useObjectContext(): Given<ObjectStore> {
  const object = getContext<Given<ObjectStore> | undefined>(OBJECT)
  if (!object) throw new Error('PartCAD: this has to be inside a <Model>')
  return object
}
