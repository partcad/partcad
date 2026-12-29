'use client'

import type {
  ClassNames,
  Model as ModelStore,
  ObjectOptions,
  ObjectStore,
  Repository as RepositoryStore,
  RepositoryOptions,
  View
} from '@partcad/core'
import {
  breadcrumbsView,
  explorerView,
  modelTreeView,
  objectModelView,
  packageTreeView,
  pageView,
  parametersView,
  repositoryView,
  searchView,
  stageView,
  viewControlsView
} from '@partcad/core'
import type { CSSProperties, ReactNode } from 'react'
import { useContext } from 'react'

import {
  ObjectContext,
  RepositoryContext,
  useObject,
  useObjectContext,
  useRepository,
  useRepositoryContext,
  useStore
} from './hooks.js'
import { ClassNamesContext, render } from './render.js'

export interface FrameProps {
  /** Light or dark colours; those of the page's `color-scheme` without it. */
  theme?: 'light' | 'dark'
  className?: string
  /** Classes of your own, by part: `{ card: 'shadow' }` is added to every `pc-card`. */
  classNames?: ClassNames
  style?: CSSProperties
  /** What to show instead of the usual layout: the other components here, or your own. */
  children?: ReactNode
}

/** The outermost element, `pc-root`: what the stylesheet and its variables hold on to. */
export function Frame({
  theme,
  className,
  classNames,
  style,
  children
}: FrameProps) {
  const outer = useContext(ClassNamesContext)
  return (
    <ClassNamesContext value={classNames ?? outer}>
      <div
        className={['pc-root', className].filter(Boolean).join(' ')}
        data-theme={theme}
        style={style}
      >
        <div className='pc-frame'>{children}</div>
      </div>
    </ClassNamesContext>
  )
}

export interface RenderedProps {
  /** Any view of '@partcad/core', or `h()` of your own. */
  view: View
}

/** A view of '@partcad/core': what every component here is made of. */
export function Rendered({ view }: RenderedProps) {
  return render(view, useContext(ClassNamesContext))
}

export interface RepositoryProviderProps {
  /** What `useRepository()` answered. */
  repository: RepositoryStore
  classNames?: ClassNames
  children?: ReactNode
}

/** Gives a repository to the components inside, and puts no element around them. */
export function RepositoryProvider({
  repository,
  classNames,
  children
}: RepositoryProviderProps) {
  return (
    <RepositoryContext value={repository}>
      <ClassNamesContext value={classNames}>{children}</ClassNamesContext>
    </RepositoryContext>
  )
}

export type RepositoryProps = RepositoryOptions & FrameProps

/** A browser of the packages `prerender.py` exported. */
export function Repository({
  theme,
  className,
  classNames,
  style,
  children,
  ...options
}: RepositoryProps) {
  const repository = useRepository(options)
  return (
    <RepositoryContext value={repository}>
      <Frame {...{ theme, className, classNames, style }}>
        {children ?? <Everything />}
      </Frame>
    </RepositoryContext>
  )
}

export interface ModelProviderProps {
  /** What `useObject()` answered. */
  object: ObjectStore
  classNames?: ClassNames
  children?: ReactNode
}

/** Gives an object to the components of a 3D view inside, and puts no element around them. */
export function ModelProvider({
  object,
  classNames,
  children
}: ModelProviderProps) {
  return (
    <ObjectContext value={object}>
      <ClassNamesContext value={classNames}>{children}</ClassNamesContext>
    </ObjectContext>
  )
}

export type ModelProps = ObjectOptions & FrameProps

/** The 3D view of one object on its own. */
export function Model({ object, assetsUrl, children, ...frame }: ModelProps) {
  const store = useObject({ object, assetsUrl })
  return (
    <ObjectContext value={store}>
      <Frame {...frame}>{children ?? <WholeModel />}</Frame>
    </ObjectContext>
  )
}

const named = (name: string, component: () => ReactNode) =>
  Object.assign(component, { displayName: name })

/** A component showing a view of the repository around. */
const ofRepository = (
  name: string,
  view: (repository: RepositoryStore) => View
) =>
  named(name, function OfRepository() {
    const repository = useRepositoryContext()
    return render(view(repository), useContext(ClassNamesContext))
  })

/** A component showing a view of the model around, once it is there. */
const ofModel = (name: string, view: (model: ModelStore) => View) =>
  named(name, function OfModel() {
    const { model } = useStore(useObjectContext())
    const classNames = useContext(ClassNamesContext)
    return model ? render(view(model), classNames) : null
  })

const Everything = /* @__PURE__ */ ofRepository('Everything', repositoryView)

const WholeModel = /* @__PURE__ */ named('WholeModel', function WholeModel() {
  const object = useObjectContext()
  return render(objectModelView(object), useContext(ClassNamesContext))
})

/** The search box and the tree of packages. */
export const Explorer = /* @__PURE__ */ ofRepository('Explorer', explorerView)

/** The search box alone. What it finds is shown by `<PackageTree>`. */
export const Search = /* @__PURE__ */ ofRepository('Search', searchView)

/** The tree of packages, or what is searched for. */
export const PackageTree = /* @__PURE__ */ ofRepository(
  'PackageTree',
  packageTreeView
)

/** The packages above what is shown, each a link. */
export const Breadcrumbs = /* @__PURE__ */ ofRepository(
  'Breadcrumbs',
  breadcrumbsView
)

/** What the address names: a package, or an object with its tabs. */
export const Page = /* @__PURE__ */ ofRepository('Page', pageView)

/** The drawing itself. It fills the element it is in, which has to have a height. */
export const Stage = /* @__PURE__ */ ofModel('Stage', stageView)

/** What the model is made of, with a box for each. */
export const ModelTree = /* @__PURE__ */ ofModel('ModelTree', modelTreeView)

/** Where the camera looks from, the opacity, and the animation. */
export const ViewControls = /* @__PURE__ */ ofModel(
  'ViewControls',
  viewControlsView
)

/** The parameters of the object, where it has any. */
export const Parameters = /* @__PURE__ */ ofModel('Parameters', parametersView)
