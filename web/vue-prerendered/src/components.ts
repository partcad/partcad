import type {
  ClassNames,
  Content,
  Model as ModelStore,
  Navigation,
  NavigationKind,
  ObjectStore,
  Repository as RepositoryStore,
  Row,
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
import type { PropType } from 'vue'
import { computed, defineComponent, h, inject, provide } from 'vue'

import { Drawn } from './render.js'
import {
  CLASS_NAMES,
  OBJECT,
  REPOSITORY,
  useObject,
  useObjectContext,
  useRepository,
  useRepositoryContext,
  useStore
} from './store.js'

const classNamesProp = {
  /** Classes of your own, by part: `{ card: 'shadow' }` is added to every `pc-card`. */
  classNames: Object as PropType<ClassNames>
}

const frameProps = {
  /** Light or dark colours; those of the page's `color-scheme` without it. */
  theme: String as PropType<'light' | 'dark'>,
  ...classNamesProp
}

/** The outermost element, `pc-root`: what the stylesheet and its variables hold on to. */
export const Frame = /* @__PURE__ */ defineComponent({
  name: 'PartcadFrame',
  props: frameProps,
  setup(props, { slots }) {
    const outer = inject(CLASS_NAMES, undefined)
    provide(CLASS_NAMES, () => props.classNames ?? outer?.())
    return () =>
      h('div', { class: 'pc-root', 'data-theme': props.theme }, [
        h('div', { class: 'pc-frame' }, slots.default?.())
      ])
  }
})

/** A browser of the packages `prerender.py` exported. Its slot replaces the usual layout. */
export const Repository = /* @__PURE__ */ defineComponent({
  name: 'PartcadRepository',
  props: {
    /** The index `prerender.py` wrote. This, or `src`. */
    content: Object as PropType<Content>,
    /** The address of that index, to be fetched. */
    src: String,
    /** What the addresses in the index are relative to. */
    assetsUrl: String,
    /** The path everything here is below, such as `/repository`. */
    basePath: String,
    /** Where the address is kept: `hash` (the default), `history`, `memory`, or a router's own. */
    navigation: [String, Object] as PropType<NavigationKind | Navigation>,
    /** The address to begin with, for a page made on a server. */
    initialLocation: String,
    ...frameProps
  },
  setup(props, { slots }) {
    provide(
      REPOSITORY,
      useRepository(() => props)
    )
    return () =>
      h(
        Frame,
        { theme: props.theme, classNames: props.classNames },
        { default: () => slots.default?.() ?? h(Everything) }
      )
  }
})

/** Gives a repository to the components inside, and puts no element around them. */
export const RepositoryProvider = /* @__PURE__ */ defineComponent({
  name: 'PartcadRepositoryProvider',
  props: {
    /** What `useRepository()` answered. */
    repository: { type: Object as PropType<RepositoryStore>, required: true },
    ...classNamesProp
  },
  setup(props, { slots }) {
    provide(
      REPOSITORY,
      computed(() => props.repository)
    )
    provide(CLASS_NAMES, () => props.classNames)
    return () => slots.default?.()
  }
})

/** The 3D view of one object on its own. Its slot replaces the usual layout. */
export const Model = /* @__PURE__ */ defineComponent({
  name: 'PartcadModel',
  props: {
    /** The object's row in the content, such as `content.children['/std'].parts.bolt`. */
    object: { type: Object as PropType<Pick<Row, 'data'>>, required: true },
    /** What the addresses in the content are relative to. */
    assetsUrl: String,
    ...frameProps
  },
  setup(props, { slots }) {
    provide(
      OBJECT,
      useObject(() => props)
    )
    return () =>
      h(
        Frame,
        { theme: props.theme, classNames: props.classNames },
        { default: () => slots.default?.() ?? h(WholeModel) }
      )
  }
})

/** Gives an object to the components of a 3D view inside, and puts no element around them. */
export const ModelProvider = /* @__PURE__ */ defineComponent({
  name: 'PartcadModelProvider',
  props: {
    /** What `useObject()` answered. */
    object: { type: Object as PropType<ObjectStore>, required: true },
    ...classNamesProp
  },
  setup(props, { slots }) {
    provide(
      OBJECT,
      computed(() => props.object)
    )
    provide(CLASS_NAMES, () => props.classNames)
    return () => slots.default?.()
  }
})

/** A component showing a view of the repository around. */
const ofRepository = (
  name: string,
  view: (repository: RepositoryStore) => View
) =>
  defineComponent({
    name: `Partcad${name}`,
    setup() {
      const repository = useRepositoryContext()
      const classNames = inject(CLASS_NAMES, undefined)
      return () =>
        h(Drawn, {
          view: view(repository.value),
          classNames: classNames?.()
        })
    }
  })

/** A component showing a view of the model around, once it is there. */
const ofModel = (name: string, view: (model: ModelStore) => View) =>
  defineComponent({
    name: `Partcad${name}`,
    setup() {
      const state = useStore(useObjectContext())
      const classNames = inject(CLASS_NAMES, undefined)
      return () => {
        const { model } = state.value
        return h(Drawn, {
          view: model && view(model),
          classNames: classNames?.()
        })
      }
    }
  })

const Everything = /* @__PURE__ */ ofRepository('Everything', repositoryView)

const WholeModel = /* @__PURE__ */ defineComponent({
  name: 'PartcadWholeModel',
  setup() {
    const object = useObjectContext()
    const classNames = inject(CLASS_NAMES, undefined)
    return () =>
      h(Drawn, {
        view: objectModelView(object.value),
        classNames: classNames?.()
      })
  }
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
