// What is on the page, as data: the same for every framework, and each of them
// turns it into its own elements. See 'Render' in the packages beside this one.
import type { Store } from './store.js'

export interface ViewElement {
  type: 'element'
  tag: string
  /**
   * What it is for: its class is `pc-<part>`, and in a shadow root its `part` is
   * `<part>`. This is what a stylesheet holds on to, and it does not change
   * within a major version.
   */
  part?: string
  /** Tells it from its neighbours in a list. */
  key?: string
  /** As HTML spells them. True is an attribute without a value. */
  attributes: Record<string, string | number | boolean | undefined>
  style?: Record<string, string>
  on: ViewEvents
  /** What a form control holds: set as properties, each time. */
  control?: { value?: string; checked?: boolean; selected?: boolean }
  /** Given the element once it is on the page; answers what takes it down. */
  mount?: (element: HTMLElement) => () => void
  children: View[]
}

/** A handler is given the event of the browser, or what a framework passes for one. */
export interface ViewEvents {
  click?: (event: ViewEvent) => void
  /** Every change of a text box or a slider, as it is made. */
  input?: (event: ViewEvent) => void
  /** Of a check box or a list. */
  change?: (event: ViewEvent) => void
  submit?: (event: ViewEvent) => void
  keydown?: (event: ViewEvent) => void
}

export interface ViewEvent {
  readonly target: EventTarget | null
  readonly currentTarget: EventTarget | null
  preventDefault(): void
}

/** A piece that is drawn again when its own store says so, and nothing else with it. */
export interface Region {
  type: 'region'
  key: string
  store: Store<unknown>
  view: () => View
}

/** Nothing is drawn of null, undefined and false, which keep their place. A list has keys. */
export type View =
  ViewElement | Region | string | number | null | undefined | false | View[]

type Props = Partial<Omit<ViewElement, 'type' | 'tag' | 'children' | 'on'>> & {
  on?: ViewEvents
}

export const h = (
  tag: string,
  { attributes = {}, on = {}, ...props }: Props = {},
  ...children: View[]
): ViewElement => ({
  type: 'element',
  tag,
  // Left out here, once: a framework may write 'false' for what is not there.
  attributes: Object.fromEntries(
    Object.entries(attributes).filter(
      ([, value]) => value !== false && value !== undefined
    )
  ),
  on,
  ...props,
  children
})

/** The same with a part and nothing else, which most are. */
export const part = (
  tag: string,
  name: string,
  ...children: View[]
): ViewElement => h(tag, { part: name }, ...children)

export const region = (
  key: string,
  store: Store<unknown>,
  view: () => View
): Region => ({ type: 'region', key, store, view })

export const isElement = (view: View): view is ViewElement =>
  typeof view === 'object' && view !== null && 'tag' in view

export const isRegion = (view: View): view is Region =>
  typeof view === 'object' && view !== null && 'store' in view

/** The elements that have no children and no closing tag. */
export const VOID = new Set(['img', 'input', 'wbr', 'br', 'hr'])

/** Classes of the page's own, by part: added to the `pc-<part>` that is always there. */
export type ClassNames = Record<string, string | undefined>

/** The class attribute of an element. */
export function classOf(
  { part: name }: Pick<ViewElement, 'part'>,
  classNames?: ClassNames
): string | undefined {
  if (!name) return
  const own = classNames?.[name]
  return own ? `pc-${name} ${own}` : `pc-${name}`
}
