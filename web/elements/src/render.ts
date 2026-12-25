import type { Region, View, ViewElement } from '@partcad/core'
import { classOf, isElement, isRegion, VOID } from '@partcad/core'
import { nothing } from 'lit'
import { AsyncDirective } from 'lit/async-directive.js'
import type { ElementPart, PartInfo } from 'lit/directive.js'
import { directive, PartType } from 'lit/directive.js'
import { repeat } from 'lit/directives/repeat.js'
import { html, unsafeStatic } from 'lit/static-html.js'

/** Everything a view says of an element but its children, put on the element. */
class Apply extends AsyncDirective {
  private element?: HTMLElement
  private view?: ViewElement
  private end?: () => void

  constructor(info: PartInfo) {
    super(info)
    if (info.type !== PartType.ELEMENT) throw new Error('not an element')
  }

  render(_view: ViewElement) {
    return nothing
  }

  override update({ element }: ElementPart, [view]: [ViewElement]) {
    const before = this.view
    this.element = element as HTMLElement
    this.view = view
    const attributes: ViewElement['attributes'] = {
      class: classOf(view),
      part: view.part,
      ...view.attributes
    }
    for (const [name, value] of Object.entries(attributes)) {
      if (value === undefined || value === false) element.removeAttribute(name)
      else element.setAttribute(name, value === true ? '' : String(value))
    }
    for (const name of Object.keys(before?.attributes ?? {})) {
      if (!(name in attributes)) element.removeAttribute(name)
    }
    for (const [name, value] of Object.entries(view.style ?? {})) {
      this.element.style.setProperty(name, value)
    }
    // Compared with what is there, which is what the visitor made of it. Set
    // again whether it differs or not, a cursor would jump to the end.
    for (const [name, value] of Object.entries(view.control ?? {})) {
      const control = element as unknown as Record<string, unknown>
      if (control[name] !== value) control[name] = value
    }
    for (const name of Object.keys(view.on)) {
      // One listener for as long as the element is there, for whatever is said now.
      if (!before || !(name in before.on)) element.addEventListener(name, this)
    }
    if (!before) this.mount()
    return nothing
  }

  handleEvent(event: Event) {
    const { on } = this.view!
    on[event.type as keyof typeof on]?.(event)
  }

  private mount() {
    const { mount } = this.view!
    // The element is given its place, and its size, after this.
    if (mount) {
      queueMicrotask(() => {
        if (this.isConnected && !this.end) this.end = mount(this.element!)
      })
    }
  }

  override disconnected() {
    this.end?.()
    this.end = undefined
  }

  override reconnected() {
    this.mount()
  }
}
const apply = directive(Apply)

/** A piece that follows a store of its own. */
class Follow extends AsyncDirective {
  private region?: Region
  private end?: () => void

  render(region: Region) {
    const followed = this.region?.store
    this.region = region
    if (this.isConnected && followed !== region.store) this.follow()
    return render(region.view())
  }

  private follow() {
    this.end?.()
    const { store } = this.region!
    let begun = false
    this.end = store.subscribe(() => {
      // What changes as it begins is in what is being drawn already.
      if (begun) this.setValue(render(this.region!.view()))
    })
    begun = true
  }

  override disconnected() {
    this.end?.()
    this.end = undefined
  }

  override reconnected() {
    this.follow()
    this.setValue(render(this.region!.view()))
  }
}
const follow = directive(Follow)

const keyOf = (view: View, i: number) =>
  (isElement(view) || isRegion(view) ? view.key : undefined) ?? i

/** A view of '@partcad/core', as a template of Lit's. */
export function render(view: View): unknown {
  if (Array.isArray(view)) return repeat(view, keyOf, render)
  if (isRegion(view)) return follow(view)
  if (isElement(view)) {
    const tag = unsafeStatic(view.tag)
    if (VOID.has(view.tag)) return html`<${tag} ${apply(view)}></${tag}>`
    // An element without children says so: what is put in it is not Lit's.
    return view.children.length === 0
      ? html`<${tag} ${apply(view)}></${tag}>`
      : html`<${tag} ${apply(view)}>${view.children.map(render)}</${tag}>`
  }
  return view === null || view === undefined || view === false ? nothing : view
}
