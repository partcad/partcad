import type {
  ClassNames,
  ObjectOptions,
  ObjectStore,
  Repository,
  RepositoryOptions
} from '@partcad/core'
import type { Snippet } from 'svelte'

export interface FrameProps {
  /** Light or dark colours; those of the page's `color-scheme` without it. */
  theme?: 'light' | 'dark'
  class?: string
  /** Classes of your own, by part: `{ card: 'shadow' }` is added to every `pc-card`. */
  classNames?: ClassNames
  style?: string
  /** What to show instead of the usual layout: the other components here, or your own. */
  children?: Snippet
}

export type RepositoryProps = RepositoryOptions & FrameProps

export interface RepositoryProviderProps {
  /** The `current` of what `useRepository()` answered. */
  repository: Repository
  classNames?: ClassNames
  children?: Snippet
}

export type ModelProps = ObjectOptions & FrameProps

export interface ModelProviderProps {
  /** The `current` of what `useObject()` answered. */
  object: ObjectStore
  classNames?: ClassNames
  children?: Snippet
}
