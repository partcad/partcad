import type {
  ClassNames,
  ObjectOptions,
  ObjectStore,
  Repository,
  RepositoryOptions,
  Store
} from '@partcad/core'
import { createObject, createRepository } from '@partcad/core'
import type { InjectionKey, MaybeRefOrGetter, ShallowRef } from 'vue'
import {
  computed,
  inject,
  onMounted,
  onScopeDispose,
  shallowRef,
  toRaw,
  toValue,
  watch
} from 'vue'

/**
 * The state of a store of '@partcad/core', as a ref.
 *
 * It is followed from when the component is mounted, so that nothing is fetched
 * on a server.
 */
export function useStore<S>(
  store: MaybeRefOrGetter<Store<S>>
): Readonly<ShallowRef<S>> {
  const state = shallowRef(toValue(store).get())
  let end = () => {}
  onMounted(() => {
    watch(
      () => toValue(store),
      (store) => {
        end()
        const update = () => {
          state.value = store.get()
        }
        end = store.subscribe(update)
        update()
      },
      { immediate: true, flush: 'sync' }
    )
  })
  onScopeDispose(() => end())
  return state
}

/**
 * A repository, as a ref. It is made anew when the content or the addresses
 * change; a `navigation` that is an object, which is a router's, is followed
 * instead.
 */
export function useRepository(
  options: MaybeRefOrGetter<RepositoryOptions>
): Readonly<ShallowRef<Repository>> {
  const make = () => {
    const now = toValue(options)
    // A content is read and never changed, and may be of any size.
    return createRepository({ ...now, content: toRaw(now.content) })
  }
  const repository = shallowRef(make())
  watch(
    () => {
      const { content, src, assetsUrl, basePath, navigation } = toValue(options)
      const kind = typeof navigation === 'object' ? 'router' : navigation
      return [toRaw(content), src, assetsUrl, basePath, kind]
    },
    () => {
      repository.value = make()
    },
    { flush: 'sync' }
  )
  watch(
    () => toValue(options).navigation,
    (navigation) => {
      if (typeof navigation === 'object') repository.value.follow(navigation)
    }
  )
  return repository
}

/** One object: its details, and the model of its 3D view. */
export function useObject(
  options: MaybeRefOrGetter<ObjectOptions>
): Readonly<ShallowRef<ObjectStore>> {
  const data = computed(() => toValue(options).object.data)
  const assetsUrl = computed(() => toValue(options).assetsUrl)
  return computed(() =>
    createObject({ object: { data: data.value }, assetsUrl: assetsUrl.value })
  )
}

type Given<T> = InjectionKey<Readonly<ShallowRef<T>>>

export const REPOSITORY: Given<Repository> = Symbol('partcad-repository')
export const OBJECT: Given<ObjectStore> = Symbol('partcad-object')
export const CLASS_NAMES: InjectionKey<() => ClassNames | undefined> = Symbol(
  'partcad-class-names'
)

/** The repository of the `<Repository>` or `<RepositoryProvider>` around. */
export function useRepositoryContext(): Readonly<ShallowRef<Repository>> {
  const repository = inject(REPOSITORY)
  if (!repository) {
    throw new Error('PartCAD: this has to be inside a <Repository>')
  }
  return repository
}

/** The object of the `<Model>` or `<ModelProvider>` around. */
export function useObjectContext(): Readonly<ShallowRef<ObjectStore>> {
  const object = inject(OBJECT)
  if (!object) throw new Error('PartCAD: this has to be inside a <Model>')
  return object
}
