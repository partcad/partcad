import type { ClassNames, Region, View } from '@partcad/core'
import { classOf, isElement, isRegion } from '@partcad/core'
import type { PropType, VNode, VNodeArrayChildren } from 'vue'
import { defineComponent, h, inject } from 'vue'

import { CLASS_NAMES, useStore } from './store.js'

const RegionView = defineComponent({
  name: 'PartcadRegion',
  props: { region: { type: Object as PropType<Region>, required: true } },
  setup(props) {
    const state = useStore(() => props.region.store)
    const classNames = inject(CLASS_NAMES, undefined)
    return () => {
      // Read for Vue to know that this is drawn again when it changes.
      void state.value
      return h(Drawn, { view: props.region.view(), classNames: classNames?.() })
    }
  }
})

/** A view of '@partcad/core', which may be one element, several, or none. */
export const Drawn = (props: { view: View; classNames?: ClassNames }) =>
  render(props.view, props.classNames)
Drawn.props = ['view', 'classNames']

type Child = VNode | string | number | null | VNodeArrayChildren

const handlerOf = (name: string) =>
  `on${name.charAt(0).toUpperCase()}${name.slice(1)}`

/** The same, as Vue's own nodes. */
export function render(view: View, classNames?: ClassNames): Child {
  if (Array.isArray(view)) return view.map((each) => render(each, classNames))
  if (isRegion(view)) return h(RegionView, { key: view.key, region: view })
  if (!isElement(view)) {
    return view === undefined || view === false ? null : view
  }
  const props: Record<string, unknown> = {
    ...view.attributes,
    ...view.control,
    key: view.key,
    class: classOf(view, classNames),
    style: view.style
  }
  for (const [name, handler] of Object.entries(view.on)) {
    props[handlerOf(name)] = handler
  }
  const { mount } = view
  if (mount) {
    props.onVnodeMounted = (node: VNode) => {
      const element = node.el as HTMLElement
      ends.set(element, mount(element))
    }
    props.onVnodeBeforeUnmount = (node: VNode) => {
      const element = node.el as HTMLElement
      ends.get(element)?.()
      ends.delete(element)
    }
  }
  return h(
    view.tag,
    props,
    view.children.map((each) => render(each, classNames))
  )
}

// Kept by the element: the node that is unmounted is not the one that was mounted.
const ends = new WeakMap<HTMLElement, () => void>()
