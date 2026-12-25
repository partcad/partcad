// What more than one view is made of.
import { IDE_URL, resolve } from '../content.js'
import type { Repository } from '../repository.js'
import type { View, ViewElement, ViewEvent } from '../view.js'
import { h, part } from '../view.js'

/** Whether a click is the browser's to follow: to a new tab, a window, a download. */
const isTheirs = (event: ViewEvent) => {
  const click = event as unknown as MouseEvent
  return (
    click.defaultPrevented ||
    click.button > 0 ||
    click.metaKey ||
    click.ctrlKey ||
    click.shiftKey ||
    click.altKey
  )
}

/** A link to a page of the repository. */
export const link = (
  repository: Repository,
  to: string,
  props: Pick<ViewElement, 'part'> & {
    attributes?: ViewElement['attributes']
  },
  ...children: View[]
): ViewElement =>
  h(
    'a',
    {
      ...props,
      attributes: { ...props.attributes, href: repository.href(to) },
      on: {
        click(event) {
          if (isTheirs(event)) return
          event.preventDefault()
          repository.navigate(to)
        }
      }
    },
    ...children
  )

export const outside = (url: string, ...children: View[]): ViewElement =>
  h(
    'a',
    { attributes: { href: url, target: '_blank', rel: 'noreferrer' } },
    ...children
  )

export const button = (
  props: Omit<Parameters<typeof h>[1] & object, 'on'>,
  click: () => void,
  ...children: View[]
): ViewElement =>
  h(
    'button',
    {
      ...props,
      attributes: { type: 'button', ...props.attributes },
      on: { click }
    },
    ...children
  )

export const badge = (...children: View[]) => part('span', 'badge', ...children)

export const nothing = (...children: View[]) =>
  part('p', 'nothing', ...children)

/** A line that stands for a view until there is one. */
export const waiting = (role: 'status' | 'alert', ...children: View[]) =>
  h('p', { part: 'waiting', attributes: { role } }, ...children)

/** What stands where the IDE would do something a website cannot. */
export const unsupported = (what?: string): ViewElement =>
  h(
    'div',
    { part: 'unsupported', attributes: { role: 'note' } },
    what && h('p', {}, what),
    h(
      'p',
      {},
      'Not supported in PartCAD Web yet, use ',
      outside(IDE_URL, 'PartCAD IDE'),
      '.'
    )
  )

/** `//package:name`, as a link to its page here when it has one. */
export function reference(
  repository: Repository | undefined,
  packageName: string,
  name: string,
  title?: string
): ViewElement {
  const index = repository?.get().index
  const { to, external } =
    repository && index
      ? resolve(index, repository.base, packageName, name)
      : {}
  const full = `${packageName}:${name}`
  return part(
    'span',
    'reference',
    repository && to
      ? link(repository, to, { attributes: { title: full } }, title ?? full)
      : h('span', { attributes: { title: full } }, title ?? full),
    external && badge('external repository')
  )
}

/** The same, of a name written as one string. */
export function referenceTo(
  repository: Repository | undefined,
  object: string,
  title?: string
): View {
  const colon = object.indexOf(':')
  if (colon === -1) return title ?? object
  return reference(
    repository,
    object.slice(0, colon),
    object.slice(colon + 1),
    title
  )
}

const isEmpty = (value: unknown) =>
  value === null ||
  value === undefined ||
  value === '' ||
  (typeof value === 'object' && Object.keys(value).length === 0)

function valueOf(value: unknown): View {
  if (Array.isArray(value)) {
    return part(
      'ul',
      'values',
      value.map((item, i) => h('li', { key: String(i) }, valueOf(item)))
    )
  }
  if (value && typeof value === 'object') return fields(value)
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  const text = String(value)
  return /^https?:\/\/\S+$/.test(text)
    ? outside(text, text)
    : part('span', 'text', text)
}

/** Any declaration, as names and values; what is empty is left out. */
export const fields = (of: object): ViewElement =>
  part(
    'dl',
    'fields',
    Object.entries(of)
      .filter(([, value]) => !isEmpty(value))
      .map(([name, value]) =>
        h('div', { key: name }, h('dt', {}, name), h('dd', {}, valueOf(value)))
      )
  )

/** What a button that opens and closes a row of a tree is. */
export const twist = (
  name: string,
  open: boolean,
  set: (open: boolean) => void
): ViewElement =>
  button(
    {
      part: 'twist',
      attributes: {
        'aria-expanded': String(open),
        'aria-label': `${open ? 'Collapse' : 'Expand'} ${name}`
      }
    },
    () => set(!open),
    open ? '▾' : '▸'
  )

export const noTwist = () => part('span', 'twist')

/** The rest of a level of a tree, a page at a time. */
export const more = (left: number, show: () => void): ViewElement =>
  h('li', { key: 'more' }, button({ part: 'more' }, show, `${left} more`))
