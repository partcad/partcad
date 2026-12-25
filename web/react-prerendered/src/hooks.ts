'use client'

import type {
  ObjectOptions,
  ObjectStore,
  Repository,
  RepositoryOptions,
  Store
} from '@partcad/core'
import { createObject, createRepository } from '@partcad/core'
import {
  createContext,
  useContext,
  useLayoutEffect,
  useMemo,
  useSyncExternalStore
} from 'react'

/** The state of a store of '@partcad/core', and a new render whenever it changes. */
export function useStore<S>(store: Store<S>): S {
  return useSyncExternalStore(store.subscribe, store.get, store.get)
}

/**
 * A repository, for as long as the component is there. It is made anew when the
 * content or the addresses change; a `navigation` that is an object, which is a
 * router's, is followed instead.
 */
export function useRepository(options: RepositoryOptions): Repository {
  const { content, src, assetsUrl, basePath, navigation } = options
  const kind = typeof navigation === 'object' ? 'router' : navigation
  const repository = useMemo(
    () => createRepository(options),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- where it begins is not followed
    [content, src, assetsUrl, basePath, kind]
  )
  // Before the browser paints, so that no page of the old address is seen.
  useLayoutEffect(() => {
    if (typeof navigation === 'object') repository.follow(navigation)
  }, [repository, navigation])
  return repository
}

/** One object: its details, and the model of its 3D view. */
export function useObject({ object, assetsUrl }: ObjectOptions): ObjectStore {
  const { data } = object
  return useMemo(
    () => createObject({ object: { data }, assetsUrl }),
    [data, assetsUrl]
  )
}

export const RepositoryContext = createContext<Repository | null>(null)
export const ObjectContext = createContext<ObjectStore | null>(null)

/** The repository of the `<Repository>` or `<RepositoryProvider>` around. */
export function useRepositoryContext(): Repository {
  const repository = useContext(RepositoryContext)
  if (!repository) {
    throw new Error('PartCAD: this has to be inside a <Repository>')
  }
  return repository
}

/** The object of the `<Model>` or `<ModelProvider>` around. */
export function useObjectContext(): ObjectStore {
  const object = useContext(ObjectContext)
  if (!object) throw new Error('PartCAD: this has to be inside a <Model>')
  return object
}
