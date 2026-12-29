import {
  childrenOf,
  KIND_NAMES,
  KINDS,
  objectsOf,
  objectUrl,
  packageUrl,
  pathTo,
  shortName,
  tabOr
} from '../content.js'
import type { Repository } from '../repository.js'
import type { Package } from '../types.js'
import type { View, ViewElement } from '../view.js'
import { h, part, region } from '../view.js'
import {
  badge,
  button,
  fields,
  link,
  nothing,
  outside,
  unsupported
} from './common.js'
import { revisionsView } from './panels.js'
import { tabsView } from './tabs.js'

// A catalogue may hold thousands: this many cards are drawn at a time.
const PAGE = 60

/** A name that may be broken after its punctuation, rather than anywhere at all. */
const breakable = (name: string): View[] =>
  name
    .split(/(?<=[_/.-])/)
    .flatMap((text, i) => (i === 0 ? [text] : [h('wbr'), text]))

interface CardProps {
  key: string
  to: string
  name: string
  desc?: string
  /** The address of its picture; null for a place where one would be. */
  cover?: string | null
  display?: string
  note?: string | false
}

const card = (
  repository: Repository,
  { key, to, name, desc, cover, display, note }: CardProps
): ViewElement =>
  h(
    'li',
    { key, part: 'card-item' },
    link(
      repository,
      to,
      { part: 'card' },
      part('span', 'name', ...breakable(name)),
      display
        ? h('span', { part: 'cover', style: { background: display } })
        : cover !== undefined &&
            h(
              'span',
              {
                part: 'cover',
                attributes: { 'data-empty': cover === null }
              },
              cover &&
                h('img', {
                  attributes: { src: cover, alt: '', loading: 'lazy' }
                })
            ),
      note && badge(note),
      desc && part('span', 'summary', desc)
    )
  )

function section<T>(
  repository: Repository,
  title: string,
  items: T[],
  props: (item: T) => CardProps
): ViewElement | null {
  if (items.length === 0) return null
  const limit = repository.get().limits[title] ?? PAGE
  return h(
    'section',
    { key: title, part: 'section' },
    h('h3', {}, title, ' ', part('span', 'count', String(items.length))),
    part(
      'ul',
      'cards',
      items.slice(0, limit).map((item) => card(repository, props(item)))
    ),
    items.length > limit &&
      button(
        { part: 'show-more' },
        () => repository.showMore(title, limit + PAGE),
        'Show more'
      )
  )
}

/** What a package holds: a card each, by kind. */
function contentsView(repository: Repository, pkg: Package): View {
  const { base, asset } = repository
  const packages = childrenOf(pkg)
  const { plugins = [] } = pkg
  const empty =
    packages.length + plugins.length === 0 &&
    KIND_NAMES.every((kind) => objectsOf(pkg, kind).length === 0)
  if (empty) return nothing('This package is empty.')
  return [
    ...KIND_NAMES.map((kind) =>
      section(
        repository,
        KINDS[kind].label,
        objectsOf(pkg, kind),
        ({ name, desc, cover, display, error }) => ({
          key: name,
          to: objectUrl(base, kind, pkg, name),
          name,
          desc,
          cover: asset(cover),
          display,
          note: error && 'has errors'
        })
      )
    ),
    section(
      repository,
      'Packages',
      packages.filter((each) => !each.external),
      (each) => ({
        key: each.name,
        to: packageUrl(base, each),
        name: shortName(each),
        desc: each.desc,
        cover: asset(each.cover) ?? null
      })
    ),
    section(
      repository,
      'External repositories',
      packages.filter((each) => each.external),
      (each) => ({
        key: each.name,
        to: packageUrl(base, each),
        name: shortName(each),
        desc: each.desc,
        note: 'external repository'
      })
    ),
    plugins.length > 0 &&
      h(
        'section',
        { key: 'Plugins', part: 'section' },
        h('h3', {}, 'Plugins ', part('span', 'count', String(plugins.length))),
        part(
          'ul',
          'plugins',
          plugins.map(({ kind, name, desc }) =>
            h(
              'li',
              { key: `${kind}:${name}` },
              name,
              ' ',
              badge(kind),
              ' ',
              desc
            )
          )
        )
      )
  ]
}

/** An external repository: whose it is and what serves it. What is in it is not listed. */
function externalView(pkg: Package): View {
  const { plugin, type, source, settings } = pkg.external!
  return part(
    'div',
    'panel',
    fields({
      Package: pkg.package,
      'Served by': plugin,
      'Plugin type': type,
      'Plugin source': source,
      Settings: settings
    }),
    unsupported(
      'This is an external repository: a plugin serves its packages and parts on request, and they are not listed here. Browsing them:'
    )
  )
}

/** The packages from the root to the one shown, or the one the object shown is in. */
export const breadcrumbsView = (repository: Repository): View =>
  region('breadcrumbs', repository, () => {
    const { index, pkg, object } = repository.get()
    const at = pkg ?? object?.pkg
    if (!index || !at) return null
    return h(
      'nav',
      { part: 'breadcrumbs', attributes: { 'aria-label': 'Package' } },
      pathTo(index, at).map((each) =>
        h(
          'span',
          { key: each.name },
          link(
            repository,
            packageUrl(repository.base, each),
            {},
            shortName(each)
          )
        )
      )
    )
  })

/** One package: what it is, and its tabs. It opens on its contents. */
export function packageView(repository: Repository, pkg: Package): View {
  const { requirements } = pkg
  const groups = [
    ...(requirements ? [['requirements', 'Requirements']] : []),
    ['contents', 'Contents'],
    ['operations', 'Operations']
  ].map(([id, label]) => ({
    id: id!,
    label: label!,
    tabs: [{ id: 'all', label: label! }]
  }))
  const tab = tabOr(repository.get().tab, groups, 'contents/all')
  return h(
    'article',
    { key: pkg.name, part: 'page' },
    part(
      'header',
      'header',
      breadcrumbsView(repository),
      h(
        'h2',
        {},
        shortName(pkg),
        ' ',
        badge(pkg.external ? 'External repository' : 'Package')
      ),
      pkg.desc && part('p', 'desc', pkg.desc),
      pkg.url && outside(pkg.url, pkg.url)
    ),
    pkg.external
      ? externalView(pkg)
      : tabsView(
          groups,
          tab,
          repository.openTab,
          tab === 'contents/all'
            ? contentsView(repository, pkg)
            : tab === 'requirements/all'
              ? fields(requirements ?? {})
              : revisionsView(pkg.revision)
        )
  )
}
